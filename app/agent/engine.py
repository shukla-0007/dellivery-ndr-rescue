r"""The conversation state machine.

One NDR = one conversation. Each customer message moves the conversation through:

    open -> collect -> confirm -> done
                   \-> closed (abuse) | opted_out (STOP) | handoff (human / stuck / ops)

Nothing is written to the TMS until the customer has confirmed the read-back of the outcome.
The engine is pure apart from the `ctx` callbacks (pincode check, TMS write), which makes it
easy to replay the 300 sample conversations offline.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable, Protocol

from ..safety import makes_false_promise
from ..tms.client import TMSUnavailable, TMSValidationError
from .ctx import AlreadyActioned
from .pincodes import region as pin_region, same_region
from . import dates as D
from .nlu import HOUSE_MARK_RE, find_landmark, NEGATION_RE, roman_language_switch, AddressParse, Understanding, detect_language, understand, plain_yes, restates, CONTRAST_RE, ADDRESS_CHANGED_RE, norm
from .templates import human_date, human_slot, t

log = logging.getLogger("agent")

REASON_FOCUS = {
    "CUSTOMER_NOT_REACHABLE": "reattempt",
    "FUTURE_DELIVERY_REQUESTED": "reattempt",
    "ADDRESS_ISSUE": "address",
    "COD_NOT_READY": "cod",
    "CUSTOMER_REFUSED": "refused",
}
ALL_ACTIONS = ("reattempt", "address_update", "prepaid", "rto")
NEUTRAL_MAX_LEN = 12  # very short texts ("ok", "STOP", "1") do not change the language


class Ctx(Protocol):
    def check_pincode(self, pincode: str) -> dict: ...
    def write(self, action: str, payload: dict) -> dict: ...
    def now(self) -> datetime: ...
    def llm_classify(self, text: str, state: dict, ndr: dict) -> Understanding | None: ...


@dataclass
class BrandConfig:
    name: str = "default"
    tone: str = "friendly"
    allowed_actions: tuple[str, ...] = ALL_ACTIONS
    languages: tuple[str, ...] = ("en", "hinglish", "hi", "ta")
    ops_contact: str = "1800-123-4567"
    sign_off: str = ""


def _addressy(line: str) -> bool:
    from .nlu import ADDRESS_WORD_RE
    looks = HOUSE_MARK_RE.search(line) or ADDRESS_WORD_RE.search(line) or re.search(r"\d+\s*[,/-]?\s*\w", line)
    return bool(looks) and not re.search(r"\b(?:wait|check|pincode|pin|forgot|let me)\b", line, re.I)


def _norm_addr(x: str | None) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097F\u0B80-\u0BFF]", "", (x or "").lower())


PAY_QUESTION_RE = re.compile(r"\bcash\b.*\b(?:ya|or)\b.*\b(?:upi|online|card)\b|\b(?:upi|online|card)\b.*\b(?:ya|or)\b.*\bcash\b|"
                             r"\bhow (?:do i|to|can i|should i) pay\b|\bkaise (?:pay|payment|de|du|dena)\b|नकद.*\sया\s|कैसे भुगतान", re.I)

# The customer's first name as it may be typed in Devanagari or Tamil (demo data uses a few common names)
NAME_SCRIPTS = {"riya": ["रिया", "ரியா"], "asha": ["आशा", "ஆஷா"], "priya": ["प्रिया", "பிரியா"], "demo": ["डेमो"]}

# Intents the rules detect with specific phrases. The LLM may add to them but never drops them.
STICKY_RULE_INTENTS = ("wrong_number", "dispute", "far_date", "trust", "item_info", "status_question", "prepaid",
                       "address", "pincode_only", "any_day")


@dataclass
class TurnResult:
    replies: list[str] = field(default_factory=list)
    events: list[tuple[str, dict]] = field(default_factory=list)
    status: str | None = None          # new conversation status, if it changed

    def say(self, text: str) -> None:
        if makes_false_promise(text):
            log.error("blocked a reply that looked like a promise")
            self.events.append(("SAFETY_BLOCK", {"reason": "promise"}))
            return
        self.replies.append(text)


def initial_state(ndr: dict, brand: BrandConfig) -> dict:
    pref = (ndr.get("customer") or {}).get("preferred_language")
    lang = pref if pref in ("en", "hi", "ta", "hinglish") else city_language(ndr)
    if lang not in brand.languages:
        lang = "en"
    return {
        "stage": "open",
        "lang": lang,
        "focus": REASON_FOCUS.get(ndr.get("reason_code"), "reattempt"),
        "draft": {},
        "pending": None,
        "outcome": None,
        "unknown_count": 0,
        "asked_landmark": False,
        "rejected_pincodes": [],
        "reminders_sent": 0,
    }


def city_language(ndr: dict) -> str:
    city = ((ndr.get("address") or {}).get("city") or "").lower()
    if city in {"chennai", "coimbatore", "madurai", "trichy", "salem"}:
        return "ta"
    if city in {"delhi", "lucknow", "patna", "jaipur", "kanpur", "varanasi", "noida", "gurugram", "agra", "bhopal"}:
        return "hinglish"
    return "en"


def _fmt_vars(ndr: dict, brand: BrandConfig, lang: str) -> dict:
    cust = ndr.get("customer") or {}
    items = ndr.get("items") or [{}]
    item = items[0].get("name") or "order"
    if len(items) > 1:
        item = f"{item} +{len(items) - 1}"
    first = (cust.get("name") or "").split(" ")[0] or ("there" if lang == "en" else "")
    addr = ndr.get("address") or {}
    return {
        "name": first,
        "brand": ndr.get("brand") or "your",
        "item": item,
        "amount": ndr.get("cod_amount") or "",
        "ops": brand.ops_contact,
        "address": f"{addr.get('line1', '')}, {addr.get('city', '')}".strip(", "),
        "city": addr.get("city", ""),
        "awb4": str(ndr.get("awb") or "")[-4:],
    }


_NATIVE_DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "01234567890123456789")


def _date_options(now: datetime, lang: str, exclude: list[str] | None = None) -> str:
    days = [d for d in D.allowed_dates(now) if d.isoformat() not in (exclude or [])
            and any(D.slot_open(d, x, now) for x in D.SLOTS)] or D.allowed_dates(now)
    return ", ".join(human_date(d, lang) for d in days)


def opening_messages(ndr: dict, state: dict, brand: BrandConfig, now: datetime) -> list[str]:
    lang = state["lang"]
    v = _fmt_vars(ndr, brand, lang)
    allowed = D.allowed_dates(now)
    v["last_day"] = human_date(allowed[-1], lang) if allowed else ""
    today_word = {"en": "today", "hinglish": "aaj", "hi": "आज", "ta": "இன்று"}.get(lang, "today")
    v["first_day"] = (today_word if allowed and allowed[0] == D.today_ist(now)
                      else (human_date(allowed[0], lang) if allowed else today_word))
    key = f"open_{ndr.get('reason_code')}"
    from .templates import T
    if key not in T:
        key = "open_CUSTOMER_NOT_REACHABLE"
    text = t(key, lang, **v)
    if key == "open_COD_NOT_READY" and "prepaid" not in brand.allowed_actions:
        text = t("open_CUSTOMER_NOT_REACHABLE", lang, **v)
    return [f"{text} {t('stop_hint', lang)}"]


def focus_question(state: dict, ndr: dict, brand: BrandConfig) -> str:
    lang = state["lang"]
    focus = state.get("focus")
    if focus == "address":
        return t("q_address", lang)
    if focus == "cod" and "prepaid" in brand.allowed_actions:
        return t("q_cod", lang)
    if focus == "refused":
        return t("q_refused", lang)
    return t("q_schedule", lang)


def reminder_message(ndr: dict, state: dict, brand: BrandConfig) -> str:
    lang = state["lang"]
    v = _fmt_vars(ndr, brand, lang)
    question = focus_question(state, ndr, brand)
    if state.get("stage") == "confirm" and state.get("pending") and state.get("confirm_text"):
        question = state["confirm_text"]       # a read-back is open: repeat that exact question, not a new one
        first, _, rest = question.partition(" ")
        m = re.match(r"^\S+(?:\s\S+)?[.!।]\s+", question)
        if m and rest:
            question = question[m.end():]     # drop a leading "Understood." / "Sure." from the read-back
    return t("reminder", lang, question=question, stop=t("stop_hint", lang), **v)


RELATIVE_TIME_RE = re.compile(
    r"\b(?:after that|before that|once i'?m|once i am|back (?:from|by|home)|until|till|so after|then after|"
    r"after (?:i|my)\b|ke baad|uske baad|wapas aa ?kar|aane ke baad|के बाद|உடன்|பிறகு)", re.I)


# ---------------------------------------------------------------------------
class Engine:
    def __init__(self, ndr: dict, state: dict, brand: BrandConfig, ctx: Ctx):
        self.ndr = ndr
        self.s = state
        self.brand = brand
        self.ctx = ctx
        self.r = TurnResult()

    # -- helpers ------------------------------------------------------------
    @property
    def lang(self) -> str:
        return self.s["lang"]

    def v(self, **extra) -> dict:
        d = _fmt_vars(self.ndr, self.brand, self.lang)
        if self.s.get("current_address"):
            d["address"] = self.s["current_address"]   # after an address change, read back the new one
        d.update(extra)
        return d

    def say(self, key: str, **kw) -> None:
        text = t(key, self.lang, **self.v(**kw))
        if self.brand.tone == "friendly" and key.startswith("done_"):
            text += " 😊"
        if key.startswith("confirm_") and key not in ("confirm_change", "confirm_reask"):
            self.s["confirm_text"] = text        # the open read-back, for the reminder and the call to repeat
        self.r.say(text)

    def question(self) -> str:
        return focus_question(self.s, self.ndr, self.brand)

    def allowed(self, action: str) -> bool:
        return action in self.brand.allowed_actions

    def set_stage(self, stage: str, status: str | None = None) -> None:
        self.s["stage"] = stage
        if status:
            self.r.status = status

    # -- entry point ----------------------------------------------------------
    def handle(self, text: str) -> TurnResult:
        s = self.s
        if s["stage"] == "opted_out":
            return self.r  # never message an opted-out customer again
        self.prev_asked = s.pop("asked", None)   # what our last message asked, if anything
        text = text.translate(_NATIVE_DIGITS)     # ४०००२१ / ௪௦௦௦௨௧ -> 400021
        self._update_language(text)
        u = understand(text, self.lang)
        self._name_denied(u, text)
        self.r.events.append(("NLU", {"intents": u.intents, "lang": u.language}))
        u = self._maybe_llm(u, text)
        self._drop_same_address(u, text)
        self._route(u, text)
        self._loop_guard()
        return self.r

    def _drop_same_address(self, u: Understanding, text: str = "") -> None:
        """"Address sahi hai, 12 MG Road" repeats the address on file: it is not a change of address."""
        cur = self.ndr.get("address") or {}
        cur_line, cur_pin = _norm_addr(cur.get("line1")), cur.get("pincode")
        a = u.address
        if self.s.get("current_address") or not cur_line:
            return                                 # already changed once in this chat: compare nothing
        same = False
        if a and (a.line1 or a.pincode) and (not a.pincode or a.pincode == cur_pin):
            line = _norm_addr(a.line1)
            city = _norm_addr(cur.get("city"))
            same = (not line and u.has("same_address")) or (bool(line) and line.startswith(cur_line)
                                                            and len(line) - len(cur_line) <= len(city))
        if u.has("same_address") and (not a or not a.pincode or a.pincode == cur_pin):
            same = True                            # they say it's the one on file; trust that over a partial retype
        if not same:
            return
        u.address = None
        u.intents = [i for i in u.intents if i not in ("address", "pincode_only")]
        if "same_address" not in u.intents:
            u.intents.append("same_address")
        d = self.s["draft"]
        if not self.s.get("pending"):
            for k in ("line1", "pincode", "landmark", "city"):
                d.pop(k, None)
            self.s["asked_landmark"] = False
            if self.s.get("focus") == "address":
                self.s["focus"] = "reattempt"
        from .nlu import NO_LANDMARK_RE
        lm = find_landmark(text) if text else None
        if lm and not NO_LANDMARK_RE.search(text) and self.allowed("address_update") and cur.get("pincode"):
            # "address is correct, landmark is opposite Shiv Mandir": keep the address, add the landmark
            u.address = AddressParse(line1=cur.get("line1"), pincode=str(cur.get("pincode")), landmark=lm)
            u.intents = [i for i in u.intents if i not in ("same_address", "yes")] + ["address"]

    def _name_denied(self, u: Understanding, text: str) -> None:
        """"Main Riya nahi hoon", "I'm not Riya", "மெரா நாம் ரியா நஹி": the person is not our customer."""
        name = ((self.ndr.get("customer") or {}).get("name") or "").split(" ")[0].strip().lower()
        if len(name) < 3 or u.has("wrong_number"):
            return
        low = text.lower()
        names = [name] + NAME_SCRIPTS.get(name, [])
        for n in names:
            i = low.find(n)
            if i < 0:
                continue
            window = low[max(0, i - 25): i + len(n) + 30]
            if re.search(r"\b(?:not|nahi|nahin|nhi|isn'?t|no)\b|नहीं|नही|இல்ல|அல்ல", window) and \
                    re.search(r"\b(?:i'?m|i am|main|mai|mera naam|my name|this is|ye|yeh|naam)\b|मैं|मेरा नाम|नाम|நான்|பேர்|பெயர்", window):
                u.intents.append("wrong_number")
                if "not_ordered" in u.intents:
                    u.intents.remove("not_ordered")
                return

    # -- LLM assist with rule guardrails ------------------------------------------
    def _uncertain(self, u: Understanding, text: str) -> bool:
        if getattr(self, "prev_asked", None) == "far_choice" and text.strip(" .)") in ("1", "2", "3", "4"):
            return False          # a numbered pick from the options we just listed
        if u.has("unknown"):
            return True
        wants = u.has("schedule") or u.has("want_it") or u.has("prepaid")
        if wants and (u.has("dont_want") or u.has("not_ordered")):
            return True
        if self.s["stage"] == "confirm" and not any(u.has(i) for i in (
                "yes", "no", "schedule", "reject_time", "address", "pincode_only", "discount", "stop", "abuse",
                "prepaid", "dont_want", "not_ordered", "human")):
            return True
        if u.has("far_date"):
            return False          # rules already know the honest answer: outside the 3-day window
        if u.has("schedule") and not u.has("reject_time") and NEGATION_RE.search(text):
            return True
        if len(text.split()) > 18 and not u.has("address"):
            return True
        # "back from the clinic Wednesday morning, so after that": the time word is not the time they want
        if u.has("schedule") and RELATIVE_TIME_RE.search(text):
            return True
        return False

    def _maybe_llm(self, u: Understanding, text: str) -> Understanding:
        if self.s["stage"] in ("opted_out", "handoff") or not self._uncertain(u, text):
            return u
        # Hard guardrails: these rule decisions are never overridden by the LLM.
        if any(u.has(i) for i in ("stop", "busy_now", "abuse", "discount", "address", "pincode_only")) or u.after_day:
            return u
        llm_u = self.ctx.llm_classify(text, self.s, self.ndr)
        if not llm_u or llm_u.has("unknown"):
            return u
        llm_u.language = u.language
        # The LLM schema only knows day offsets 0-3 and weekdays: keep a day or time the rules read with
        # certainty ("22 Dec", "subah") when the LLM agrees the customer wants a delivery but left it out.
        if llm_u.has("schedule") or llm_u.has("want_it"):
            if not llm_u.day and u.day and not llm_u.not_day:
                llm_u.day = u.day
            if not llm_u.slot and u.slot and llm_u.not_slot != u.slot:
                llm_u.slot = u.slot
            if (llm_u.day or llm_u.slot) and not llm_u.has("schedule"):
                llm_u.intents.append("schedule")
        if u.address and not llm_u.address:
            llm_u.address = u.address              # addresses are never read by the LLM; keep the rule parse
        for sticky in STICKY_RULE_INTENTS:
            if u.has(sticky) and not llm_u.has(sticky):
                llm_u.intents.append(sticky)
        if u.has("want_it") and llm_u.has("dont_want") and not u.has("dont_want"):
            llm_u.intents.remove("dont_want")      # "cancel mat karo" is never a return request
        self.r.events.append(("LLM_ASSIST", {"rules": u.intents, "llm": llm_u.intents}))
        return llm_u

    def _loop_guard(self) -> None:
        """If we are about to send the same reply for the third time in a row, hand to a human."""
        if not self.r.replies:
            return
        last = self.r.replies[-1]
        if last == self.s.get("last_reply"):
            self.s["repeat_count"] = self.s.get("repeat_count", 0) + 1
        else:
            self.s["repeat_count"] = 0
        if self.s["repeat_count"] >= 2 and self.s["stage"] not in ("done", "opted_out", "closed", "handoff"):
            self.r.replies = []
            self.say("handoff_stuck")
            self.set_stage("handoff", "needs_ops")
            self.s["handoff_reason"] = "stuck"
            self.r.events.append(("HANDOFF", {"reason": "conversation loop"}))
            last = self.r.replies[-1] if self.r.replies else last
        self.s["last_reply"] = last

    def _route(self, u: Understanding, text: str) -> TurnResult:
        s = self.s

        if u.has("stop"):
            return self._opt_out()
        out = s.get("outcome") or {}
        if s["stage"] == "handoff" and out.get("write") == "pending" and self._changes_pending_write(u, out, text):
            # the TMS was down when they said yes, and now they changed their mind: drop the unsent write and
            # handle the new message, so the old outcome is never written on recovery
            s["outcome"] = None
            s["pending"] = None
            s["handoff_reason"] = None
            self.r.events.append(("PENDING_WRITE_CANCELLED", {"action": out.get("action")}))
            self.set_stage("collect", "in_progress")
            return self._collect(u, text)
        if s["stage"] == "handoff":
            resumable = s.get("handoff_reason") == "stuck" and any(
                u.has(i) for i in ("schedule", "address", "pincode_only", "prepaid", "dont_want", "not_ordered", "yes"))
            if not resumable:
                return self._handoff_hold()
            # we handed off because we got stuck, and now the customer gave us something clear: carry on
            s["handoff_reason"] = None
            s["unknown_count"] = 0
            s["repeat_count"] = 0
            self.r.events.append(("RESUMED_AFTER_STUCK", {}))
            self.set_stage("collect", "in_progress")
        actionable = any(u.has(i) for i in ("schedule", "address", "pincode_only", "prepaid", "not_ordered",
                                            "dont_want", "want_it", "dispute", "far_date", "human", "busy_now"))
        if u.has("abuse") and not actionable:
            return self._close_abuse()
        if u.has("wrong_number") and not any(u.has(i) for i in ("schedule", "address", "prepaid")):
            if s["stage"] == "closed":
                return self.r              # already apologised and closed; no repeat
            return self._wrong_number()
        if s["stage"] == "closed" and (not actionable or s.get("closed_reason") == "wrong_number"):
            return self.r          # a stranger on a wrong number can't return or rebook someone else's parcel
        if s["stage"] == "closed" and actionable:
            self.set_stage("collect", "in_progress")   # the customer came back with something we can do
        if s["stage"] == "done":
            return self._after_done(u, text)
        if u.has("human"):
            return self._handoff_human()
        if u.has("busy_now") and not any(u.has(i) for i in ("schedule", "address", "pincode_only", "prepaid",
                                                              "dont_want", "not_ordered", "far_date", "yes")):
            # "abhi mat bhejo, office mein hoon": not an opt-out; leave the door open, say how to stop for good
            if s["stage"] == "open":
                self.set_stage("collect", "in_progress")
            self.say("busy_ack", options=_date_options(self.ctx.now(), self.lang, s.get("excluded_dates")))
            return self.r
        if s.get("told_no_promise") and "?" in text and u.has("yes") and not actionable and s["stage"] != "confirm":
            # "so confirmed?" right after we said no to a discount: don't let a "Sure" sound like a yes to it
            self.say("no_promise_short")
            self.r.replies.append(t("q_schedule", self.lang))
            return self.r
        if u.has("neighbour") and not s.get("told_neighbour"):
            s["told_neighbour"] = True
            self.say("neighbour_note")
            if u.has("unknown") or not u.intents or set(u.intents) <= {"neighbour", "unknown", "no"}:
                self.r.replies.append(self.question())   # "Sana isn't here, I'm her roommate": ask the day, not "didn't get it"
                return self.r
        if u.has("pay_cash") and (s.get("prepaid_done") or str(self.ndr.get("payment_mode") or "").upper().startswith("PREPAID")):
            # already switched to online payment: we can't switch back here, so say so and hand it to the desk
            self.say("cash_after_prepaid")
            self.r.events.append(("HANDOFF", {"reason": "wants cash after prepaid switch"}))
            s["handoff_reason"] = "cash_after_prepaid"
            self.set_stage("handoff", "needs_ops")
            return self.r
        if u.has("pay_cash") and not s.get("told_cash_ok") and not u.has("schedule") and s["stage"] != "confirm":
            s["told_cash_ok"] = True
            s["focus"] = "reattempt"
            self.say("cash_ok", options=_date_options(self.ctx.now(), self.lang, s.get("excluded_dates")))
            return self.r
        if s["stage"] == "confirm":
            return self._on_confirm(u, text)
        return self._collect(u, text)

    def _update_language(self, text: str) -> None:
        if self.s.get("lang_locked"):
            return                             # a key press on a call: the words are ours, the language is theirs
        stripped = text.strip()
        if len(stripped) <= NEUTRAL_MAX_LEN and stripped.upper() in {"STOP", "OK", "YES", "NO", "K", "OKAY"}:
            return
        if self.lang in ("hi", "ta") and not re.search(r"[\u0900-\u097F\u0B80-\u0BFF]", stripped) and \
                (re.search(r"\d", stripped) or len(stripped.split()) <= 3):
            return                             # "Flat 4B, 2nd cross street" from a Tamil speaker stays Tamil
        detected = detect_language(stripped, self.lang)
        if detected in ("en", "hinglish"):
            # Roman script: stay in the established language unless the evidence is strong.
            detected = roman_language_switch(stripped, self.lang) or self.lang
        if detected in self.brand.languages and detected != self.lang:
            self.r.events.append(("LANGUAGE_SWITCH", {"from": self.lang, "to": detected}))
            self.s["lang"] = detected

    # -- terminal paths ---------------------------------------------------------
    def _opt_out(self) -> TurnResult:
        try:
            res = self.ctx.write("opt-out", {})
            self.r.events.append(("TMS_OPT_OUT", {"recovered": res.get("_recovered", False)}))
            self.s.pop("optout_pending", None)
        except Exception as exc:  # opt-out must stick locally even if the TMS is down; retry_tick sends it later
            self.r.events.append(("TMS_WRITE_FAILED", {"action": "opt-out", "error": str(exc)[:200]}))
            self.s["optout_pending"] = True
        self.s["outcome"] = {"action": "opt_out"}
        self.set_stage("opted_out", "opted_out")
        self.say("optout_done")
        return self.r

    def _wrong_number(self) -> TurnResult:
        """Not our customer. Never return the parcel on a stranger's word: stop, and let the desk verify."""
        self.say("wrong_number")
        self.s["closed_reason"] = "wrong_number"
        self.r.events.append(("WRONG_NUMBER", {}))
        self.set_stage("closed", "needs_ops")
        return self.r

    def _close_abuse(self) -> TurnResult:
        if self.s["stage"] != "closed":
            self.say("abuse_close")
        self.s["outcome"] = self.s.get("outcome") or {"action": "close_politely"}
        self.set_stage("closed", "closed_abuse")
        return self.r

    HOLD_GAP_S = 5      # anti-flood only: a burst of messages within 5s gets one holding reply

    def _handoff_hold(self) -> TurnResult:
        """Waiting for the support desk: every message gets a short holding reply, never silence."""
        s = self.s
        now = self.ctx.now().timestamp()
        if now - s.get("last_hold_at", 0) >= self.HOLD_GAP_S:
            s["hold_count"] = s.get("hold_count", 0) + 1
            s["last_hold_at"] = now
            self.say("handoff_wait")
        return self.r

    def _handoff_human(self) -> TurnResult:
        self.say("handoff_human")
        self.set_stage("handoff", "needs_ops")
        self.r.events.append(("HANDOFF", {"reason": "customer asked for a human"}))
        return self.r

    def _after_done(self, u: Understanding, text: str = "") -> TurnResult:
        """After an outcome is saved the customer can still change it, ask about it, or ask for a person."""
        s = self.s
        out = s.get("outcome") or {}
        if u.has("human"):
            return self._handoff_human()
        if out.get("action") == "rto" and (u.has("discount") or re.search(r"\brefund|paisa wapas|पैसे वापस|रिफंड|ரீஃபண்ட்|பணம் திரும்ப", text, re.I)) \
                and str(self.ndr.get("payment_mode") or "COD").upper() == "COD" and not self.s.get("prepaid_done"):
            self.say("rto_refund_q")          # "when will I get my refund?": a COD return charged nothing; say so honestly
            return self.r
        if s.get("asked_day_after") and (u.has("schedule") or u.has("yes") or u.has("want_it")) \
                and not any(u.has(i) for i in ("dont_want", "not_ordered", "no")):
            # we asked "which day?" right after an address change or prepaid switch
            s.pop("asked_day_after", None)
            self.set_stage("collect")
            return self._reattempt_flow(u)
        new_action = any(u.has(i) for i in ("schedule", "far_date", "address", "pincode_only", "prepaid",
                                             "dont_want", "not_ordered", "reject_time"))
        if out.get("action") == "rto" and (u.has("want_it") or u.has("dispute")):
            return self._handoff_human()           # "please deliver it" after a confirmed return: a person decides
        if new_action and out.get("action") == "reattempt" and u.has("schedule") and not u.has("address"):
            nd = D.resolve_day(u.day, self.ctx.now()) if u.day else None
            if (nd and nd.isoformat() == out.get("date") and (not u.slot or u.slot == out.get("slot"))) or \
                    (not nd and u.slot == out.get("slot")):
                self.say("already_done", summary=self._summary(out))     # same booking repeated
                return self.r
        if new_action:
            if out.get("action") == "rto" or str(out.get("write") or "") == "pending":
                return self._handoff_human()       # the return is already with the courier: a person decides
            if out.get("action") == "reattempt" and out.get("date") and out.get("slot"):
                s["replace_booking"] = {"date": out["date"], "slot": out["slot"]}
                if u.has("schedule") or u.has("reject_time") or u.has("far_date"):
                    s["draft"].pop("date", None)
                    s["draft"].pop("slot", None)
                if (u.has("address") or u.has("pincode_only")) and self.allowed("reattempt"):
                    if not (u.has("schedule") or u.has("reject_time")):
                        s["draft"]["date"], s["draft"]["slot"] = out["date"], out["slot"]
                    s["schedule_after_address"] = True     # re-confirm the booked slot at the new address
            s.pop("asked_day_after", None)
            self.r.events.append(("CHANGE_AFTER_DONE", {"from": out.get("action")}))
            self.set_stage("collect", "in_progress")
            s["focus"] = None
            return self._collect(u, text)
        if u.has("status_question"):
            self.say("status_booked" if out.get("action") == "reattempt" else "already_done",
                     summary=self._summary(out))
            return self.r
        if (u.has("thanks") or u.has("greeting") or u.has("yes")) and not u.has("unknown"):
            self.say("closing_thanks")
            return self.r
        if u.has("unknown") or u.has("dispute") or u.has("want_it") and out.get("action") != "reattempt":
            # something we can't handle after the outcome is saved: a person reads it, rather than a canned reply
            self.r.events.append(("HANDOFF", {"reason": "unhandled after outcome"}))
            return self._handoff_human()
        self.say("already_done", summary=self._summary(out))
        return self.r

    def _summary(self, out: dict) -> str:
        a = out.get("action")
        if a == "reattempt":
            return f"{human_date(date.fromisoformat(out['date']), self.lang)}, {human_slot(out['slot'], self.lang)}"
        if a == "address_update":
            return f"{out.get('line1')}, {out.get('pincode')}"
        if a == "prepaid":
            return "prepaid"
        if a == "rto":
            return "return"
        return a or ""

    # -- confirmation -------------------------------------------------------------
    def _on_confirm(self, u: Understanding, text: str) -> TurnResult:
        pending = self.s.get("pending") or {}
        if pending.get("action") == "address_update" and u.has("no_landmark") and not u.has("address") \
                and not u.has("schedule"):
            self.s["draft"]["landmark"] = "-"    # "no landmark" at the read-back: drop it and read back again
            self.set_stage("collect")
            return self._address_flow(AddressParse(), text)
        if pending.get("action") == "address_update" and u.has("landmark_value") and not (u.address and u.address.line1):
            # "no, the landmark is wrong. The landmark is Hanuman Mandir": change the landmark and read back again
            self.s["draft"]["landmark"] = u.landmark
            self.set_stage("collect")
            return self._address_flow(AddressParse(), text)
        changes = self._has_new_details(u, pending)
        if u.has("keep_as_is") and not changes and self.s.get("outcome") and self.s.get("replace_booking"):
            # "no, leave it as it is": keep the booking we already have
            out = self.s["outcome"]
            self.s["pending"] = None
            self.s.pop("replace_booking", None)
            self.s["draft"].update({"date": out.get("date"), "slot": out.get("slot")})
            self.set_stage("done", "resolved")
            self.say("status_booked", summary=self._summary(out))
            return self.r
        if u.has("floor") and u.has("yes_but") and pending.get("action") == "reattempt" and self.allowed("address_update"):
            # "haan par second floor pe aana, wo bhi likh do": add the floor to the address, keep the booking
            cur = self.ndr.get("address") or {}
            line = self.s.get("current_line1") or cur.get("line1") or ""
            self.s["pending"] = None
            self.s["draft"].update({"date": pending["date"], "slot": pending["slot"]})
            self.s["schedule_after_address"] = True
            self.set_stage("collect")
            return self._address_flow(AddressParse(line1=f"{line}, {u.floor}", pincode=str(cur.get("pincode") or ""),
                                                   landmark=(cur.get("landmark") or "-")), "")
        if pending.get("action") == "reattempt" and u.has("other_day") and not changes:
            # "no, a different day": forget this day and its slot, and offer the others
            self.s["pending"] = None
            self.set_stage("collect")
            d = self.s["draft"]
            self.s.setdefault("excluded_dates", [])
            if pending.get("date") and pending["date"] not in self.s["excluded_dates"] and \
                    not re.search(r"\btime\b|\bslot\b|samay|समय|நேரம்", text, re.I):
                self.s["excluded_dates"].append(pending["date"])     # "a different day or time" keeps the day open
            d.pop("date", None)
            d.pop("slot", None)
            return self._reattempt_flow(Understanding(intents=["want_it"]))
        if u.has("yes_but") and not changes:
            # "yes, but not home, bring it to my office": not a yes; find out what to change
            self.s["pending"] = None
            self.set_stage("collect")
            if (u.has("other_place") or ADDRESS_CHANGED_RE.search(text)) and self.allowed("address_update"):
                self.s["focus"] = "address"
                if pending.get("action") == "reattempt":
                    self.s["draft"].update({"date": pending["date"], "slot": pending["slot"]})
                    self.s["schedule_after_address"] = True
                self.say("ask_other_address")
            else:
                self.say("confirm_change")
            return self.r
        if self._contradicts(u, pending):
            changes = True
            if pending.get("action") == "reattempt" and (u.has("address") or u.has("pincode_only")):
                self.s["schedule_after_address"] = True    # keep the agreed day for after the new address
        if pending.get("action") == "address_update" and u.has("schedule") and u.has("yes") and not changes:
            self._remember_schedule(u)            # "theek hai, kal subah bhej dena": book that right after the address
        if pending.get("action") == "prepaid" and u.has("schedule") and u.has("yes") and not u.has("no") \
                and not u.has("address") and "?" not in text and not re.search(r"\bbut\b|lekin|लेकिन|ஆனா", text, re.I):
            # "haan aur kal shaam ko bhej dena": switch to online payment, then book that day
            self._remember_schedule(u)
            return self._execute(pending)
        plain = plain_yes(text, self._pending_words(pending))
        if u.has("yes") and not u.has("no") and not changes and plain:
            return self._execute(pending)
        doubt = bool(CONTRAST_RE.search(norm(text)))
        if not changes and (not u.has("no") or pending.get("action") == "rto") and not doubt \
                and self._reaffirms(u, pending, text):
            if u.has("discount") and not self.s.get("told_no_promise"):
                self.say("no_promise_short")
            return self._execute(pending)
        if u.has("discount") and not changes:
            self._no_promise()
            return self.r
        if u.has("discount") and not self.s.get("told_no_promise"):
            self.s["told_no_promise"] = True
            self.say("no_promise_short")
        if pending.get("action") == "rto" and u.has("not_ordered") and not u.has("want_it") and not u.has("schedule") \
                and restates(text, "rto"):
            # "No, I never ordered it, I'm sure" after the family check: they insist, so we return it (Ritu: don't fight)
            return self._execute(pending)
        if changes or u.has("prepaid") or u.has("not_ordered") or u.has("dont_want"):
            self.s["pending"] = None
            self.set_stage("collect")
            return self._collect(u, text)
        if u.has("no"):
            self.s["pending"] = None
            self.set_stage("collect")
            self.say("confirm_change")
            return self.r
        if ADDRESS_CHANGED_RE.search(text) and self.allowed("address_update"):
            # "yes ok, but my address has changed": not a yes; get the new address, keep the agreed day
            self.s["pending"] = None
            self.set_stage("collect")
            self.s["focus"] = "address"
            if pending.get("action") == "reattempt":
                self.s["draft"].update({"date": pending["date"], "slot": pending["slot"]})
                self.s["schedule_after_address"] = True
            self.say("ask_other_address")
            return self.r
        if self._answer_questions(u, question=t("confirm_reask", self.lang)):
            return self.r
        if u.has("offtopic"):
            self.say("redirect", question=t("confirm_reask", self.lang))
            return self.r
        if u.has("yes") and doubt and "?" not in text:
            self.s["pending"] = None          # "yes, but ...": ask what to change rather than repeat the question
            self.set_stage("collect")
            self.say("confirm_change")
            return self.r
        self.say("confirm_reask")
        return self.r

    @staticmethod
    def _pending_words(pending: dict) -> set[str]:
        """Words that only repeat what we read back (the address, "return", "online") still count as a plain yes."""
        act = pending.get("action")
        words: set[str] = set()
        if act == "address_update":
            for k in ("line1", "landmark", "pincode", "city"):
                words |= set(re.split(r"[\s,.\-]+", str(pending.get(k) or "").lower()))
            words |= {"new", "address", "landmark", "pincode", "pin", "update", "updated", "change", "naya", "pata", "नया", "पता",
                      "புது", "அட்ரஸ்", "முகவரி"}
        elif act == "rto":
            words |= {"return", "returned", "cancel", "cancelled", "it", "back", "wapas", "vapas", "kar", "do", "वापस", "कर",
                      "दो", "रद्द", "cancel", "திருப்பி", "அனுப்புங்க", "அனுப்பிடுங்க", "கேன்சல்", "பண்ணுங்க", "ok"}
        elif act == "reattempt" and pending.get("date"):
            d = date.fromisoformat(pending["date"])
            words |= {str(d.day), f"{d.day}th", f"{d.day}st", f"{d.day}nd", f"{d.day}rd"}
        elif act == "prepaid":
            words |= {"switch", "it", "online", "prepaid", "link", "pay", "payment", "send", "ऑनलाइन", "लिंक", "ஆன்லைன்", "லிங்க்"}
        return {w for w in words if w}

    def _changes_pending_write(self, u: Understanding, out: dict, text: str) -> bool:
        pend = {k: v for k, v in out.items() if k != "write"}
        if u.has("no") or CONTRAST_RE.search(norm(text)):
            return any(u.has(i) for i in ("schedule", "address", "pincode_only", "prepaid", "dont_want", "not_ordered",
                                          "want_it", "no", "keep_it")) or self._has_new_details(u, pend)
        return self._contradicts(u, pend) or self._has_new_details(u, pend)

    def _reaffirms(self, u: Understanding, pending: dict, text: str = "") -> bool:
        """"send it tomorrow morning then" to "tomorrow morning, correct?" is a yes; so is "any day is fine".
        Only a pure restatement counts: every word must be a yes word or about this very outcome."""
        act = pending.get("action")
        if act == "rto":
            returnish = u.has("dont_want") or u.has("not_ordered") or \
                re.search(r"\breturn|\bcancel|\bwapas|\bvapas|\bnot needed\b|\bsend (?:it )?back\b|\btake (?:it )?back\b|वापस|रद्द|திருப்பி|கேன்சல்", text, re.I)
            return bool(returnish) and not u.has("want_it") and not u.has("schedule") and restates(text, "rto")
        if act == "reattempt" and not plain_yes(text, require_yes=False):
            return False
        if act == "reattempt":
            if u.has("any_day") or (u.slot == "any" and not u.day):
                return True
            if u.has("schedule") and (u.day or u.slot):
                d = D.resolve_day(u.day, self.ctx.now()) if u.day else None
                same_day = d is None or d.isoformat() == pending.get("date")
                same_slot = u.slot in (None, "any", pending.get("slot"))
                return same_day and same_slot and (u.has("want_it") or u.has("yes") or bool(u.day and u.slot))
        if act == "prepaid":
            return u.has("prepaid") and not u.has("address") and restates(text, "prepaid")
        return False

    def _contradicts(self, u: Understanding, pending: dict) -> bool:
        """The customer is asking for something other than what we are about to confirm."""
        act = pending.get("action")
        if act == "rto":
            return any(u.has(i) for i in ("want_it", "schedule", "address", "pincode_only", "prepaid", "dispute", "far_date"))
        if act in ("reattempt", "address_update", "prepaid"):
            return any(u.has(i) for i in ("far_date", "not_ordered")) or (u.has("dont_want") and not u.has("want_it")) \
                or (act != "address_update" and (u.has("address") or u.has("pincode_only")))
        return False

    def _answer_questions(self, u: Understanding, question: str = "") -> bool:
        """Answer a question (what's inside, how much, is this real) instead of repeating ourselves."""
        keys = [k for i, k in (("trust", "trust"), ("item_info", "item_info"), ("status_question", "status_answer")) if u.has(i)]
        if not keys:
            return False
        done = self.s.setdefault("answered", [])
        fresh = [k for k in keys if k not in done]
        if not fresh:
            # asked again: one plain, complete answer instead of repeating the same lines
            self.say("reassure_repeat", question=question)
            return True
        start = len(self.r.replies)
        for n, k in enumerate(fresh):
            self.say(k, question=question if n == len(fresh) - 1 else "")
            if k not in done:
                done.append(k)
        if len(self.r.replies) - start > 1:     # one message, not a burst of bubbles
            merged = " ".join(x.strip() for x in self.r.replies[start:])
            self.r.replies[start:] = [merged]
        return True

    def _has_new_details(self, u: Understanding, pending: dict) -> bool:
        if u.has("reject_time") or u.has("far_date"):
            return True
        if pending.get("action") == "reattempt":
            if u.slot and u.slot not in ("any", pending.get("slot")):
                return True                          # "yes any time" keeps the slot we read back
            if u.day:
                d = D.resolve_day(u.day, self.ctx.now())
                return bool(d and d.isoformat() != pending.get("date"))
            return False
        if pending.get("action") == "address_update":
            a = u.address
            return bool(a and ((a.pincode and a.pincode != pending.get("pincode")) or a.bad_pincode
                               or (a.line1 and len(a.line1) > 4 and _norm_addr(a.line1) != _norm_addr(pending.get("line1")))))
        return bool(u.has("schedule") or u.has("address"))

    # -- collection -----------------------------------------------------------------
    def _collect(self, u: Understanding, text: str) -> TurnResult:
        s = self.s
        if s["stage"] == "open":
            self.set_stage("collect", "in_progress")

        d0 = s["draft"]
        if u.has("dispute") and s.get("focus") == "address" and s.get("asked_landmark") and d0.get("line1") \
                and d0.get("pincode") and not d0.get("landmark") and find_landmark(text):
            self._answer_questions(u)          # "landmark toh Mother Dairy hai... par courier aaya hi nahi"
            return self._address_flow(AddressParse(landmark=find_landmark(text)), text)
        if u.has("dispute"):
            self.r.events.append(("COURIER_DISPUTE", {"reason_code": self.ndr.get("reason_code")}))
            s["focus"] = "reattempt"
            if u.has("far_date") and not self._day_in_window(u):
                return self._far_date()
            if not (u.has("schedule") or u.has("reject_time") or u.has("address")):
                self._answer_questions(u)
                s["dispute_acked"] = True
                self.say("dispute", question=t("q_schedule", self.lang))
                return self.r
            if not s.get("dispute_acked"):
                self.say("dispute_ack")            # "sorry, flagged it", then book what they asked for
            s["dispute_acked"] = True
            self._answer_questions(u)
            if u.has("address") or u.has("pincode_only"):
                if u.has("schedule"):
                    self._remember_schedule(u)
                return self._address_flow(u.address or AddressParse(), text)
            return self._reattempt_flow(u)
        acting = any(u.has(i) for i in ("schedule", "address", "pincode_only", "prepaid", "dont_want", "not_ordered",
                                        "far_date", "reject_time"))
        if acting:
            self._answer_questions(u)          # "what's inside? ok send it tomorrow": answer, then act
        if u.has("discount") and acting and not s.get("told_no_promise"):
            s["told_no_promise"] = True
            self.say("no_promise_short")
        pick = text.strip(" .)").lower()
        if getattr(self, "prev_asked", None) == "far_choice" and pick in ("1", "2", "3", "4"):
            choices = s.get("far_choices") or []
            choice = choices[int(pick) - 1] if int(pick) <= len(choices) else None
            if choice == "someone":
                return self._reattempt_flow(Understanding(intents=["want_it"]))
            if choice == "address":
                s["focus"] = "address"
                self.say("ask_address")
                return self.r
            if choice == "return":
                return self._propose_rto(not_ordered=False)
            if choice == "team":
                return self._handoff_human()
        if u.has("far_date") and not self._day_in_window(u) and not (u.has("dont_want") or u.has("not_ordered")):
            return self._far_date()
        # Merge partial details first so a later "Sorry, 411021" completes the address.
        if u.has("not_ordered") and not u.has("want_it"):
            return self._propose_rto(not_ordered=True)
        if u.has("dont_want") and not (u.has("schedule") and u.has("want_it")):
            return self._propose_rto(not_ordered=False)
        if u.has("discount") and not (u.has("schedule") or u.has("address") or u.has("prepaid")):
            return self._no_promise()
        if u.has("prepaid") and (u.has("address") or u.has("pincode_only")) and self.allowed("address_update"):
            s["wants_prepaid"] = True          # address first; the payment link after
            if u.has("schedule"):
                self._remember_schedule(u)
            return self._address_flow(u.address or AddressParse(), text)
        if u.has("prepaid") and PAY_QUESTION_RE.search(text) and not u.has("schedule") and self.allowed("prepaid"):
            s["focus"] = "cod"
            self.say("payment_options")          # "cash or UPI?" is a question, not a request to switch
            s["asked"] = "pay_online"
            return self.r
        if u.has("prepaid") and u.has("schedule") and self.allowed("reattempt"):
            s["wants_prepaid"] = True          # book the day first, then offer the online payment
            return self._reattempt_flow(u)
        if u.has("prepaid"):
            if self.allowed("prepaid"):
                return self._propose_prepaid()
            self.say("action_not_allowed", question=self.question())
            return self.r
        d0 = s["draft"]
        if s["focus"] == "address" and s.get("asked_landmark") and d0.get("line1") and d0.get("pincode") \
                and not d0.get("landmark") and not (u.address and (u.address.pincode or u.address.bad_pincode)) \
                and not HOUSE_MARK_RE.search(text) and not (u.has("yes") and len(text.split()) <= 3) \
                and not (u.has("no") and len(text.split()) <= 3) and not self._has_action(u):
            # answer to "any landmark?" that happens to mention a number or "near": it is the landmark
            self._answer_questions(u)
            return self._address_flow(AddressParse(landmark=self._as_landmark(text)), text)
        if u.has("address") or u.has("pincode_only") or (s["focus"] == "address" and self._address_in_progress()):
            if u.has("address") or u.has("pincode_only"):
                if u.has("schedule") and self.allowed("address_update"):
                    self._remember_schedule(u)   # "deliver tomorrow morning to Flat 202 ...": address first, then the day
                return self._address_flow(u.address or AddressParse(), text)
        if u.has("schedule") and s["focus"] == "address" and self._address_in_progress() and self.allowed("address_update") \
                and not u.has("far_date"):
            if s["draft"].get("line1"):
                self._remember_schedule(u)      # "kal tak bhej do" while we still need the address: note it, finish the address
                return self._address_flow(AddressParse(), text)
            for k in ("pincode", "landmark"):     # only a stray pincode so far: they want a re-attempt, not a new address
                s["draft"].pop(k, None)
            s["focus"] = "reattempt"
        if u.has("schedule") or u.has("reject_time") or (u.has("want_it") and s["focus"] in ("reattempt", "refused", "cod")):
            return self._reattempt_flow(u)
        if u.has("same_address") and not self._has_action(u):
            s["focus"] = "reattempt"
            if s.pop("schedule_after_address", None) and (s["draft"].get("date") or s["draft"].get("slot")):
                return self._reattempt_flow(Understanding(intents=["want_it"]))   # the day they gave earlier
            self.say("same_address_ok", question=t("q_schedule", self.lang))
            return self.r
        if s["focus"] == "address" and self._address_in_progress() and not u.has("offtopic") and not self._has_action(u):
            # e.g. answer to "any landmark?" without address keywords
            if u.has("yes") and len(text.split()) <= 3:
                if s["draft"].get("landmark"):
                    return self._address_flow(AddressParse(), text)   # nothing new: read the address back again
                self.say("ask_landmark_text")      # "yes" is an answer, not a landmark
                return self.r
            return self._address_flow(AddressParse(landmark=self._as_landmark(text)), text)
        if u.has("no_cash"):
            s["focus"] = "cod"
            self.say("no_cash_offer")
            return self.r
        if (u.has("trust") or u.has("item_info")) and self._answer_questions(u, question=self.question()):
            return self.r
        if u.has("pickup"):
            self.say("pickup", question=self.question())
            return self.r
        if u.has("offtopic"):
            self.say("redirect", question=self.question())
            return self.r
        if u.has("yes") or u.has("want_it"):
            return self._on_bare_yes()
        if u.has("no") and s["focus"] in ("reattempt", "refused"):
            return self._propose_rto(not_ordered=False)
        if u.has("status_question") and self._answer_questions(u, question=self.question()):
            return self.r
        if u.has("greeting"):
            self.say("greeting_reply", question=self.question())
            return self.r
        # Nothing matched (rules and LLM): clarify, then hand off.
        s["unknown_count"] = s.get("unknown_count", 0) + 1
        if s["unknown_count"] >= 3:
            self.say("handoff_stuck")
            self.set_stage("handoff", "needs_ops")
            s["handoff_reason"] = "stuck"
            self.r.events.append(("HANDOFF", {"reason": "could not understand"}))
            return self.r
        self.say("clarify" if s["unknown_count"] < 2 else "clarify_offer_human", question=self.question())
        return self.r

    def _on_bare_yes(self) -> TurnResult:
        focus = self.s["focus"]
        d = self.s["draft"]
        if getattr(self, "prev_asked", None) == "slot" and d.get("date") and not d.get("slot"):
            # a bare "yes" to "morning, afternoon or evening?" picks none of them: ask again ("any time" is handled apart)
            return self._reattempt_flow(Understanding(intents=["want_it"]))
        if focus == "address":
            self.say("ask_address")
        elif focus == "cod" and self.allowed("prepaid") and getattr(self, "prev_asked", None) == "pay_online":
            return self._propose_prepaid()       # "yes" to "would you like to pay online?"
        elif focus == "cod" and self.allowed("prepaid"):
            self.say("no_cash_offer")
        else:
            self.s["focus"] = "reattempt"
            return self._reattempt_flow(Understanding(intents=["want_it"]))
        return self.r

    @staticmethod
    def _has_action(u: Understanding) -> bool:
        return any(u.has(i) for i in ("schedule", "want_it", "dont_want", "not_ordered", "prepaid", "discount", "far_date",
                                      "human", "stop", "dispute", "reject_time"))

    def _remember_schedule(self, u: Understanding) -> None:
        draft, now = self.s["draft"], self.ctx.now()
        if u.day:
            d = D.resolve_day(u.day, now)
            if d and D.check_date(d, now)[0]:
                draft["date"] = d.isoformat()
        if u.slot:
            draft["slot"] = u.slot
        self.s["schedule_after_address"] = True

    def _day_in_window(self, u: Understanding) -> bool:
        if not u.day:
            return False
        d = D.resolve_day(u.day, self.ctx.now())
        return bool(d and D.check_date(d, self.ctx.now())[0])

    def _far_date(self) -> TurnResult:
        """The customer can only take it later than we may re-attempt: say so and offer what we can do."""
        now = self.ctx.now()
        if self.s.get("far_told"):
            # second time: they need something we can't do on chat, so the desk decides (hold, RTO, other address)
            self.say("far_handoff")
            self.set_stage("handoff", "needs_ops")
            self.r.events.append(("HANDOFF", {"reason": "wants delivery beyond the re-attempt window"}))
            return self.r
        self.s["far_told"] = True
        self.s["focus"] = "reattempt"
        self.s["draft"].pop("date", None)
        opts = [t("far_opt_someone", self.lang, options=_date_options(now, self.lang))]
        if self.allowed("address_update"):
            opts.append(t("far_opt_address", self.lang))
        if self.allowed("rto"):
            opts.append(t("far_opt_return", self.lang))
        opts.append(t("far_opt_team", self.lang))
        listed = "\n".join(f"{i}. {o}" for i, o in enumerate(opts, 1))
        self.s["asked"] = "far_choice"
        self.s["far_choices"] = ["someone"] + (["address"] if self.allowed("address_update") else []) + \
            (["return"] if self.allowed("rto") else []) + ["team"]
        self.say("date_far", date=human_date(D.allowed_dates(now)[-1], self.lang), choices=listed)
        self.r.events.append(("DATE_OUTSIDE_WINDOW", {}))
        return self.r

    def _no_promise(self) -> TurnResult:
        prepaid = t("offers_prepaid", self.lang) if self.allowed("prepaid") else ""
        offers = t("offers", self.lang, prepaid=prepaid)
        if self.s.get("told_no_promise"):
            self.say("no_promise_again", offers=offers)   # said it already: don't repeat the same refusal word for word
        else:
            self.say("no_promise", offers=offers)
        self.s["told_no_promise"] = True
        self.r.events.append(("NO_PROMISE", {}))
        return self.r

    # -- RTO ------------------------------------------------------------------------
    def _propose_rto(self, not_ordered: bool) -> TurnResult:
        if not self.allowed("rto"):
            self._handoff_human()
            return self.r
        reason = "Customer says not ordered" if not_ordered else "Customer does not want the order"
        self.s["pending"] = {"action": "rto", "reason": reason}
        self.set_stage("confirm")
        self.say("confirm_rto_not_ordered" if not_ordered else "confirm_rto")
        return self.r

    # -- prepaid --------------------------------------------------------------------
    def _propose_prepaid(self) -> TurnResult:
        self.s["pending"] = {"action": "prepaid"}
        self.set_stage("confirm")
        self.say("confirm_prepaid")
        return self.r

    # -- reattempt ------------------------------------------------------------------
    def _reattempt_flow(self, u: Understanding) -> TurnResult:
        if not self.allowed("reattempt"):
            self.say("action_not_allowed", question=t("q_refused", self.lang))
            return self.r
        s = self.s
        s["focus"] = "reattempt"
        draft = s["draft"]
        now = self.ctx.now()
        rejected_day = rejected_slot = False
        if u.not_day:
            nd = D.resolve_day(u.not_day, now)
            if nd:
                s.setdefault("excluded_dates", [])
                if nd.isoformat() not in s["excluded_dates"]:
                    s["excluded_dates"].append(nd.isoformat())
                if draft.get("date") == nd.isoformat():
                    draft.pop("date", None)
                rejected_day = True
        if u.not_slot:
            s.setdefault("excluded_slots", [])
            if u.not_slot not in s["excluded_slots"]:
                s["excluded_slots"].append(u.not_slot)
            if draft.get("slot") == u.not_slot:
                draft.pop("slot", None)
            rejected_slot = True
        if u.day:
            d = D.resolve_day(u.day, now)
            if d:
                draft["date"] = d.isoformat()
        if u.slot:
            draft["slot"] = u.slot
        if u.after_day and not u.day:
            # "Wednesday tak busy hoon": the first open day after that one
            ad = D.resolve_day(u.after_day, now)
            if ad:
                draft.pop("date", None)
                later = [d for d in D.allowed_dates(now) if d > ad and d.isoformat() not in s.get("excluded_dates", [])]
                if not later:
                    return self._far_date()
                draft["date"] = later[0].isoformat()
        if u.has("any_day") and not draft.get("date"):
            first = self._first_open_day(now)
            if first:
                draft["date"] = first.isoformat()
                draft.setdefault("slot", "any")
        if draft.get("slot") == "any" and draft.get("date"):
            draft["slot"] = self._earliest_slot(date.fromisoformat(draft["date"]), now)
        if draft.get("date"):
            d = date.fromisoformat(draft["date"])
            ok, problem, suggestion = D.check_date(d, now)
            if not ok:
                if problem == "sunday" and suggestion:
                    draft["date"] = suggestion.isoformat()
                    if draft.get("slot"):
                        s["pending"] = {"action": "reattempt", "date": draft["date"], "slot": draft["slot"]}
                        self.set_stage("confirm")
                        self.say("date_sunday", date=human_date(suggestion, self.lang),
                                 slot=human_slot(draft["slot"], self.lang))
                    else:
                        self.say("date_sunday_noslot", date=human_date(suggestion, self.lang))
                    return self.r
                draft.pop("date", None)
                if problem == "too_far":
                    return self._far_date()
                key = "date_past"
                last = D.allowed_dates(now)[-1]
                self.say(key, date=human_date(last, self.lang), options=_date_options(now, self.lang))
                return self.r
        if draft.get("date") and draft["date"] in s.get("excluded_dates", []) and not u.day:
            draft.pop("date", None)
        if not draft.get("date"):
            key = "ask_day_other" if rejected_day or s.get("excluded_dates") else "ask_day"
            self.say(key, options=_date_options(now, self.lang, s.get("excluded_dates")))
            return self.r
        if not draft.get("slot"):
            d0 = date.fromisoformat(draft["date"])
            left = [x for x in D.SLOTS if D.slot_open(d0, x, now)]
            if not left:
                # "deliver today" at 9:45 pm: no slot is left that day, say so and offer the other days
                draft.pop("date", None)
                s.setdefault("excluded_dates", [])
                if d0.isoformat() not in s["excluded_dates"]:
                    s["excluded_dates"].append(d0.isoformat())
                self.say("today_over", options=_date_options(now, self.lang, s["excluded_dates"]))
                return self.r
            d_h = human_date(d0, self.lang)
            if len(left) < len(D.SLOTS) and not (rejected_slot or s.get("excluded_slots")):
                # later today: offer only the slots still open
                self.say("ask_slot_other", date=d_h, options=", ".join(human_slot(x, self.lang) for x in left))
                s["asked"] = "slot"
                return self.r
            if rejected_slot or s.get("excluded_slots"):
                opts = [human_slot(x, self.lang) for x in D.SLOTS if x not in s.get("excluded_slots", [])] or \
                    [human_slot(x, self.lang) for x in D.SLOTS]
                self.say("ask_slot_other", date=d_h, options=", ".join(opts))
            else:
                self.say("ask_slot", date=d_h)
            s["asked"] = "slot"
            return self.r
        d = date.fromisoformat(draft["date"])
        if not D.slot_open(d, draft["slot"], now):
            # "today evening" at 8 pm: the TMS would accept it, but no courier can come
            left = [x for x in D.SLOTS if D.slot_open(d, x, now)]
            gone = draft.pop("slot")
            if left:
                self.say("slot_over", slot=human_slot(gone, self.lang),
                         options=", ".join(human_slot(x, self.lang) for x in left))
                s["asked"] = "slot"
                return self.r
            draft.pop("date", None)
            s.setdefault("excluded_dates", [])
            if d.isoformat() not in s["excluded_dates"]:
                s["excluded_dates"].append(d.isoformat())
            self.say("today_over", options=_date_options(now, self.lang, s["excluded_dates"]))
            return self.r
        s["pending"] = {"action": "reattempt", "date": draft["date"], "slot": draft["slot"]}
        self.set_stage("confirm")
        self.say("confirm_reattempt", date=human_date(date.fromisoformat(draft["date"]), self.lang),
                 slot=human_slot(draft["slot"], self.lang))
        return self.r

    def _first_open_day(self, now: datetime) -> date | None:
        excluded = self.s.get("excluded_dates", [])
        for d in D.allowed_dates(now):
            if d.isoformat() in excluded:
                continue
            if d == D.today_ist(now) and now.astimezone(D.IST).hour >= 15:
                continue                       # too late for today's evening run
            return d
        return None

    def _earliest_slot(self, d: date, now: datetime) -> str:
        excluded = self.s.get("excluded_slots", [])
        ok = [x for x in D.SLOTS if x not in excluded] or list(D.SLOTS)
        if d == D.today_ist(now):
            hour = now.astimezone(D.IST).hour
            starts = {"morning": 9, "afternoon": 12, "evening": 16}
            later = [x for x in ok if starts.get(x, 0) > hour] or [x for x in ok if D.slot_open(d, x, now)]
            ok = later or ok[-1:]
        return ok[0]

    # -- address ----------------------------------------------------------------------
    def _address_in_progress(self) -> bool:
        d = self.s["draft"]
        return any(d.get(k) for k in ("line1", "pincode", "landmark")) or self.s.get("asked_landmark")

    @staticmethod
    def _as_landmark(text: str) -> str:
        low = text.strip().lower().strip(" .!")
        from .nlu import LANDMARK_NEG_RE, LANDMARK_WORD_RE, NO_LANDMARK_RE
        if LANDMARK_WORD_RE.search(text) and LANDMARK_NEG_RE.search(text) and len(text.split()) <= 8:
            return "-"                          # "there isn't any landmark", "அடையாளம் எதுவும் இல்ல"
        if low in {"no", "none", "nahi", "nahi hai", "no landmark", "koi nahi", "नहीं", "இல்லை", "na", "nothing",
                   "kuch na", "kuch nahi", "kuchh nahi", "कुछ नहीं", "koi na", "nope", "illa"} \
                or NO_LANDMARK_RE.search(text):
            return "-"
        p = AddressParse()
        from .nlu import LANDMARK_PREFIX, LANDMARK_SUFFIX
        from .nlu import clean_landmark
        txt = clean_landmark(text)
        m = LANDMARK_PREFIX.match(txt) or LANDMARK_SUFFIX.match(txt)
        p.landmark = (m.group(1) if m else txt).strip(" .")
        return p.landmark

    def _address_flow(self, a: AddressParse, text: str) -> TurnResult:
        if not self.allowed("address_update"):
            self._handoff_human()
            return self.r
        s = self.s
        s["focus"] = "address"
        d = s["draft"]
        if a.line1 and (not d.get("line1") or (len(a.line1) > 4 and _addressy(a.line1))):
            d["line1"] = a.line1     # a later "pincode... wait let me check 411006" must not replace a good line
        if a.landmark:
            d["landmark"] = a.landmark
        if a.bad_pincode:
            s["rejected_pincodes"].append(a.bad_pincode)
            d.pop("pincode", None)
            self.r.events.append(("PINCODE_REJECTED", {"reason": "format"}))
            self.say("pincode_invalid", pin=a.bad_pincode)
            return self.r
        if a.pincode:
            orig_pin = str((self.ndr.get("address") or {}).get("pincode") or "")
            if not same_region(a.pincode, orig_pin):
                d.pop("pincode", None)
                self.r.events.append(("PINCODE_REJECTED", {"reason": "other region"}))
                self.say("pincode_wrong_region", pin=a.pincode, region=pin_region(a.pincode),
                         city=(self.ndr.get("address") or {}).get("city", ""))
                return self.r
            try:
                res = self.ctx.check_pincode(a.pincode)
            except Exception as exc:
                # fail closed: never write an address whose pincode we could not check
                self.r.events.append(("PINCODE_CHECK_FAILED", {"error": str(exc)[:200]}))
                d.pop("pincode", None)
                self.say("pincode_check_failed", pin=a.pincode)
                return self.r
            if not res.get("valid", False):
                s["rejected_pincodes"].append(a.pincode)
                d.pop("pincode", None)
                self.r.events.append(("PINCODE_REJECTED", {"reason": "invalid"}))
                self.say("pincode_invalid", pin=a.pincode)
                return self.r
            if not res.get("serviceable", False):
                s["rejected_pincodes"].append(a.pincode)
                d.pop("pincode", None)
                self.r.events.append(("PINCODE_REJECTED", {"reason": "unserviceable"}))
                self.say("pincode_unserviceable", pin=a.pincode)
                return self.r
            d["pincode"] = a.pincode
        if not d.get("line1"):
            self.say("ask_missing_line1")
            return self.r
        if not d.get("pincode"):
            if self.prev_asked == "pincode":
                self.say("ask_missing_pincode_again")   # don't repeat the same line; offer the way out
            else:
                self.say("ask_missing_pincode")
            self.s["asked"] = "pincode"
            return self.r
        if not d.get("landmark"):
            found = find_landmark(text) if text else None
            if found:
                d["landmark"] = found
        if not d.get("landmark") and str(self.ndr.get("reason_code") or "").upper() != "ADDRESS_ISSUE":
            d["landmark"] = "-"                  # only ask for a landmark when the courier couldn't find the place
        if not d.get("landmark"):
            if not s.get("asked_landmark"):
                s["asked_landmark"] = True
                self.say("ask_missing_landmark")
                return self.r
            d["landmark"] = "-"
        from .pincodes import city_for
        city = city_for(d["pincode"], d["line1"] + " " + (text or ""), (self.ndr.get("address") or {}).get("city", ""))
        s["pending"] = {"action": "address_update", "line1": d["line1"], "landmark": d["landmark"],
                        "pincode": d["pincode"], "city": city}
        self.set_stage("confirm")
        self.say("confirm_address", line1=d["line1"], landmark=d["landmark"], pincode=d["pincode"], city=city)
        return self.r

    # -- write-back -------------------------------------------------------------------
    def _already_actioned(self, exc: AlreadyActioned, pending: dict) -> TurnResult:
        self.r.events.append(("WRITE_SKIPPED_ALREADY_ACTIONED", {"action": pending.get("action"), "found": exc.kind,
                                                                  **exc.detail}))
        self.s["pending"] = None
        if exc.kind == "opted_out":
            self.s["outcome"] = {"action": "opt_out", "existing": True}
            self.set_stage("opted_out", "opted_out")
            return self.r                      # opted out earlier: say nothing at all
        if exc.kind == "rto":
            self.s["outcome"] = {"action": "rto", "existing": True}
            self.set_stage("done", "resolved")
            self.say("already_returning")
            return self.r
        nd = exc.detail
        summary = f"{human_date(date.fromisoformat(nd['date']), self.lang)}, {human_slot(nd['slot'], self.lang)}" \
            if nd.get("date") and nd.get("slot") else "another time"
        self.s["outcome"] = {"action": "reattempt", "date": nd.get("date"), "slot": nd.get("slot"), "existing": True}
        self.set_stage("done", "resolved")
        self.say("already_booked", summary=summary)
        return self.r

    def _rejected(self, exc: TMSValidationError, pending: dict) -> TurnResult:
        """Tell the customer the real reason the TMS gave, never a made-up one."""
        action = pending.get("action")
        code = (exc.code or "").upper()
        self.r.events.append(("TMS_WRITE_REJECTED", {"action": action, "code": exc.code, "error": str(exc)[:200]}))
        self.s["pending"] = None
        self.set_stage("collect")
        now = self.ctx.now()
        if code == "OPTED_OUT":
            self.s["outcome"] = {"action": "opt_out", "existing": True}
            self.set_stage("opted_out", "opted_out")
            return self.r
        if action == "reattempt" and code in ("BAD_DATE", "INVALID_DATE", "DATE_OUT_OF_RANGE"):
            self.s["draft"].pop("date", None)
            d = date.fromisoformat(pending["date"])
            if d < D.today_ist(now):
                self.say("date_past", options=_date_options(now, self.lang))
            else:
                self.say("date_not_allowed", date=human_date(d, self.lang), options=_date_options(now, self.lang))
            return self.r
        if action == "address_update" and code in ("BAD_PINCODE", "UNSERVICEABLE", "PINCODE_NOT_SERVICEABLE"):
            self.s["draft"].pop("pincode", None)
            self.s.setdefault("rejected_pincodes", []).append(pending.get("pincode"))
            self.say("pincode_unserviceable" if "SERVICE" in code else "pincode_invalid", pin=pending.get("pincode"))
            return self.r
        why = re.sub(r"[^\w\s.,:-]", "", str(getattr(exc, "message", None) or exc))[:80] or code or "rejected"
        self.say("tms_rejected", why=why)
        self.set_stage("handoff", "needs_ops")
        return self.r

    def _execute(self, pending: dict) -> TurnResult:
        action = pending.get("action")
        try:
            if action == "reattempt" and not D.slot_open(date.fromisoformat(pending["date"]), pending["slot"],
                                                         self.ctx.now()):
                self.s["pending"] = None             # the slot ran out while we waited for the "yes"
                self.set_stage("collect")
                self.s["draft"].update({"date": pending["date"], "slot": pending["slot"]})
                return self._reattempt_flow(Understanding(intents=["want_it"]))
            seq = (self.s.get("write_seq") or {}).get(action, 0)
            salt = {"_salt": f"c{seq}"} if seq else {}   # a change counter: A, B, A again is a new write, retries are not
            if action == "reattempt":
                payload = {"date": pending["date"], "slot": pending["slot"], **salt}
                if self.s.get("replace_booking"):
                    payload["replaces"] = self.s["replace_booking"]    # our own booking, changed by the customer
                res = self.ctx.write("reattempt", payload)
            elif action == "address_update":
                res = self.ctx.write("address", {"line1": pending["line1"], "landmark": pending["landmark"],
                                                 "city": pending["city"], "pincode": pending["pincode"], **salt})
            elif action == "prepaid":
                res = self.ctx.write("payment-mode", {"mode": "prepaid"})
            elif action == "rto":
                res = self.ctx.write("rto", {"reason": pending.get("reason", "Customer refused")})
            else:
                return self._collect(Understanding(intents=["unknown"]), "")
        except AlreadyActioned as exc:
            return self._already_actioned(exc, pending)
        except TMSValidationError as exc:
            return self._rejected(exc, pending)
        except (TMSUnavailable, Exception) as exc:  # noqa: BLE001
            self.r.events.append(("TMS_WRITE_FAILED", {"action": action, "error": str(exc)[:200]}))
            self.s["outcome"] = {**pending, "write": "pending"}
            self.set_stage("handoff", "write_pending")
            self.say("write_pending")
            return self.r

        self.s["outcome"] = {**pending}
        self.s["pending"] = None
        ws = dict(self.s.get("write_seq") or {})
        ws[action] = ws.get(action, 0) + 1
        self.s["write_seq"] = ws
        if action == "reattempt":
            self.s.pop("replace_booking", None)
            self.s["booked"] = True
        self.set_stage("done", "resolved")
        if action == "reattempt":
            d = date.fromisoformat(pending["date"])
            prepaid = str((self.ndr.get("payment_mode") or "")).lower().startswith("prepaid") or self.s.get("prepaid_done") \
                or self.s.get("wants_prepaid")     # online payment comes next: don't say "keep cash ready"
            key = "done_reattempt_prepaid" if prepaid else "done_reattempt"
            self.say(key, date=human_date(d, self.lang), slot=human_slot(pending["slot"], self.lang))
        elif action == "address_update":
            line, city = pending["line1"], pending.get("city", "")
            self.s["current_address"] = line if city and city.lower() in line.lower() else f"{line}, {city}".strip(", ")
            self.say("done_address")
        elif action == "prepaid":
            self.s["prepaid_done"] = True
            link = (res or {}).get("payment_link")
            link_line = t("payment_link_line", self.lang, link=link) if link else t("payment_link_sms", self.lang)
            self.say("done_prepaid", link_line=link_line)
        elif action == "rto":
            self.say("done_rto")
        self._followup(action)
        return self.r

    def _ship_booked(self) -> bool:
        try:
            ship = self.ctx.client.get_shipment(self.ctx.awb)
        except Exception:  # noqa: BLE001
            return False
        return bool(ship.get("next_attempt")) and str(ship.get("status") or "").upper() == "REATTEMPT_SCHEDULED"

    def _followup(self, action: str) -> None:
        """A second step the customer already asked for: the day after an address change, online payment after booking."""
        s, draft = self.s, self.s["draft"]
        if action in ("address_update", "prepaid") and s.pop("schedule_after_address", False) and self.allowed("reattempt"):
            if draft.get("date") and draft.get("slot") and draft["slot"] != "any":
                s["pending"] = {"action": "reattempt", "date": draft["date"], "slot": draft["slot"]}
                self.set_stage("confirm", "in_progress")
                self.say("confirm_reattempt", date=human_date(date.fromisoformat(draft["date"]), self.lang),
                         slot=human_slot(draft["slot"], self.lang))
            else:
                self.set_stage("collect", "in_progress")
                s["focus"] = "reattempt"
                self._reattempt_flow(Understanding(intents=["want_it"]))
        elif action == "address_update" and s.pop("wants_prepaid", False) and self.allowed("prepaid") \
                and str(self.ndr.get("payment_mode") or "").upper() == "COD":
            s["pending"] = {"action": "prepaid"}
            self.set_stage("confirm", "in_progress")
            self.say("confirm_prepaid")
        elif action == "reattempt" and s.pop("wants_prepaid", False) and self.allowed("prepaid") \
                and str(self.ndr.get("payment_mode") or "").upper() == "COD":
            s["pending"] = {"action": "prepaid"}
            self.set_stage("confirm", "in_progress")
            self.say("confirm_prepaid")
        elif action in ("address_update", "prepaid") and not s.get("booked") and self.allowed("reattempt") \
                and not self._ship_booked():
            # the courier still needs a day: ask now instead of leaving the shipment without a next attempt
            s["asked_day_after"] = True
            # not resolved until there is a day: the chat stays open, so the reminder, the call and the desk follow up
            self.set_stage("collect", "in_progress")
            s["focus"] = "reattempt"
            self.say("ask_day_after", options=_date_options(self.ctx.now(), self.lang, s.get("excluded_dates")))
