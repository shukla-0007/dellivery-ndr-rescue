"""LLM understanding layer (optional): Gemini free tier by default, Groq or Claude also supported.

How it is used (see Engine._maybe_llm):
* The deterministic rules run first on every message. They are the guardrails and the fallback.
* When the rules are unsure (unknown message, conflicting intents, negation they could not place,
  an unclear answer to a yes/no question, long free-form text), the LLM is asked to read the message.
* The LLM only sees PII-masked text (no names, phones, house numbers, pincodes) and must answer in a
  strict JSON schema. Every field is validated in code: unknown intents are dropped, day offsets must
  be 0-3, slots must be morning/afternoon/evening. Addresses are never taken from the LLM.
* Hard guardrails always win over the LLM: STOP, abuse and discount requests detected by the rules,
  date window and Sunday checks, pincode checks, brand allowed actions, confirmation before writing,
  and the no-promise output guard. The LLM never writes customer-facing text.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

import httpx

from .agent.nlu import DayRef, Understanding
from .config import settings
from .safety import mask_pii

log = logging.getLogger("llm")

INTENT_MAP = {
    "reschedule": "schedule", "reject_time": "reject_time", "address_change": "address", "pay_online": "prepaid",
    "no_cash": "no_cash", "dont_want": "dont_want", "not_ordered": "not_ordered", "discount_request": "discount",
    "abuse": "abuse", "off_topic": "offtopic", "talk_to_human": "human", "stop": "stop", "yes": "yes", "no": "no",
    "greeting": "greeting", "want_it": "want_it", "later_than_3_days": "far_date", "unknown": "unknown",
}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SLOTS = ("morning", "afternoon", "evening")

PROMPT = """You read one customer chat message for an Indian courier's failed-delivery desk.
Customers write English, Hinglish (Hindi in Roman letters), Hindi or Tamil, often informally, with typos.

Context:
- Why the delivery failed: {reason}
- What the agent is collecting now: {focus}
- The agent's last message (masked): "{last}"

Customer message (masked; <NUM>, <ADDRESS>, <NAME> are placeholders): \"\"\"{text}\"\"\"

Answer with ONLY this JSON object, no prose:
{{"intent": one of {intents},
  "day_offset": 0|1|2|3|null,          // day the customer WANTS, counted from today (0 today, 1 tomorrow, 2 day after)
  "weekday": "monday".."saturday"|null, // if they named a weekday they WANT
  "slot": "morning"|"afternoon"|"evening"|null,   // time they WANT
  "rejected_day_offset": 0|1|2|3|null, // a day they said does NOT work ("not tomorrow", "kal nahi")
  "rejected_slot": "morning"|"afternoon"|"evening"|null}}
Rules: "reschedule" = wants delivery at some time. "reject_time" = only says a day/time does not work.
"yes"/"no" = answer to the agent's yes/no question. "dont_want" = does not want the parcel at all.
"want_it" = still wants it but gave no time.
"later_than_3_days" = can only receive it more than 3 days from now (next week, next month, after 10 days). Use "unknown" if unsure. Never guess a day or slot that was not said.
Busy times are NOT wanted times: "back from the clinic Wednesday morning, so after that" wants Wednesday afternoon and
rejects Wednesday morning; "office till 5" wants evening. Slots: morning 9-12, afternoon 12-4, evening 4-8."""


class Usage:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0
        self.failures = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def add(self, i: int, o: int) -> None:
        with self.lock:
            self.calls += 1
            self.input_tokens += i
            self.output_tokens += o

    def fail(self) -> None:
        with self.lock:
            self.failures += 1

    def inr(self) -> float:
        return (self.input_tokens * settings.llm_inr_per_m_input + self.output_tokens * settings.llm_inr_per_m_output) / 1e6


usage = Usage()

GEMINI_MODELS = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-2.5-flash-lite"]


class LLMClassifier:
    def __init__(self, provider: str, api_key: str, model: str = "", http: httpx.Client | None = None):
        self.provider = provider
        self.api_key = api_key
        self.models = [model] if model else {
            "gemini": GEMINI_MODELS, "groq": ["llama-3.1-8b-instant"], "anthropic": ["claude-haiku-5-5"]}.get(provider, [])
        self.http = http or httpx.Client(timeout=8)
        self.cooldown_until = 0.0

    # -- providers -------------------------------------------------------------
    def _call(self, prompt: str) -> str:
        last: Exception | None = None
        for model in list(self.models):
            try:
                return self._call_model(model, prompt)
            except httpx.HTTPStatusError as exc:
                last = exc
                if exc.response.status_code == 404:      # model retired: try the next one
                    log.warning("LLM model %s not found, trying next", model)
                    self.models.remove(model)
                    continue
                if exc.response.status_code >= 500:      # overloaded: try the next model this time
                    log.warning("LLM model %s unavailable (%s), trying next", model, exc.response.status_code)
                    continue
                if exc.response.status_code == 429:      # free-tier quota: back off for a minute
                    self.cooldown_until = time.time() + 60
                if exc.response.status_code in (401, 402, 403):  # bad key or no credit: rules only for 10 min
                    log.warning("LLM key refused (%s); running on rules only", exc.response.status_code)
                    self.cooldown_until = time.time() + 600
                raise
        raise last or RuntimeError("no LLM model available")

    def _call_model(self, model: str, prompt: str) -> str:
        if self.provider == "gemini":
            r = self.http.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                               headers={"x-goog-api-key": self.api_key},
                               json={"contents": [{"parts": [{"text": prompt}]}],
                                     "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                                          "maxOutputTokens": 120}})
            r.raise_for_status()
            data = r.json()
            meta = data.get("usageMetadata", {})
            usage.add(meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0))
            return data["candidates"][0]["content"]["parts"][0]["text"]
        if self.provider == "groq":
            r = self.http.post("https://api.groq.com/openai/v1/chat/completions",
                               headers={"Authorization": f"Bearer {self.api_key}"},
                               json={"model": model, "temperature": 0, "max_tokens": 120,
                                     "response_format": {"type": "json_object"},
                                     "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            data = r.json()
            u = data.get("usage", {})
            usage.add(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
            return data["choices"][0]["message"]["content"]
        if self.provider == "anthropic":
            r = self.http.post("https://api.anthropic.com/v1/messages",
                               headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                               json={"model": model, "max_tokens": 120, "temperature": 0,
                                     "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            data = r.json()
            u = data.get("usage", {})
            usage.add(u.get("input_tokens", 0), u.get("output_tokens", 0))
            return data["content"][0]["text"]
        raise ValueError(self.provider)

    # -- public ----------------------------------------------------------------
    def classify(self, text: str, state: dict, ndr: dict) -> Understanding | None:
        if time.time() < self.cooldown_until:
            return None
        cust = ndr.get("customer") or {}
        addr = ndr.get("address") or {}
        names = [cust.get("name", "")]
        parts = [addr.get("line1", "")]
        masked = mask_pii(text, names=names, address_parts=parts, strict=True)
        last = mask_pii(state.get("last_reply") or "", names=names, address_parts=parts, strict=True)[:300]
        prompt = PROMPT.format(reason=ndr.get("reason_code"), focus=state.get("focus"), last=last.replace('"', "'"),
                               text=masked.replace('"""', "'"), intents=list(INTENT_MAP))
        try:
            raw = self._call(prompt)
            m = re.search(r"\{.*\}", raw, re.S)
            data = json.loads(m.group(0) if m else raw)
        except Exception as exc:  # never let the LLM break a conversation
            usage.fail()
            log.warning("LLM classify failed: %s", type(exc).__name__)
            return None
        return parse_llm_output(data, state.get("lang", "en"))


def _offset(v) -> int | None:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if 0 <= v <= 3 else None


def parse_llm_output(data: dict, lang: str) -> Understanding:
    """Strict validation of the LLM's JSON. Anything out of schema is dropped."""
    if not isinstance(data, dict):
        return Understanding(intents=["unknown"], language=lang)
    intent = INTENT_MAP.get(str(data.get("intent", "unknown")).strip().lower(), "unknown")
    u = Understanding(intents=[intent], language=lang)
    off = _offset(data.get("day_offset"))
    wd = str(data.get("weekday") or "").strip().lower()
    if off is not None:
        u.day = DayRef(offset=off)
    elif wd in WEEKDAYS[:6]:
        u.day = DayRef(weekday=WEEKDAYS.index(wd))
    if data.get("slot") in SLOTS:
        u.slot = data["slot"]
    roff = _offset(data.get("rejected_day_offset"))
    if roff is not None:
        u.not_day = DayRef(offset=roff)
    if data.get("rejected_slot") in SLOTS:
        u.not_slot = data["rejected_slot"]
    if u.day and u.not_day and u.day.offset == u.not_day.offset:
        u.day = None  # contradictory: trust the rejection
    if (u.day or u.slot) and "schedule" not in u.intents:
        u.intents.append("schedule")
    if (u.not_day or u.not_slot) and "reject_time" not in u.intents:
        u.intents.append("reject_time")
    if intent == "address":
        u.intents = ["unknown"]  # addresses are parsed by the rules only
    if intent == "schedule" and not (u.day or u.slot):
        u.intents = ["want_it"]
    return u


def build_llm():
    provider = settings.llm_provider
    if provider in ("", "none") and settings.llm_api_key:
        provider = "gemini"
    if provider in ("", "none") or not settings.llm_api_key:
        return None
    return LLMClassifier(provider, settings.llm_api_key, settings.llm_model)
