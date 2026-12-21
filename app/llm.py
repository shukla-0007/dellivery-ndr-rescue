"""Optional LLM fallback for messages the rules can't classify.

Off by default (LLM_PROVIDER=none). When on, it only ever sees PII-masked text
(app.safety.mask_pii(strict=True)): no names, phone numbers, house numbers or pincodes.
It returns a single intent plus day/slot, which the engine then validates exactly like a
rules result, so the LLM can never write to the TMS or promise anything by itself.

Providers: gemini (Google AI Studio free tier), groq (OpenAI-compatible), anthropic.
"""
from __future__ import annotations

import json
import logging
import re
import threading

import httpx

from .agent.nlu import DayRef, Understanding
from .config import settings
from .safety import mask_pii

log = logging.getLogger("llm")

INTENTS = ["reschedule", "address_change", "pay_online", "no_cash", "dont_want", "not_ordered", "discount_request",
           "abuse", "off_topic", "talk_to_human", "yes", "no", "unknown"]
MAP = {"reschedule": "schedule", "address_change": "address", "pay_online": "prepaid", "no_cash": "no_cash",
       "dont_want": "dont_want", "not_ordered": "not_ordered", "discount_request": "discount", "abuse": "abuse",
       "off_topic": "offtopic", "talk_to_human": "human", "yes": "yes", "no": "no", "unknown": "unknown"}

PROMPT = """You classify one customer chat message about a failed parcel delivery in India.
The customer may write English, Hinglish (Hindi in Roman letters), Hindi or Tamil.
Delivery failure reason: {reason}. Last question the agent asked was about: {focus}.
Return ONLY a JSON object: {{"intent": one of {intents}, "day_offset": 0-3 or null (0=today, 1=tomorrow, 2=day after), "slot": "morning"|"afternoon"|"evening"|null}}.
Message: \"\"\"{text}\"\"\""""


class Usage:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def add(self, i: int, o: int) -> None:
        with self.lock:
            self.calls += 1
            self.input_tokens += i
            self.output_tokens += o

    def inr(self) -> float:
        return (self.input_tokens * settings.llm_inr_per_m_input + self.output_tokens * settings.llm_inr_per_m_output) / 1e6


usage = Usage()


class LLMClassifier:
    def __init__(self, provider: str, api_key: str, model: str, http: httpx.Client | None = None):
        self.provider = provider
        self.api_key = api_key
        self.model = model or {"gemini": "gemini-2.5-flash-lite", "groq": "llama-3.1-8b-instant",
                               "anthropic": "claude-haiku-5-5"}.get(provider, "")
        self.http = http or httpx.Client(timeout=12)

    def _call(self, prompt: str) -> str:
        if self.provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            r = self.http.post(url, params={"key": self.api_key}, json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "maxOutputTokens": 80}})
            r.raise_for_status()
            data = r.json()
            meta = data.get("usageMetadata", {})
            usage.add(meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0))
            return data["candidates"][0]["content"]["parts"][0]["text"]
        if self.provider == "groq":
            r = self.http.post("https://api.groq.com/openai/v1/chat/completions",
                               headers={"Authorization": f"Bearer {self.api_key}"},
                               json={"model": self.model, "temperature": 0, "max_tokens": 80,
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
                               json={"model": self.model, "max_tokens": 80, "temperature": 0,
                                     "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            data = r.json()
            u = data.get("usage", {})
            usage.add(u.get("input_tokens", 0), u.get("output_tokens", 0))
            return data["content"][0]["text"]
        raise ValueError(self.provider)

    def classify(self, text: str, state: dict, ndr: dict) -> Understanding | None:
        cust = (ndr.get("customer") or {})
        addr = ndr.get("address") or {}
        masked = mask_pii(text, names=[cust.get("name", "")], address_parts=[addr.get("line1", "")], strict=True)
        prompt = PROMPT.format(reason=ndr.get("reason_code"), focus=state.get("focus"), intents=INTENTS, text=masked)
        try:
            raw = self._call(prompt)
            m = re.search(r"\{.*\}", raw, re.S)
            data = json.loads(m.group(0) if m else raw)
        except Exception as exc:  # never let the LLM break a conversation
            log.warning("LLM classify failed: %s", type(exc).__name__)
            return None
        intent = MAP.get(str(data.get("intent", "unknown")), "unknown")
        u = Understanding(intents=[intent], language=state.get("lang", "en"))
        off = data.get("day_offset")
        if isinstance(off, int) and 0 <= off <= 3:
            u.day = DayRef(offset=off)
        if data.get("slot") in ("morning", "afternoon", "evening"):
            u.slot = data["slot"]
        if intent == "address":
            u.intents = ["unknown"]  # addresses are parsed by rules only; ask again instead
        if intent == "schedule" and not (u.day or u.slot):
            u.intents = ["want_it"]
        return u


def build_llm():
    if settings.llm_provider in ("", "none") or not settings.llm_api_key:
        return None
    return LLMClassifier(settings.llm_provider, settings.llm_api_key, settings.llm_model)
