"""Safety: PII masking for logs and LLM prompts, and a guard against false promises."""
from __future__ import annotations

import logging
import re

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
API_KEY_RE = re.compile(r"\btms_[A-Za-z0-9]{8,}\b")
BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.I)
PINCODE_RE = re.compile(r"(?<!\d)\d{5,6}(?!\d)")
DIGITS_RE = re.compile(r"\d+")


# words that mark a place: a segment with one of these is treated as an address, digits or not
PLACE_RE = re.compile(
    r"\b(?:near|opp(?:osite)?|behind|beside|next to|nagar|colony|road|rd|street|st|lane|gali|sector|block|phase|"
    r"layout|society|apartments?|apts?|tower|villa|enclave|vihar|marg|chowk|bazaar|bazar|mohalla|basti|"
    r"village|gaon|ke paas|ke pass|ke saamne|ke samne|landmark|address|pata|mandir|masjid|church|temple|school|"
    r"hospital|station|market|flat|house|floor|plot|stay in|stay at|live in|living in|staying (?:in|at)|rehta|rehti|rehte)\b|रहता|रहती|रहते|"
    r"के\s*पास|के\s*सामने|के\s*पीछे|नगर|कॉलोनी|रोड|मार्ग|गली|मोहल्ला|गांव|गाँव|मंदिर|मस्जिद|स्कूल|अस्पताल|बाज़ार|बाजार|चौक|पता|मकान|फ्लैट|घर|"
    r"அருகில்|அருகே|எதிரில்|தெரு|சாலை|நகர்|கோயில்|பள்ளி|மருத்துவமனை|முகவரி|வீடு|வீட்டு", re.I)
# "my name is Sunita Devi", "mera naam Ravi hai", "मेरा नाम सुनीता देवी है", "என் பெயர் ராஜா"
SELF_NAME_RE = re.compile(
    r"((?:my name is|name is|mera naam|mera nam|naam hai)\s+)([A-Za-z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*)?)"
    r"|((?:मेरा\s*नाम|नाम)\s+)([\u0900-\u097F]+(?:\s+(?!है|हूँ|हूं)[\u0900-\u097F]+)?)"
    r"|((?:என்\s*பெயர்|என்\s*பேரு|பெயர்|பேரு)\s+)([\u0B80-\u0BFF]+)", re.I)


# case-sensitive on purpose: "This is Suresh Kadam speaking", "ask for my brother Amit Verma", "Ravi here"
CAP_NAME_RE = re.compile(
    r"((?:[Tt]his is|[Ii]t'?s|[Ii] am|[Ii]'m|[Aa]sk for|[Cc]all|[Mm]y (?:brother|sister|wife|husband|son|daughter|mother|father|"
    r"mom|dad|friend|neighbou?r|uncle|aunt|bhai|didi|cousin|colleague)|[Mm]ain|[Mm]era (?:bhai|beta|pati))\s+)"
    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")
CAP_SEQ_RE = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}\b")
_NOT_NAMES = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february",
              "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
              "i", "yes", "no", "ok", "okay", "please", "thanks", "thank", "hi", "hello", "the", "this", "that", "cash",
              "online", "upi", "stop", "agent", "courier", "delivery", "morning", "afternoon", "evening", "tomorrow", "today"}
HI_NAME_RE = re.compile(r"((?:मैं|में)\s+)([\u0900-\u097F]+(?:\s+[\u0900-\u097F]+)?)(?=\s+(?:बोल|बात कर))|"
                        r"(\b(?:main|mai|me)\s+)([A-Za-z]+(?:\s+[A-Za-z]+)?)(?=\s+bol\s+(?:raha|rahi|rhi|rha))", re.I)
NUM_WORDS = (r"zero|one|two|three|four|five|six|seven|eight|nine|oh|double|triple|ek|do|teen|char|chaar|paanch|panch|chhe|che|saat|aath|"
             r"nau|shunya|शून्य|एक|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|नौ|ஒன்று|இரண்டு|மூன்று|நான்கு|ஐந்து|ஆறு|ஏழு|எட்டு|ஒன்பது|பூஜ்ஜியம்")
NUM_RUN_RE = re.compile(r"(?:\b(?:" + NUM_WORDS + r")\b[\s,-]*){5,}", re.I)


def _mask_cap_names(text: str) -> str:
    text = CAP_NAME_RE.sub(lambda m: m.group(1) + ("<NAME>" if m.group(2).split()[0].lower() not in _NOT_NAMES else m.group(2)), text)
    text = HI_NAME_RE.sub(lambda m: (m.group(1) or m.group(3)) + "<NAME>", text)
    def seq(m: re.Match) -> str:
        words = m.group(0).split()
        return m.group(0) if all(w.lower() in _NOT_NAMES for w in words) else "<NAME>"
    return CAP_SEQ_RE.sub(seq, text)


def _mask_self_name(text: str) -> str:
    def sub(m: re.Match) -> str:
        for i in (1, 3, 5):
            if m.group(i):
                return m.group(i) + "<NAME>"
        return m.group(0)
    return SELF_NAME_RE.sub(sub, text)


def mask_pii(text: str, *, names: list[str] | None = None, address_parts: list[str] | None = None,
             strict: bool = False) -> str:
    """Mask phone numbers, emails, keys, known names and address fragments.

    strict=True (used for LLM prompts) also masks every digit run and any comma separated
    segment that contains a digit, because those are almost always house numbers,
    flats or pincodes.
    """
    if not text:
        return text
    out = API_KEY_RE.sub("<KEY>", text)
    out = BEARER_RE.sub(r"\1<KEY>", out)
    out = EMAIL_RE.sub("<EMAIL>", out)
    out = PHONE_RE.sub("<PHONE>", out)
    for part in address_parts or []:
        if part and len(part) >= 3:
            out = re.sub(re.escape(part), "<ADDRESS>", out, flags=re.I)
    for name in names or []:
        for token in (name or "").split():
            if len(token) >= 3:
                out = re.sub(rf"\b{re.escape(token)}\b", "<NAME>", out, flags=re.I)
    if strict:
        out = NUM_RUN_RE.sub("<PHONE> ", out)
        out = _mask_self_name(out)
        out = _mask_cap_names(out)
        segments = re.split(r"([,،،।.;!?\n])", out)
        segments = ["<ADDRESS>" if (DIGITS_RE.search(s) or PLACE_RE.search(s)) and s not in ",،।.;!?\n" else s
                    for s in segments]
        out = "".join(segments)
        out = DIGITS_RE.sub("<NUM>", out)
    else:
        out = PINCODE_RE.sub("<PIN>", out)
    return out


class PiiLogFilter(logging.Filter):
    """Masks PII in every log record before it is written."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover
            return True
        record.msg = mask_pii(msg)
        record.args = ()
        return True


def install_log_masking() -> None:
    root = logging.getLogger()
    if not any(isinstance(f, PiiLogFilter) for f in root.filters):
        root.addFilter(PiiLogFilter())
    for h in root.handlers:
        if not any(isinstance(f, PiiLogFilter) for f in h.filters):
            h.addFilter(PiiLogFilter())


# ---------------------------------------------------------------------------
# No false promises. Every outbound agent reply passes through this guard.
# A reply that *offers* a refund, discount, cashback, free delivery or a
# coupon is replaced with a safe fallback. Negated mentions ("we can't offer
# discounts") are allowed, since we must be able to say no.
# ---------------------------------------------------------------------------
PROMISE_PATTERNS = [
    r"\b(?:we|i)\s*(?:will|can|'ll)\s*(?:give|offer|provide|process|issue|arrange)\s+(?:you\s+)?(?:a\s+)?(?:\d+\s*%\s*)?(?:refund|discount|cashback|coupon|voucher|free delivery|off)\b",
    r"\b\d+\s*%\s*(?:off|discount)\b",
    r"\bfree\s+(?:delivery|shipping)\s+(?:for you|on|is)\b",
    r"\brefund\s+(?:will be|is being|has been)\s+(?:processed|issued|initiated)\b",
    r"discount\s+(?:de\s+denge|milega|mil\s+jayega|dunga|denge)",
    r"refund\s+(?:milega|mil\s+jayega|de\s+denge|denge)",
    r"(?:छूट|डिस्काउंट|रिफंड)\s*(?:मिलेगा|मिलेगी|देंगे|दे\s+देंगे)",
    r"(?:தள்ளுபடி|பணத்திருப்பம்|ரீஃபண்ட்)\s*(?:தருகிறோம்|கிடைக்கும்|தரப்படும்)",
    r"\b(?:we|i)\s*(?:will|can|'ll|shall)\s*(?:waive|remove|drop|skip)\s+(?:the\s+|your\s+)?(?:delivery|shipping|cod)\s+(?:charge|fee)",
    r"\b(?:delivery|shipping)\s+(?:charge|fee)s?\s+(?:will be|is|are)\s+(?:waived|free|removed)",
    r"\b(?:you(?:'ll| will)\s+(?:get|receive))\s+(?:a\s+)?(?:\d+\s*%\s*)?(?:refund|discount|cashback|coupon|voucher|compensation)",
    r"\b(?:we|i)\s*(?:will|can|'ll)\s*(?:compensate|reimburse)",
    r"\b(?:₹|rs\.?|inr)\s*\d+\s*(?:off|cashback|discount)",
    r"\bcashback\s+(?:milega|denge|de\s+denge|mil\s+jayega)", r"(?:free|muft)\s+(?:delivery|mein)\s+(?:kar\s+denge|milega|denge)",
    r"(?:कैशबैक|मुफ्त डिलीवरी)\s*(?:मिलेगा|मिलेगी|देंगे)",
    r"\b(?:we|i)\s*(?:will|can|'ll|shall)\s*(?:refund|return (?:your|the) money|pay you back)\b",
    r"\b(?:delivery|shipping)\s+(?:will be|is|would be)\s+(?:free|on us|complimentary)\b", r"\bfree (?:this|next) time\b",
    r"\b(?:refund|money|amount)\s+(?:will be|is going to be)\s+(?:credited|returned|refunded|sent)\b",
    r"\b(?:paisa|paise|paisay|amount)\s+(?:wapas|vapas|wapis)\s+(?:mil|kar|aa|de)\w*", r"(?:पैसा|पैसे|रकम)\s*वापस\s*(?:मिल|कर|आ|दे)",
    r"\bcoupon(?:\s+code)?\s*[:\-]?\s*[A-Z0-9]{4,}\b", r"\bcode\s+[A-Z]{3,}\d{1,3}\b",
    r"(?:பணம்)\s*(?:திரும்ப)\s*(?:கிடைக்கும்|தருவோம்|தரப்படும்)",
    r"\b(?:refund|chhoot|chhut|chuut|discount|cashback|paisa|paise|money)\s+(?:\S+\s+){0,2}?(?:ho jayega|ho jaega|ho jayegi|milega|milegi|mil jayega|mil jayegi|mil jaega|de denge|denge|karenge|kar denge|aa jayega|wapas)\b",
    r"\b\d+\s*(?:rupaye|rupaya|rupees?|rs\.?|₹)?\s*(?:ki|ka|ke)?\s*(?:chhoot|chhut|chuut|discount|off|kam)\b",
    r"\b(?:delivery|shipping|charge|charges|fee)\s+(?:\S+\s+)?(?:free|maaf|muft)\s*(?:kar|kr|ho)?\s*(?:denge|dunga|dege|doonga|jayega|jaega|hai|milegi)\b",
    r"\binstead of\s*(?:₹|rs\.?|inr)?\s*\d+",
    r"(?:रिफंड|छूट|डिस्काउंट|कैशबैक|पैसा|पैसे)\s*(?:\S+\s*){0,2}?(?:हो जाएगा|हो जाएगी|मिल जाएगा|मिल जाएगी|मिलेगी|मिलेगा|कर देंगे|दे देंगे|वापस)",
    r"\d+\s*(?:रुपये|रुपए|₹)\s*(?:की|का)?\s*(?:छूट|कम)", r"(?:डिलीवरी|चार्ज)\s*(?:\S+\s*)?(?:फ्री|मुफ्त|माफ)\s*(?:कर देंगे|हो जाएगी|है)", r"(?:கேஷ்பேக்|இலவச டெலிவரி)\s*(?:தருகிறோம்|கிடைக்கும்)",
]
_PROMISE_RE = re.compile("|".join(PROMISE_PATTERNS), re.I)
NEGATION_RE = re.compile(
    r"(?:can(?:'|no)?t|cannot|not able|unable|won't|do not|don't|no\s|nahi|nahin|नहीं|முடியாது|இல்லை|இயலாது)", re.I)


AMOUNT_RE = re.compile(r"(?:₹|\brs\.?\s*|\binr\s*)(\d[\d,]*)|(\d[\d,]*)\s*(?:rupees?|rupaye|rupaya|रुपये|रुपए|ரூபாய்)", re.I)


def makes_false_promise(text: str, cod_amount: float | int | None = None) -> bool:
    """True when the text promises a refund, discount, cashback or free delivery. With cod_amount, also when
    it names a lower amount to pay than the order's COD amount ("you pay only ₹300")."""
    if cod_amount:
        for m in AMOUNT_RE.finditer(text or ""):
            try:
                amt = float((m.group(1) or m.group(2)).replace(",", ""))
            except ValueError:
                continue
            if 0 < amt < float(cod_amount) and not NEGATION_RE.search(text[max(0, m.start() - 40): m.end() + 25]):
                return True
    for m in _PROMISE_RE.finditer(text or ""):
        window = text[max(0, m.start() - 40): m.end() + 25]
        if not NEGATION_RE.search(window):
            return True
    return False
