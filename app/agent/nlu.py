"""Rule-based understanding of customer messages in English, Hinglish, Hindi and Tamil.

This is the primary brain of the agent: it runs with zero cost and no third-party calls, so
customer PII never leaves our servers. An optional LLM (see llm.py) is only consulted when
these rules cannot classify a message.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------
TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

HINGLISH_WORDS = {
    "hai", "hain", "nahi", "nahin", "nhi", "haan", "han", "haa", "ha", "kal", "parso", "parson", "parsoo",
    "subah", "subha", "shaam", "sham", "dopahar", "dopehar", "karo", "kar", "kardo", "dena", "bhej",
    "bhejo", "bhejna", "theek", "thik", "sahi", "galat", "mera", "meri", "mujhe", "mai", "hoon",
    "hu", "tha", "thi", "ghar", "pe", "par", "aaj", "abhi", "chahiye", "chaiye", "jao", "jaao", "aa",
    "aana", "aaiye", "bhaiya", "bhai", "kya", "kyun", "kyu", "kaun", "kab", "ke", "ki", "ka", "paas",
    "wapas", "lunga", "lungi", "lena", "toh", "phir", "pehle", "kaha", "kahan", "batao", "accha",
    "acha", "bilkul", "ji", "yaar", "paisa", "paise", "nakad", "sakta", "sakti", "hoga", "wala",
    "waala", "kiya", "kiye", "baar", "bekaar", "pagal", "dimaag", "khao", "ab", "le", "jaiye",
}
EN_WORDS = {"the", "is", "it", "i", "please", "deliver", "tomorrow", "yes", "no", "want", "my", "address",
            "come", "can", "you", "will", "pay", "online", "correct", "wrong", "and", "not", "this", "of",
            "am", "was", "in", "at", "me", "send", "what", "today", "morning", "evening", "afternoon"}


def detect_language(text: str, fallback: str = "en") -> str:
    """Returns en, hinglish, hi or ta. Short neutral texts (STOP, ok, 1) keep the fallback."""
    if not text:
        return fallback
    if TAMIL_RE.search(text):
        return "ta"
    if DEVANAGARI_RE.search(text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return fallback
    hing = sum(1 for w in words if w in HINGLISH_WORDS)
    eng = sum(1 for w in words if w in EN_WORDS)
    if hing == 0 and eng == 0:
        return fallback
    if hing > eng or (hing >= 1 and hing >= eng and len(words) <= 4):
        return "hinglish"
    if eng >= hing:
        return "en"
    return fallback


def roman_language_switch(text: str, current: str) -> str | None:
    """Switch between English and Hinglish only on clear evidence, never on one ambiguous word.

    Returns the new language, or None to stay. Script changes (Devanagari, Tamil) are handled by
    detect_language and always win."""
    words = re.findall(r"[a-z]+", text.lower())
    hing = sum(1 for w in words if w in HINGLISH_WORDS)
    eng = sum(1 for w in words if w in EN_WORDS)
    if current == "en" and hing >= 2 and hing > eng:
        return "hinglish"
    if current == "hinglish" and eng >= 2 and eng > hing and hing == 0:
        return "en"
    if current in ("hi", "ta") and (hing or eng):
        return "hinglish" if hing > eng else ("en" if eng > hing else None)
    return None


def norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").strip()
    return re.sub(r"\s+", " ", t)


def _has(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


# ---------------------------------------------------------------------------
# Lexicons
# ---------------------------------------------------------------------------
STOP_EXACT = {"stop", "stop.", "stop!", "unsubscribe", "opt out", "optout", "opt-out", "band karo", "बंद करो",
              "रुको", "stop all", "end", "cancel messages", "நிறுத்து", "நிறுத்துங்கள்", "ஸ்டாப்", "स्टॉप"}
STOP_PATTERNS = [
    r"\bstop\s+(?:messag|texting|sending|send|bhejna|bhejo|msg|contact|calling|whatsapp|spamming)",
    r"\b(?:don'?t|do not|never)\s+(?:message|text|contact|whatsapp|msg)\s+me",
    r"\bunsubscribe\b", r"\bopt[\s-]?out\b",
    r"(?:message|msg|messages|sms)\s+(?:bhejna\s+)?band\s+karo", r"band\s+karo\s+(?:ye\s+|yeh\s+)?(?:message|msg|sms)",
    r"(?:message|msg|messages|sms)\s+(?:mat|na)\s+(?:bhejo|karo)", r"bhejna\s+band", r"message\s+mat\s+(?:bhejo|karo)",
    r"मैसेज\s*(?:भेजना\s*)?बंद", r"संदेश\s*(?:भेजना\s*)?बंद", r"मैसेज\s*मत", r"संदेश\s*मत\s*भेज",
    r"செய்தி\s*அனுப்ப\s*வேண்டாம்", r"மெசேஜ்\s*அனுப்ப\s*வேண்டாம்", r"நிறுத்து",
]

ABUSE_PATTERNS = [
    r"\bidiot", r"\bstupid", r"\buseless", r"\bgo to hell", r"\bworst\b", r"\bnonsense", r"\bbloody",
    r"\bf+u+c+k", r"\bshit", r"\bbastard", r"\bdamn\b", r"\bscam", r"\bfraud", r"\bcheat", r"\bdumb",
    r"\bshut up", r"\brubbish", r"\bpathetic", r"\bmoron", r"\bjerk", r"\bbullshit", r"\bharass",
    r"\bpagal", r"\bbekaar\b", r"\bbekar\b", r"\bdimaag mat", r"\bdimag mat", r"\bbakwas", r"\bchup\b",
    r"\bkamine", r"\bkamina", r"\bsaala", r"\bsala\b", r"\bharami", r"\bgadha", r"\bullu\b", r"\bnalayak",
    r"\bbewakoof\s+(?:ho|hai|log)", r"\bchutiy", r"\bbhosd", r"\bmadarch", r"\bbehench", r"\bbc\b", r"\bmc\b",
    r"\bparesh?aan mat", r"\btang mat", r"baar baar message",
    r"बेकार", r"पागल", r"परेशान मत", r"बकवास", r"चुप", r"कमीने", r"बेवकूफ", r"दिमाग मत", r"नालायक", r"गधे",
    r"பயனற்ற", r"தொல்லை", r"முட்டாள்", r"மோசம்", r"போடா", r"போடி", r"லூசு", r"கேவலம்",
]

DISCOUNT_PATTERNS = [
    r"\bdiscount", r"\brefund", r"\bcashback", r"\bcoupon", r"\bvoucher", r"\bfree delivery", r"\bfree shipping",
    r"\bfree\b.*\b(?:gift|item)", r"\d+\s*%\s*(?:off)?", r"\bcheaper\b", r"\bkam\s+(?:karo|kar do|daam|price|paise)",
    r"\bpaise\s+wapas", r"\bpaisa\s+wapas", r"\bless price", r"\breduce (?:the )?price", r"\bprice kam",
    r"कम कर", r"कम करो", r"\bkuch kam\b", r"छूट", r"डिस्काउंट", r"रिफंड", r"पैसे वापस", r"कैशबैक", r"सस्ता",
    r"தள்ளுபடி", r"ரீஃபண்ட்", r"பணம் திருப்ப", r"கேஷ்பேக்", r"விலை குறை",
]

PREPAID_PATTERNS = [
    r"\bupi\b", r"\bpay online", r"\bonline pay", r"\bonline payment", r"\bpayment link", r"\bpay link",
    r"\bpay (?:now|via|by|through|with)", r"\bprepaid", r"\bgpay", r"\bphonepe", r"\bpaytm", r"\bcard se",
    r"\bnet ?banking", r"\bpay kar(?:ta|ti|unga|ungi|dunga|dungi| sakta| sakti| doon| du)",
    r"\bonline\b", r"\blink bhej", r"\blink send", r"\bsend (?:me )?(?:a |the )?link",
    r"ऑनलाइन", r"यूपीआई", r"भुगतान", r"पेमेंट", r"लिंक",
    r"ஆன்லைன", r"யுபிஐ", r"செலுத்த", r"லிங்க்", r"இணைப்பு",
]
NO_CASH_PATTERNS = [
    r"\bno cash", r"\bdidn'?t have (?:the )?(?:cash|money)", r"\bdid not have (?:the )?(?:cash|money)",
    r"\bcash nahi", r"\bpaise nahi", r"\bpaisa nahi", r"\bnakad nahi", r"\bchange nahi",
    r"नकद नहीं", r"पैसे नहीं", r"कैश नहीं", r"பணம் இல்லை", r"காசு இல்லை", r"கையில் பணம்",
]

NOT_ORDERED_PATTERNS = [
    r"\bnever ordered", r"\bdid ?n[o']?t order", r"\bdid not order", r"\bnot ordered", r"\bdidnt order",
    r"\bnot my order", r"\bnever placed", r"\bdidn'?t place", r"\bisn'?t mine\b", r"\bnot mine\b", r"\bmera nahi\b",
    r"\bmera order nahi", r"\bnot for me\b", r"\bwrong person\b", r"\bwrong (?:order|parcel|package)", r"\border (?:hi )?nahi kiya", r"\border nhi kiya",
    r"\bmaine (?:koi )?order nahi", r"\bmera order nahi",
    r"ऑर्डर नहीं किया", r"आर्डर नहीं किया", r"मंगवाया नहीं", r"मैंने .*नहीं मंगाया",
    r"ஆர்டர் செய்யவில்லை", r"ஆர்டர் பண்ணல", r"நான் ஆர்டர் செய்ய",
]
DONT_WANT_PATTERNS = [
    r"\bdon'?t want", r"\bdo not want", r"\bno longer (?:want|need)", r"\bdon'?t need", r"\bnot interested",
    r"\breturn it", r"\bsend it back", r"\btake it back", r"\bcancel(?: it| the order| order|$|\.|\s)",
    r"\brefuse", r"\bnahi chahiye", r"\bnhi chahiye", r"\bnahin chahiye", r"\bnahi chaiye", r"\bwapas le ja",
    r"\bwapas bhej", r"\bcancel kar", r"\breturn kar", r"\breturn bhej", r"\bmangta nahi", r"\bnahi lena", r"\brakh lo\b", r"\bmat bhejo",
    r"नहीं चाहिए", r"वापस ले", r"वापस भेज", r"रद्द", r"कैंसिल",
    r"வேண்டாம்", r"திருப்பி அனுப்", r"ரத்து", r"கேன்சல்",
]

YES_PATTERNS = [
    r"^(?:yes+|yeah|yea|yep|yup|ya+|yah|ok+|okay|okey|k|sure|hn|hnji|han ji|hanji|correct|right|confirm|confirmed|done|fine|perfect|haan|han|haa|ha|ji|ji haan|haanji|theek|thik|sahi|bilkul|chalega|ho gaya)\b",
    r"\b(?:yes|correct|confirmed?|that'?s right|sounds good|go ahead|absolutely)\b",
    r"\b(?:haan|haa|han)\b.*\b(?:sahi|theek|thik|correct|ok)\b", r"\bsahi hai\b", r"\bsahi h\b", r"\bthik h\b", r"\btheek h\b", r"\btheek hai\b", r"\bthik hai\b",
    r"^हाँ", r"^हां", r"^जी", r"सही है", r"ठीक है", r"बिल्कुल", r"^ओके",
    r"^ஆம்", r"^ஆமா", r"சரி", r"ஓகே", r"உறுதி",
]
NO_PATTERNS = [
    r"^(?:no|nope|nah|nahi|nahin|nhi|na|galat|wrong|incorrect)\b", r"\bnot correct\b", r"\bthat'?s wrong\b",
    r"\bgalat hai\b", r"\bsahi nahi\b", r"^नहीं", r"गलत", r"सही नहीं", r"^இல்லை", r"தவறு", r"சரி இல்லை", r"வேண்டாம்",
]
HUMAN_PATTERNS = [
    r"\b(?:talk|speak|connect)\s+(?:to|with)\s+(?:a |an )?(?:human|person|agent|executive|someone|manager|customer care)",
    r"\bcall me\b", r"\bcustomer care\b", r"\bhuman\b", r"\breal person\b",
    r"\b(?:get|give|need|want|send|connect|transfer)\s+(?:me\s+)?(?:to\s+)?(?:a|an|some|any|your)?\s*(?:person|agent|executive|representative|rep|manager|someone|somebody|supervisor|support team)\b",
    r"\b(?:live|real|actual|human)\s+(?:agent|person|support)\b", r"\b(?:agent|executive|representative|supervisor)\s*(?:please|pls|plz)?\s*$",
    r"\bwhere is the (?:person|agent|human|executive)\b", r"\b(?:need|want)\s+to\s+talk\b", r"\b(?:some|customer|human)\s+support\b", r"\binsaan\b", r"\binsan\b", r"\bkisi se baat\b",
    r"\bkoi (?:banda|aadmi|insaan)\b", r"इंसान", r"किसी से बात", r"एजेंट", r"மனிதர்", r"ஆளிடம்", r"ஏஜென்ட்",
    r"\bbaat karni\b", r"\bbaat karao\b", r"\bcall karo\b", r"\bphone karo\b",
    r"बात करा", r"कॉल करो", r"फोन करो", r"அழையுங்கள்", r"பேச வேண்டும்", r"கால் பண்ணு",
]
ADDRESS_HINT_PATTERNS = [
    r"\baddress\b", r"\bpin ?code\b", r"\bpin\b", r"\blandmark\b", r"\bflat\b", r"\bhouse\b", r"\bplot\b",
    r"\bsector\b", r"\bnear\b", r"\bopposite\b", r"\bke paas\b", r"\bke pass\b", r"\bke saamne\b", r"\bgali\b",
    r"\bfloor\b", r"\bblock\b", r"\bapartment", r"\bnagar\b", r"\bcolony\b", r"\bstreet\b", r"\broad\b",
    r"\blane\b", r"\bcross\b", r"\bmain\b\s*road", r"पता", r"पिन", r"के पास", r"मकान", r"முகவரி", r"பின்கோடு",
    r"அருகில்", r"வீட்டு", r"தெரு",
]
WANT_IT_PATTERNS = [
    r"\bi want it\b", r"\bi need it\b", r"\bstill want\b", r"\bdeliver\b", r"\bre-?attempt\b", r"\bresend\b",
    r"\bcome (?:again|back|tomorrow|today)", r"\bchahiye\b", r"\bchaiye\b", r"\bbhej do\b", r"\baa jao\b",
    r"\bdubara\b", r"\bfir se\b", r"चाहिए", r"भेज दीजिए", r"आ जाइए", r"दोबारा", r"வேண்டும்", r"அனுப்புங்கள்",
    r"வாருங்கள்", r"மீண்டும்",
]
OFFTOPIC_PATTERNS = [
    r"\bcricket\b", r"\bmatch\b", r"\bscore\b", r"\bipl\b", r"\bweather\b", r"\bmovie", r"\bfilm\b", r"\bnews\b",
    r"\bjoke", r"\brecommend", r"\bsuggest (?:a|me|some)", r"\bwhich phone", r"\bgood phone", r"\baccha phone",
    r"\bphone batao", r"\bbest (?:phone|laptop|mobile)", r"\bwho won", r"\bkaun jeet", r"\bpolitic", r"\belection",
    r"\bstock", r"\bshare price", r"\bgold rate", r"\brecipe", r"\bsong", r"\bgame\b", r"\bwho are you\b",
    r"\bare you (?:a )?(?:bot|robot|ai|human)", r"\bchatgpt", r"\bpoem", r"\bhomework",
    r"मैच", r"क्रिकेट", r"स्कोर", r"मौसम", r"फिल्म", r"कौन जीता", r"फोन बताओ", r"अच्छा फोन", r"गाना", r"खबर",
    r"மேட்ச்", r"கிரிக்கெட்", r"ஸ்கோர்", r"வானிலை", r"படம்", r"ஜெயித்தார்", r"வென்றது", r"நல்ல போன்", r"பாடல்", r"செய்தி என்ன",
]
GREETING_PATTERNS = [r"^(?:hi|hello|hey|hii+|namaste|namaskar|vanakkam|good (?:morning|evening|afternoon))\b[!. ]*$",
                     r"^नमस्ते", r"^வணக்கம்"]
QUESTION_STATUS_PATTERNS = [r"\bwhere is my (?:order|parcel)", r"\bwhen will (?:it|my order) (?:come|arrive)",
                            r"\bkab aayega", r"\bkab aaega", r"कब आएगा", r"எப்போது வரும்"]


# ---------------------------------------------------------------------------
# Slots: day and time slot
# ---------------------------------------------------------------------------
WEEKDAYS = {
    0: [r"\bmon(?:day)?\b", r"\bsomvar\b", r"सोमवार", r"திங்கள்"],
    1: [r"\btue(?:s|sday)?\b", r"\bmangalvar\b", r"\bmangal\b", r"मंगलवार", r"செவ்வாய்"],
    2: [r"\bwed(?:nesday)?\b", r"\bbudhvar\b", r"\bbudh\b", r"बुधवार", r"புதன்"],
    3: [r"\bthu(?:rs|rsday)?\b", r"\bguruvar\b", r"\bveervar\b", r"गुरुवार", r"वीरवार", r"வியாழன்"],
    4: [r"\bfri(?:day)?\b", r"\bshukravar\b", r"शुक्रवार", r"வெள்ளி"],
    5: [r"\bsat(?:urday)?\b", r"\bshanivar\b", r"शनिवार", r"சனி"],
    6: [r"\bsun(?:day)?\b", r"\bravivar\b", r"\bitwar\b", r"रविवार", r"इतवार", r"ஞாயிறு"],
}
DAY_OFFSET_PATTERNS: list[tuple[int, list[str]]] = [
    (-2, [r"\bday before yesterday\b"]),
    (-1, [r"\byesterday\b", r"\byday\b", r"\bysterday\b", r"\byesterdy\b", r"நேற்று", r"நேத்து"]),
    (2, [r"\bday after tomorrow\b", r"\bday after tmrw\b", r"\bovermorrow\b", r"\bparso\b", r"\bparson\b",
         r"\bparsoo\b", r"\bparsun\b", r"परसों", r"परसो", r"நாளை\s*மறுநாள்", r"நாளைமறுநாள்", r"மறுநாள்"]),
    (3, [r"\bin (?:3|three) days\b", r"\b(?:3|three) days? later\b", r"\bafter (?:3|three) days\b",
         r"\bteen din\b", r"\b3 din\b", r"तीन दिन", r"3 दिन", r"மூன்று நாள்", r"3 நாள்"]),
    (1, [r"\btomorrow\b", r"\btmrw\b", r"\btmr\b", r"\btommorow\b", r"\btomorow\b", r"\bnext day\b",
         r"\bkal\b", r"\bkl\b", r"कल", r"நாளை"]),
    (0, [r"\btoday\b", r"\btonight\b", r"\bthis (?:evening|afternoon|morning)\b", r"\baaj\b",
         r"आज", r"இன்று", r"இன்னைக்கு"]),
]
SLOT_PATTERNS: dict[str, list[str]] = {
    "morning": [r"\bmorning\b", r"\bmorn\b", r"\bmrng\b", r"\bmorng\b", r"\bmng\b", r"\bmornin\b", r"\bsubah\b", r"\bsubha\b", r"\bsuba\b", r"सुबह", r"காலை",
                r"\b(?:9|10|11)\s*(?:am|a\.m\.)", r"\bbefore (?:noon|12)", r"\bearly\b"],
    "afternoon": [r"\bafternoon\b", r"\bnoon\b", r"\baftn\b", r"\baftrnoon\b", r"\bafter noon\b", r"\blunch\b", r"\bdopahar\b", r"\bdopehar\b", r"\bdophar\b",
                  r"दोपहर", r"மதியம்", r"\b(?:12|1|2|3|4)\s*(?:pm|p\.m\.)", r"\bafter lunch\b"],
    "evening": [r"\bevening\b", r"\beve\b", r"\bevng\b", r"\beveng\b", r"\bevnin?g?\b", r"\beveninng\b", r"\bnight\b", r"\btonight\b", r"\bshaam\b", r"\bsham\b", r"\bshyam\b",
                r"शाम", r"रात", r"மாலை", r"இரவு", r"\b(?:5|6|7|8)\s*(?:pm|p\.m\.)", r"\bafter (?:office|work)\b"],
}
MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
          "nov": 11, "dec": 12}


@dataclass
class DayRef:
    offset: int | None = None       # days from today
    weekday: int | None = None      # 0 = Monday
    day_of_month: int | None = None
    month: int | None = None


def extract_day(text: str) -> DayRef | None:
    t = text.lower()
    # explicit dates: 24 Dec, Dec 24, 24/12, 24th
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*", t)
    if m:
        return DayRef(day_of_month=int(m.group(1)), month=MONTHS[m.group(2)])
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m:
        return DayRef(day_of_month=int(m.group(2)), month=MONTHS[m.group(1)])
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-]\d{2,4})?\b", t)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
        return DayRef(day_of_month=int(m.group(1)), month=int(m.group(2)))
    for offset, pats in DAY_OFFSET_PATTERNS:
        if _has(text, pats):
            return DayRef(offset=offset)
    for wd, pats in WEEKDAYS.items():
        if _has(text, pats):
            return DayRef(weekday=wd)
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b(?!\s*(?:cross|floor|main|street|lane|block|stage|phase|road|sector|avenue|gali|tower|wing))", t)
    if m and not re.search(r"\b(?:flat|house|plot|sector|floor|cross|apartment|lane|block)\b", t):
        return DayRef(day_of_month=int(m.group(1)))
    return None


HOUR_RE = re.compile(r"(?<![\d:/-])(\d{1,2})(?::\d{2})?\s*(am|a\.m\.|pm|p\.m\.|baje|बजे|மணி|o'?clock|hrs?)", re.I)


def _slot_from_hour(text: str) -> str | None:
    m = HOUR_RE.search(text)
    if not m:
        return None
    h, unit = int(m.group(1)), m.group(2).lower()
    if unit.startswith("p") and h < 12:
        h += 12
    elif unit.startswith("a") and h == 12:
        h = 0
    elif not unit.startswith(("a", "p")) and 1 <= h <= 6:
        h += 12  # "3 baje" / "6 மணி" means afternoon/evening in delivery talk
    if 6 <= h < 12:
        return "morning"
    if 12 <= h < 16:
        return "afternoon"
    if 16 <= h <= 21:
        return "evening"
    return None


def extract_slot(text: str) -> str | None:
    found = [slot for slot, pats in SLOT_PATTERNS.items() if _has(text, pats)]
    if not found:
        return _slot_from_hour(text)
    if len(found) == 1:
        return found[0]
    if "tonight" in text.lower():
        return "evening"
    if found:
        # e.g. "this evening" vs "morning" both present: take the last mentioned
        positions = []
        for slot in found:
            for p in SLOT_PATTERNS[slot]:
                for mm in re.finditer(p, text, re.I):
                    positions.append((mm.start(), slot))
        positions.sort()
        return positions[-1][1] if positions else found[0]
    return None


# ---------------------------------------------------------------------------
# Address parsing (deterministic: addresses never go to an LLM)
# ---------------------------------------------------------------------------
PIN_LABEL = r"(?:pin\s*code|pincode|pin|zip|पिनकोड|पिन\s*कोड|पिन|பின்கோடு|பின்\s*கோடு|அஞ்சல்\s*குறியீடு)"
LANDMARK_PREFIX = re.compile(
    r"^(?:landmark\s*(?:is|:|-)?\s*|near(?:by)?\s+|opposite(?:\s+to)?\s+|opp\.?\s+|behind\s+|next to\s+|beside\s+|in front of\s+)(.+)$",
    re.I)
LANDMARK_SUFFIX = re.compile(
    r"^(.+?)\s+(?:ke\s+paas|ke\s+pass|ke\s+saamne|ke\s+samne|ke\s+peeche|ke\s+piche|ke\s+bagal\s+mein|के\s+पास|के\s+सामने|के\s+पीछे|அருகில்|அருகே|பக்கத்தில்|எதிரில்|எதிரே|பின்புறம்)\s*$",
    re.I)
PREAMBLE_HINTS = re.compile(
    r"(address|wrong|galat|missing|incomplete|full|correct|sahi|new|naya|mera|my|it is|is|पता|गलत|सही|नया|முகவரி|தவறு|சரியான|புதிய)",
    re.I)


FILLER_RE = re.compile(
    r"(?:sorry|ok|okay|yes|no|haan|ji|it is|it's|its|hai|है|the pincode is|pincode is|maaf\s*(?:kijiye|karo|karna)?|"
    r"माफ़ कीजिए|माफ कीजिए|क्षमा करें|மன்னிக்கவும்|சரி|ஆம்|correct|wrong|typo|galti se|galti ho gayi)[\s.!]*", re.I)
ADDRESS_WORD_RE = re.compile(
    r"\b(?:flat|house|h\.?no|plot|sector|road|rd|street|st|nagar|colony|lane|cross|block|floor|apartment|apartments|"
    r"society|tower|wing|gali|mohalla|village|vill|post|extension|enclave|layout|phase|stage|main)\b|मकान|गली|नगर|"
    r"தெரு|நகர்|வீடு", re.I)


@dataclass
class AddressParse:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None          # 6-digit candidate
    bad_pincode: str | None = None      # a number that looked like a pincode but was not 6 digits
    city: str | None = None


def extract_pincode(text: str) -> tuple[str | None, str | None]:
    """Returns (six_digit_pincode, malformed_candidate)."""
    labelled = re.search(PIN_LABEL + r"\s*(?:is|:|-|hai|है)?\s*(\d[\d\s]{2,8}\d)", text, re.I)
    if labelled:
        digits = re.sub(r"\s", "", labelled.group(1))
        return (digits, None) if len(digits) == 6 else (None, digits)
    six = re.findall(r"(?<![\d-])(\d{6})(?!\d)", text)
    if six:
        return six[-1], None
    spaced = re.search(r"(?<!\d)(\d{3})\s(\d{3})(?!\d)", text)
    if spaced:
        return spaced.group(1) + spaced.group(2), None
    # a trailing 4-5 or 7 digit number at the end of an address-like segment
    near_end = re.search(r"(?:^|[,\s])(\d{4,5}|\d{7})\s*(?:hai|है|ஆகும்)?\s*[.!।]?\s*$", text)
    if near_end:
        return None, near_end.group(1)
    return None, None


def _strip_preamble(text: str) -> str:
    t = text.strip()
    for _ in range(3):
        m = re.match(r"^(.{0,60}?)(?:[.।:!]\s+|:\s*)", t)
        if not m:
            break
        head = m.group(1)
        if re.search(r"\d", head) or not PREAMBLE_HINTS.search(head):
            break
        t = t[m.end():].strip()
    t = re.sub(r"^(?:it is|it's|its|the address is|address is|new address is|correct address is|address:|"
               r"my address is|mera address(?: hai)?|mera pata(?: hai)?|address hai|naya address(?: hai)?|"
               r"मेरा पता(?: है)?|पता है|என் முகவரி)\s*:?\s*", "", t,
               flags=re.I)
    return t


def parse_address(text: str) -> AddressParse:
    res = AddressParse()
    res.pincode, res.bad_pincode = extract_pincode(text)
    body = _strip_preamble(norm(text))
    parts = [p.strip(" .।") for p in re.split(r"[,\n;]", body) if p.strip(" .।")]
    line_parts: list[str] = []
    for p in parts:
        # pincode segment
        if re.fullmatch(PIN_LABEL + r"?\s*(?:is|:|-)?\s*\d[\d\s]{2,8}\d\s*(?:hai|है)?", p, re.I):
            continue
        p_clean = re.sub(PIN_LABEL + r"\s*(?:is|:|-)?\s*\d[\d\s]{2,8}\d", "", p, flags=re.I).strip(" .")
        for num in (res.pincode, res.bad_pincode):
            if num and re.search(rf"(?<!\d){num}(?!\d)", p_clean):
                p_clean = re.sub(rf"(?<!\d){num}(?!\d)", "", p_clean).strip(" .")
        if not p_clean:
            continue
        m = LANDMARK_PREFIX.match(p_clean)
        if m and not res.landmark:
            res.landmark = m.group(1).strip(" .")
            continue
        m = LANDMARK_SUFFIX.match(p_clean)
        if m and not res.landmark:
            res.landmark = m.group(1).strip(" .")
            continue
        if FILLER_RE.fullmatch(p_clean):
            continue
        if not re.search(r"\d", p_clean) and (extract_day(p_clean) or extract_slot(p_clean)):
            # "... pincode 400050. Come tomorrow evening": keep scheduling words out of the address
            p_clean = re.split(r"[.!?।]\s*", p_clean)[0].strip()
            if not p_clean or extract_day(p_clean) or extract_slot(p_clean):
                continue
        line_parts.append(p_clean)
    if line_parts and not any(re.search(r"\d", x) or ADDRESS_WORD_RE.search(x) for x in line_parts):
        line_parts = []
    if line_parts:
        res.line1 = ", ".join(line_parts)
    return res


def looks_like_address(text: str) -> bool:
    has_num = bool(re.search(r"\d", text))
    return (_has(text, ADDRESS_HINT_PATTERNS) and has_num) or bool(re.search(r"(?<!\d)\d{6}(?!\d)", text))


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------
NEGATION_RE = re.compile(
    r"\b(?:not|no|never|can'?t|cannot|won'?t|isn'?t|doesn'?t|don'?t|busy|unavailable|nahi|nahin|nhi|na|mat|"
    r"mushkil|nai)\b|not possible|won't be|नहीं|नही|मत|मुश्किल|இல்லை|வேண்டாம்|முடியாது|இயலாது|வர வேண்டாம்",
    re.I)
CLAUSE_SPLIT_RE = re.compile(r"[,.;!?।\n]+|\s(?:but|lekin|par|magar|instead|rather|ஆனால்|लेकिन|पर|बल्कि)\s", re.I)


def split_clauses(text: str) -> list[str]:
    return [c.strip() for c in CLAUSE_SPLIT_RE.split(text) if c and c.strip()]


@dataclass
class Understanding:
    intents: list[str] = field(default_factory=list)
    day: DayRef | None = None
    slot: str | None = None
    address: AddressParse | None = None
    language: str = "en"
    not_day: DayRef | None = None      # a day the customer ruled out ("not tomorrow", "kal nahi")
    not_slot: str | None = None        # a time the customer ruled out ("not morning")
    uncertain: bool = False            # rules are unsure; worth asking the LLM if one is configured

    def has(self, intent: str) -> bool:
        return intent in self.intents


def understand(text: str, fallback_lang: str = "en") -> Understanding:
    t = norm(text)
    low = t.lower()
    u = Understanding(language=detect_language(t, fallback_lang))
    stripped = low.strip(" .!?")
    if stripped in STOP_EXACT or t.strip() in STOP_EXACT or re.fullmatch(r"\s*stop\s*[.!]*\s*", low):
        u.intents.append("stop")
        return u
    if _has(t, ABUSE_PATTERNS):
        u.intents.append("abuse")
    if _has(t, STOP_PATTERNS) and not re.search(r"stop wasting", low):
        u.intents.append("stop")
    if _has(t, HUMAN_PATTERNS):
        u.intents.append("human")
    if _has(t, DISCOUNT_PATTERNS):
        u.intents.append("discount")
    time_neg_clauses = [c for c in split_clauses(t) if NEGATION_RE.search(c) and (extract_day(c) or extract_slot(c))]
    t_wo_time_neg = t
    for c in time_neg_clauses:
        t_wo_time_neg = t_wo_time_neg.replace(c, " ")
    if _has(t, NOT_ORDERED_PATTERNS):
        u.intents.append("not_ordered")
    elif _has(t_wo_time_neg, DONT_WANT_PATTERNS) and not _has(t, [r"\bdon'?t want (?:to )?(?:pay )?cash", r"cash nahi"]):
        u.intents.append("dont_want")
    if _has(t, PREPAID_PATTERNS) or (_has(t, NO_CASH_PATTERNS) and _has(t, [r"online", r"upi", r"link", r"pay"])):
        u.intents.append("prepaid")
    elif _has(t, NO_CASH_PATTERNS):
        u.intents.append("no_cash")
    for clause in split_clauses(t):
        d, sl = extract_day(clause), extract_slot(clause)
        if NEGATION_RE.search(clause):
            u.not_day = u.not_day or d
            u.not_slot = u.not_slot or sl
        else:
            u.day = u.day or d
            u.slot = u.slot or sl
    if u.day or u.slot:
        u.intents.append("schedule")
    if u.not_day or u.not_slot:
        u.intents.append("reject_time")
    if looks_like_address(t) or re.search(PIN_LABEL, t, re.I):
        u.address = parse_address(t)
        u.intents.append("address")
    elif re.search(r"(?<![\d/:-])\d{4,7}(?![\d/:-])", t) and len(t) < 60:
        pin, bad = extract_pincode(t)
        if not pin and not bad:
            m = re.search(r"(?<![\d/:-])(\d{4,7})(?![\d/:-])", t)
            bad = m.group(1) if m else None
        u.address = AddressParse(pincode=pin, bad_pincode=bad)
        u.intents.append("pincode_only")
    if _has(t, YES_PATTERNS) and not _has(t, [r"\bnot correct\b", r"सही नहीं", r"சரி இல்லை", r"\bsahi nahi\b"]):
        u.intents.append("yes")
    if _has(t, NO_PATTERNS) and "yes" not in u.intents:
        u.intents.append("no")
    if _has(t, WANT_IT_PATTERNS) and not any(i in u.intents for i in ("dont_want", "not_ordered")):
        u.intents.append("want_it")
    if _has(t, OFFTOPIC_PATTERNS) and not u.has("want_it") and not u.slot and not u.has("address"):
        u.intents = [i for i in u.intents if i != "schedule"]
        u.day = None
        u.intents.append("offtopic")
    if _has(t, GREETING_PATTERNS):
        u.intents.append("greeting")
    if _has(t, QUESTION_STATUS_PATTERNS):
        u.intents.append("status_question")
    if not u.intents:
        u.intents.append("unknown")
    return u
