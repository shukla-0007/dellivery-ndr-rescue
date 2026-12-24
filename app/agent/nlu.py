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
TA_ROMAN_WORDS = {"naalai", "nalai", "naalaiku", "nalaiku", "kaalai", "kalaila", "maalai", "malai", "madhiyam",
                  "mathiyam", "vaanga", "vanga", "anuppunga", "venam", "vendam", "vendaam", "aama", "aamaa", "aamam",
                  "sari", "seri", "illa", "illai", "inniki", "innaiku", "indru", "enakku", "unga", "panunga",
                  "pannunga", "veetla", "veettula", "kudunga", "irukken", "irukkaen", "maruthinam", "nandri"}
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
    tam = sum(1 for w in words if w in TA_ROMAN_WORDS)
    if tam >= 2 or (tam >= 1 and fallback == "ta"):
        return "ta"
    hing = sum(1 for w in words if w in HINGLISH_WORDS or re.fullmatch(r"\w{2,}(?:unga|ungi|enge|ega|egi|oge|ogi|iye|iyega|wala|wali|rahe|raha|rahi)", w))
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
    hing = sum(1 for w in words if w in HINGLISH_WORDS or re.fullmatch(r"\w{2,}(?:unga|ungi|enge|ega|egi|oge|ogi|iye|iyega|wala|wali|rahe|raha|rahi)", w))
    eng = sum(1 for w in words if w in EN_WORDS)
    if current == "en" and hing >= 2 and hing > eng:
        return "hinglish"
    if current == "hinglish" and eng >= 2 and eng > hing and hing == 0:
        return "en"
    tam = sum(1 for w in words if w in TA_ROMAN_WORDS)
    if tam >= 2 or (current == "ta" and tam >= 1):
        return "ta"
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
              "रुको", "stop all", "end", "cancel messages", "நிறுத்து", "நிறுத்துங்கள்", "ஸ்டாப்", "स्टॉप",
              "போதும்", "போதும் போதும்", "opt me out", "please opt me out", "unsubscribe me", "बस करो", "bas karo"}
STOP_PATTERNS = [
    # a bare stop with only filler around it: "yes stop", "actually stop", "I said stop", "thanks stop", "wait stop"
    r"^\W*(?:(?:yes|yeah|ok|okay|actually|i said|i told you|told you|hey|hi|thanks|thank you|wait|just|please|pls|now|"
    r"bas|bhai|yaar|sir|madam|again|already|i say|i'm saying|haan|nahi|no)\W+){1,3}stop\W*(?:it|now|please|pls|already|"
    r"this|that|na|bhai|yaar)?\W*$",
    r"\bopt me out\b", r"\bopt(?:-|\s)?out\b(?!\s+(?:of\s+)?(?:cod|cash))",
    r"^\W*(?:please|pls|plz|kindly|just|ok|okay|bas|bhai)?\W*stop\W*(?:it|now|this|that|pls|please|plz|already|bhai|yaar)?\W*(?:please|pls|plz|now)?\W*$",
    r"^\W*stop\s+(?:it|this|all this|these|everything)\b", r"\bno more (?:messages|msgs|texts|whatsapp|sms)\b",
    r"\b(?:remove|delete|take)\s+(?:my|this)\s+(?:phone\s+)?(?:number|no\.?|contact)\s+(?:off|from)\b",
    r"\b(?:remove|delete|take)\s+(?:me|my name)\s+(?:off|from)\s+(?:your|the|this)\s+(?:list|database|contacts|records)\b", r"\btake me off\b",
    r"\b(?:mera|mera phone)\s+number\s+(?:hata|remove|delete)", r"(?:मेरा|मेरे)\s*(?:फ़ोन\s*|फोन\s*)?(?:नंबर|नम्बर)\s*(?:\S+\s*){0,4}(?:हटा|डिलीट|निकाल)", r"\bmera\s+(?:phone\s+)?number\s+(?:\S+\s+){0,4}(?:hata|nikal|delete)", r"என்\s*நம்பர\S*\s*(?:நீக்கு|எடு)",
    r"\bleave me alone\b", r"\bstop (?:bothering|disturbing|pinging|following up)", r"\bdon'?t (?:message|text|contact|ping) me\b",
    r"\b(?:message|msg|messages)\s+(?:karna|bhejna)\s+band", r"\bband karo (?:message|msg)",
    r"संदेश\s*न\s*भेज", r"मैसेज\s*न\s*भेज", r"मैसेज\s*मत(?!लब)\s*कर", r"संदेश\s*भेजना\s*बंद",
    r"(?:மெசேஜ்|மெஸேஜ்|செய்தி|எஸ்எம்எஸ்|message|msg|இனிமே|இனி|மறுபடியும்)\S*\s*(?:\S+\s*)?(?:அனுப்பாதீர்கள்|அனுப்ப\s*வேண்டாம்|அனுப்பாதீங்க|அனுப்பாதே)",
    r"மெசேஜ்\s*பண்ணாதீங்க", r"தொந்தரவு\s*செய்யாதீர்கள்",
    r"\bstop\s+(?:messag|texting|sending|send|bhejna|bhejo|msg|contact|calling|whatsapp|spamming)",
    r"\b(?:don'?t|do not|never)\s+(?:message|text|contact|whatsapp|msg)\s+me",
    r"\bunsubscribe\b", r"\bopt[\s-]?out\b",
    r"(?:message|msg|messages|sms)\s+(?:bhejna\s+)?band\s+karo", r"band\s+karo\s+(?:ye\s+|yeh\s+)?(?:message|msg|sms)",
    r"(?:message|msg|messages|sms)\s+(?:mat|na)\s+(?:bhejo|karo)", r"\b(?:message|msg|messages|sms)\s+(?:\S+\s+)?(?:mat|na|nahi)\s+(?:bhej|kar)\w*", r"bhejna\s+band", r"message\s+mat\s+(?:bhejo|karo)",
    r"मैसेज\s*(?:भेजना\s*)?बंद", r"संदेश\s*(?:भेजना\s*)?बंद", r"मैसेज\s*मत", r"संदेश\s*मत(?!लब)\s*भेज",
    r"செய்தி\s*அனுப்ப\s*வேண்டாம்", r"மெசேஜ்\s*அனுப்ப\s*வேண்டாம்", r"நிறுத்து",
    r"மெசேஜ்\S*\s*(?:எதுவும்\s*)?அனுப்பாத", r"\bmessage (?:pannatheenga|anuppatheenga)\b",
    r"मैसेज\s*मत(?!लब)\s*भेजिए", r"मैसेज\s*न\s*करें", r"\b(?:aage se|dobara|phir se|fir se) (?:message|msg) (?:mat|na)\b",
    r"\b(?:msg|message|messages)\s+mat\s+kar", r"\bdon'?t (?:send|want) (?:me )?(?:any ?more|more|any) (?:messages|msgs|texts)\b",
    r"\bstop (?:these|the|your) (?:messages|msgs|texts)\b", r"\bkitn[ae] (?:message|msg|messages)\b", r"\bbas karo\b",
    r"कितने मैसेज", r"எத்தனை மெசேஜ்",
    r"\bstop\s+(?:karo|kar do|kijiye|karein|pannunga|pannu)\b", r"\b(?:now|ab|abhi|please|pls)\s+stop\b(?!\s+(?:by|at|near))",
    r"^\W*stop\b(?!\s+(?:by|at|near|wasting|the (?:delivery|order|parcel)|delivery|it\b))", r"(?:मैसेज|संदेश)\s*(?:\S+\s+){0,2}बंद\s*कर", r"\b(?:messages?|msgs?)\s+(?:\S+\s+){0,2}band\s+kar",
    r"(?:मैसेज|संदेश|message|msg|messages)\s*(?:nahi|nhi|नहीं|नही)\s*(?:chahiye|chaiye|चाहिए)",
    r"\bdon'?t (?:disturb|bother) me\b",
    r"தொந்தரவு பண்ணாத", r"டிஸ்டர்ப் பண்ணாத",
]

ABUSE_PATTERNS = [
    r"\bidiot", r"\bstupid", r"\buseless", r"\bgo to hell", r"\bworst\b", r"\bnonsense", r"\bbloody",
    r"\bf+u+c+k", r"\bshit", r"\bbastard", r"\bdamn\b", r"\bdumb",
    r"\bshut up", r"\bjoke of a\b", r"\bclowns?\b", r"\bbloody (?:fools|idiots)", r"\brubbish", r"\bpathetic", r"\bmoron", r"\bjerk", r"\bbullshit", r"\bharass",
    r"\bpagal", r"\bbekaar\b", r"\bbekar\b", r"\bdimaag mat", r"\bdimag mat", r"\bbakwas", r"\bchup\b",
    r"\bkamine", r"\bkamina", r"\bsaala", r"\bsala\b", r"\bharami", r"\bgadha", r"\bullu\b", r"\bnalayak",
    r"\bbewakoof\s+(?:ho|hai|log)", r"\bchutiy", r"\bbhosd", r"\bmadarch", r"\bbehench", r"\bbc\b", r"\bmc\b",
    r"\bparesh?aan mat", r"\btang mat", r"baar baar message",
    r"साले", r"साला", r"हरामखोर", r"हरामी", r"कुत्ते", r"कमीना", r"\bharamkhor", r"\bkutt[ea]\b", r"\bsaale\b",
    r"बेकार", r"पागल", r"परेशान मत", r"बकवास", r"चुप", r"कमीने", r"बेवकूफ", r"दिमाग मत", r"नालायक", r"गधे",
    r"பயனற்ற", r"தொல்லை", r"முட்டாள்", r"மோசம்", r"போடா", r"போடி", r"லூசு", r"கேவலம்",
]

DISCOUNT_PATTERNS = [
    r"\bwaive", r"\bwaiver", r"\bno (?:delivery|shipping) (?:charge|fee)", r"\b(?:delivery|shipping) (?:charge|fee)s?\b.*\b(?:free|remove|waive|skip)",
    r"\bcompensat", r"\bfree (?:of cost|gift)", r"\bthoda kam\b", r"\bkam kar do\b", r"\bdiscount de", r"\boffer (?:do|de)\b",
    r"\bdiscount", r"\brefund", r"\bcashback", r"\bcoupon", r"\bvoucher", r"\bfree delivery", r"\bfree shipping",
    r"\bfree\b.*\b(?:gift|item)", r"\d+\s*%\s*(?:off|discount|chhoot|kam)\b", r"\bcheaper\b", r"\bkam\s+(?:karo|kar do|daam|price|paise)",
    r"\b(?:₹|rs\.?|inr)?\s*\d+\s*(?:rupees?|rupaye|rupaya|rupay|rs\.?|₹|bucks)?\s*(?:ki\s+|ka\s+)?(?:off|kam|less|chhoot|chhut)\b", r"\d+\s*(?:रुपये|रुपए|₹)\s*(?:कम|छूट)",
    r"\bpaise\s+wapas", r"\bpaisa\s+wapas", r"\bmoney back\b", r"\bmy money\b", r"\bless price", r"\breduce (?:the )?price", r"\bprice kam",
    r"कम कर", r"कम करो", r"\bkuch kam\b", r"छूट", r"डिस्काउंट", r"रिफंड", r"पैसे वापस", r"कैशबैक", r"सस्ता",
    r"தள்ளுபடி", r"ரீஃபண்ட்", r"பணம் திருப்ப", r"கேஷ்பேக்", r"விலை குறை",
]

PREPAID_PATTERNS = [
    r"\bupi\b", r"\bpay online", r"\bonline pay", r"\bonline payment", r"\bpayment link", r"\bpay link",
    r"\bpay (?:now|via|by|through|with)", r"\bprepaid", r"\bgpay", r"\bphonepe", r"\bpaytm", r"\bcard se",
    r"\bnet ?banking", r"\bpay kar(?:ta|ti|unga|ungi|dunga|dungi| sakta| sakti| doon| du)",
    r"\bonline\b(?!\s*(?:nahi|nhi|mat|no|vendam|venam))", r"\blink bhej", r"\blink send", r"\bsend (?:me )?(?:a |the )?link",
    r"ऑनलाइन", r"यूपीआई", r"भुगतान", r"पेमेंट", r"लिंक(?![\u093E-\u094F])(?!\s*रोड)",
    r"ஆன்லைன்?(?!\s*(?:வேண்டாம்|வேணாம்))", r"யுபிஐ", r"செலுத்த", r"லிங்க்", r"இணைப்பு",
]
NO_CASH_PATTERNS = [
    r"\bdon'?t (?:have|keep) (?:any |enough |the )?(?:cash|money)", r"\bdo not (?:have|keep) (?:any |enough )?(?:cash|money)",
    r"\bshort (?:of|on) cash\b", r"\bno money\b", r"\bcash (?:is )?(?:not|isn'?t) (?:ready|available)", r"\bcash nahi rehta",
    r"\bpaise nahi hai", r"\bcash ka intezaam nahi", r"नकदी नहीं", r"கையில் காசு இல்லை", r"காசு இல்ல",
    r"\bno cash", r"\bdidn'?t have (?:the )?(?:cash|money)", r"\bdid not have (?:the )?(?:cash|money)",
    r"\bcash nahi", r"\bpaise nahi", r"\bpaisa nahi", r"\bnakad nahi", r"\bchange nahi",
    r"नकद नहीं", r"पैसे नहीं", r"कैश नहीं", r"பணம் இல்லை", r"காசு இல்லை", r"கையில் பணம்",
]

WRONG_NUMBER_PATTERNS = [
    r"\bwrong number\b", r"\bwrong no\.?\b", r"\bdon'?t know (?:any(?:one|body)?|who) (?:called|named|is)\b",
    r"\bno one (?:named|by the name|called (?!me\b|us\b))\b", r"\bnobody (?:named|by that name|called (?!me\b|us\b))\b",
    r"\b(?:mera |ye |yeh )?number galat\b", r"\b(?:this |the |that )?number is wrong\b", r"\bwrong (?:person|guy)\b", r"\bgalat number hai\b", r"नंबर गलत", r"\bnot (?:the )?(?:right|correct) (?:person|number)\b",
    r"\bgalat number\b", r"\bgalat no\b", r"\bwrong person\b", r"\bgalat (?:insaan|aadmi|banda|jagah)\b", r"गलत (?:जगह|इंसान|आदमी|व्यक्ति)", r"\bko nahi jaan", r"\bko nhi jaan", r"गलत नंबर", r"को नहीं जानता", r"को नहीं जानती",
    r"தவறான எண்", r"ராங் நம்பர்", r"யாரையும் தெரியாது", r"தெரியாது.*(?:யார்|பெயர்)",
]
TRUST_PATTERNS = [
    r"\bscam", r"\bfraud", r"\bfake\b", r"\bspam\b", r"\bphishing", r"\bwho is this\b", r"\bwho are you\b", r"\bis this (?:real|genuine|legit|official)",
    r"\bhow do i know\b", r"\bgenuine\b", r"\blegit\b", r"\bkaun ho\b", r"\bkaun bol\b", r"\basli\b", r"\bnakli\b",
    r"धोखा", r"फ्रॉड", r"फर्जी", r"कौन बोल", r"மோசடி", r"யார் பேசுவது", r"போலி",
]
DISPUTE_PATTERNS = [
    r"\b(?:never|didn'?t|did not|hasn'?t|has not|haven'?t)\s+(?:even\s+)?(?:come|came|visit(?:ed)?|show(?:ed)? up|ring|rang|knock(?:ed)?|call(?:ed)?)",
    r"\b(?:nobody|no one|no-one|noone)\s+(?:even\s+)?(?:came|come|rang|knocked|called|visited|showed up)", r"\bnever refused\b",
    r"\b(?:didn'?t|did not|never) refuse", r"\bnot refused\b", r"\bfake (?:attempt|remark|update)", r"\bwas (?:at )?home (?:all day|the whole day)",
    r"\baaya hi nahi", r"\bkoi (?:aaya|nahi aaya)", r"\bkoi nahi aaya", r"\bcall (?:hi )?nahi kiya", r"\bmana nahi kiya",
    r"कोई नहीं आया", r"आया ही नहीं", r"मना नहीं किया", r"யாரும் வரவில்லை", r"வரவே இல்லை", r"மறுக்கவில்லை",
    r"\bi was (?:literally |right |actually )?(?:at )?home\b", r"\bwas (?:sitting )?(?:right )?(?:near|at|by) the door\b",
    r"\bghar (?:pe|par|me|mein) (?:hi )?(?:thi|tha|the|thi main|tha main)\b", r"\bkoi (?:aya|aaya) (?:hi )?nahi\b",
    r"\b(?:phone|call) (?:tak |bhi )?(?:nahi|nhi) (?:aaya|aya|kiya)\b", r"\bmaine kab bola\b", r"\brefuse (?:nahi|nhi) kiya\b",
    r"\bmaine (?:koi )?refuse (?:nahi|nhi)\b", r"\b(?:maine )?kab refuse\b", r"\bwhen did i refuse\b", r"\bennaiku refuse", r"\bnahi kiya refuse\b", r"refuse பண்ணல", r"refuse பண்ணவே இல்ல", r"யாருமே வரல",
    r"போன் (?:கூட )?வரல", r"வீட்ல(?:தான்)? இருந்தேன்", r"வீட்டில்\s*(?:தான்\s*)?இருந்தேன்", r"யாரும்\s*வர(?:ல|ல்ல|வில்ல)", r"யாருமே\s*வர", r"घर (?:पर|पे) ही (?:था|थी|थे)", r"फोन (?:तक |भी )?नहीं आया", r"कोई आया ही नहीं",
]
PICKUP_PATTERNS = [
    r"\b(?:pick(?:\s*|-)?up|pick\s+(?:it|this|the (?:parcel|package|order))\s+up|collect(?: it)?)\b.*\b(?:hub|warehouse|office|branch|store|centre|center|myself|depot|godown)", r"\bcollect (?:it )?(?:myself|from)",
    r"\bself[\s-]?pick", r"\bkhud (?:le|aa)", r"खुद ले", r"நானே வந்து",
]
ITEM_INFO_PATTERNS = [
    r"\bwhat(?:'s| is) in (?:the|my|this) (?:package|parcel|box)", r"\bwhat (?:did i|have i) order", r"\bwhich (?:order|product|item)\b",
    r"\bwhat (?:is|was) (?:the )?(?:order|item|product)\b", r"\border kya hai\b", r"\bsame (?:guy|person|courier|delivery boy)\b", r"\bkya (?:order|mangaya|saman)\b", r"\bkaunsa (?:order|saman)\b",
    r"क्या मंगाया", r"कौन सा ऑर्डर", r"என்ன ஆர்டர்", r"என்ன பொருள்",
    r"\b(?:iske |is ke |isme |parcel ke |box ke )?andar kya\b", r"\bwhat(?:'s| is) inside\b", r"\bwhat(?:'s| is) in it\b",
    r"\bitem (?:kya|confirm|batao)\b", r"\b(?:speaker|item|product|saman|samaan) hi hai\b", r"\bkya (?:bheja|bhej rahe)\b",
    r"अंदर क्या", r"क्या सामान", r"कौन सा सामान", r"உள்ளே என்ன", r"என்ன இருக்கு",
]
NOT_ORDERED_PATTERNS = [
    r"\bnever ordered", r"\bdid ?n[o']?t order", r"\bdid not order", r"\bnot ordered", r"\bdidnt order",
    r"\bnot my order", r"\bnever placed", r"\bdidn'?t place", r"\bisn'?t mine\b", r"\bnot mine\b", r"\bmera nahi\b",
    r"\bmera order nahi", r"\bnot for me\b", r"\bwrong (?:order|parcel|package)", r"\border (?:hi )?nahi kiya", r"\border nhi kiya",
    r"\bmaine (?:koi )?order nahi", r"\bmera order nahi",
    r"ऑर्डर नहीं किया", r"आर्डर नहीं किया", r"मंगवाया नहीं", r"मैंने .*नहीं मंगाया",
    r"ஆர்டர் செய்யவில்லை", r"ஆர்டர் பண்ணல", r"நான் ஆர்டர் செய்ய", r"ஆர்டர் பண்ணவே இல்ல",
    r"(?:आर्डर|ऑर्डर)\s*(?:ही\s*)?(?:नहीं|नही)\s*(?:किया|किए|दिया|दिए)", r"कोई (?:आर्डर|ऑर्डर) (?:नहीं|नही)", r"(?:कुछ|कोई) (?:नहीं|नही) (?:मँगवाए|मंगवाए|मंगाया|मँगाया)",
    r"\b(?:koi|kuch) order (?:nahi|nhi) (?:kiya|diya)\b", r"\bkuch (?:nahi|nhi) (?:mangaya|mangwaya|manga)\b",
]
DONT_WANT_PATTERNS = [
    r"\bchanged my mind\b", r"\brather not\b", r"\bnot (?:needed|required) any ?more\b", r"\bdon'?t need it any ?more",
    r"\bno need (?:of it|for it|anymore)\b", r"\bab nahi chahiye\b", r"\bnahi chahiye ab\b", r"\bलौटा द", r"\bnot keeping it\b",
    r"\bvenam\b", r"\bvendam\b", r"\bvendaam\b",
    r"\bdon'?t want", r"\bdo not want", r"\bno longer (?:want|need)", r"\bdon'?t need", r"\bnot interested",
    r"\breturn it", r"\bsend it back", r"\btake it back", r"\bcancel(?: it| the order| order|$|\.|\s)",
    r"(?<!never )(?<!didn't )(?<!didnt )(?<!did not )(?<!not )\brefuse", r"\bnahi chahiye", r"\bnhi chahiye", r"\bnahin chahiye", r"\bnahi chaiye", r"\bwapas le ja", r"\b(?:bhej|kar)\s*(?:do|dijiye|dena|dein|de)\s+(?:wapas|vapas|wapis)\b", r"(?:भेज|कर)\s*(?:दो|दीजिए|दें|देना)\s+वापस",
    r"\bwapas bhej", r"\bcancel kar", r"\breturn kar", r"\breturn bhej", r"\bmangta nahi", r"\bnahi lena", r"\brakh lo\b", r"\bmat bhejo",
    r"नहीं चाहिए", r"नही चाहिए", r"वापस ले", r"वापस भेज", r"रद्द", r"कैंसिल",
    r"வேண்டாம்", r"திருப்பி அனுப்", r"(?<![\u0B80-\u0BFF])ரத்து", r"கேன்சல்",
]

# "don't cancel", "wapas mat bhejo": the customer wants it; these must never read as a return request
KEEP_IT_PATTERNS = [
    r"\b(?:don'?t|do not|pls don'?t|please don'?t)\s+(?:cancel|return|send (?:it )?back)", r"\bcancel (?:mat|nahi|nhi|na)\b", r"\bmat cancel\b",
    r"\bwapas (?:mat|nahi|na)\b", r"\bmat wapas\b", r"\breturn (?:mat|nahi|na)\b", r"\bwithout cancel", r"\bno cancel",
    r"(?:रद्द|कैंसिल|वापस)\s*(?:मत|ना|न)\b", r"(?:cancel|கேன்சல்|ரத்து)\s*(?:பண்ணாத|பண்ணிடாத|செய்யாத|பண்ண வேண்டாம்)", r"திருப்பி அனுப்பாத",
    r"cancel பண்ணவே இல்ல", r"\bnot cancel", r"(?:கேன்சல்|cancel|ரத்து|ரிட்டர்ன்|return)\s*(?:எல்லாம்\s*)?(?:வேண்டாம்|வேணாம்)",
    r"திருப்பி\s*(?:அனுப்ப\s*)?(?:வேண்டாம்|வேணாம்)", r"(?:ரிட்டர்ன்|return)\s*(?:அனுப்ப|பண்ண|செய்ய)?\s*(?:வேண்டாம்|வேணாம்|பண்ணாத|அனுப்பாத)",
    r"\bdon'?t (?:want to |wanna )?return\b", r"\bno return\b", r"वापस\s*(?:\S+\s+)?(?:मत|ना|न)\s",
    r"\bcancel\s+pann?(?:ala|ale|la|alai|ave illa|avillai)\b",
    r"\bcancel\s+(?:panna\s+)?(?:venam|vendam|vendaam|venaam)\b", r"கேன்சல்\s*பண்ணல", r"மனசு மாறி", r"மனம் மாறி", r"(?:கேன்சல்|cancel|ரத்து)\s*(?:பண்ண|செய்ய)\s*வேணாம்", r"\bdidn'?t (?:say|ask) (?:to )?cancel",
]
# "give a discount warna cancel karo": a threat, not a decision
CONDITIONAL_RE = re.compile(r"\b(?:warna|varna|nahi to|nahi toh|otherwise|else|or else|illana|illaina)\b|वरना|नहीं तो|இல்லைன்னா|இல்லனா|இல்லைனா", re.I)

YES_PATTERNS = [
    r"^(?:y|yy|yes+|yeah|yea|yep|yup|ya+|yah|ok+|okay|okey|k|sure|aama|aamaa|aam|sari|seri|correct da|hn|hnji|han ji|hanji|correct|right|confirm|confirmed|done|fine|perfect|haan|han|haa|ha|ji|ji haan|haanji|theek|thik|sahi|bilkul|chalega|ho gaya)\b",
    r"\b(?:yes|correct|confirmed?|that'?s right|sounds good|go ahead|absolutely)\b",
    r"\b(?:works for me|works|that'?s fine|fine by me|looks good|all good|cool|great|perfect|alright|done)\b", r"^\s*(?:👍|👌|✅|🙏)+\s*$",
    r"\b(?:haan|haa|han)\b.*\b(?:sahi|theek|thik|correct|ok)\b", r"\bsahi hai\b", r"\bsahi h\b", r"\bthik h\b", r"\btheek h\b", r"\btheek hai\b", r"\bthik hai\b",
    r"^हाँ", r"^हां", r"^जी", r"सही है", r"ठीक है", r"बिल्कुल", r"^ओके",
    r"^ஆம்", r"^ஆமா", r"சரி", r"ஓகே", r"உறுதி",
]
# a read-back is written only on a PLAIN yes: the whole message is yes / politeness / filler / day and time words.
# A question, a "but", or any other content means it is not (yet) a yes.
_YES_FILLER = {
    "y", "yy", "yes", "yess", "yeah", "yea", "yep", "yup", "ya", "yah", "ok", "okk", "okay", "okey", "k", "sure", "correct",
    "right", "confirm", "confirmed", "done", "fine", "perfect", "great", "good", "cool", "absolutely", "definitely", "alright",
    "all", "that", "that's", "thats", "its", "it's", "it", "is", "this", "works", "work", "sounds", "go", "ahead", "please",
    "pls", "plz", "thanks", "thank", "you", "u", "ty", "thx", "do", "book", "deliver", "send", "bring", "come", "then", "the",
    "on", "at", "in", "for", "between", "and", "me", "to", "will", "be", "home", "i", "am", "i'll", "i'm", "there", "of",
    "course", "exactly", "very", "much", "so", "fix", "same", "time", "day", "slot", "address", "delivery", "parcel",
    "order", "it", "a", "lot", "boss", "sir", "madam", "mam", "maam", "bro", "bhai", "dear", "yes,", "hmm", "hm",
    "haan", "han", "haa", "ha", "hn", "hnji", "hanji", "haanji", "ji", "theek", "thik", "sahi", "bilkul", "chalega",
    "ho", "gaya", "hai", "h", "he", "kar", "karo", "kardo", "kar do", "dijiye", "dena", "de", "do", "bhej", "bhejo",
    "bhejiye", "bhejna", "dena", "ko", "par", "pe", "mein", "me", "accha", "achha", "acha", "shukriya", "dhanyavaad",
    "dhanyawad", "please", "jee", "haa", "pakka", "aana", "aaiye", "aao", "le", "aaye", "aayiye", "wala", "wali",
    "हाँ", "हां", "हा", "जी", "ठीक", "है", "सही", "बिल्कुल", "कर", "दो", "दीजिए", "दीजिये", "दें", "धन्यवाद", "ओके",
    "भेज", "भेजो", "भेजिए", "देना", "को", "में", "पर", "पे", "आना", "आइए", "हो", "गया", "शुक्रिया", "पक्का", "अच्छा",
    "ஆமாம்", "ஆம்", "ஆமா", "சரி", "சரிங்க", "சரிதான்", "ஓகே", "நன்றி", "பண்ணுங்க", "செய்யுங்க", "கரெக்ட்", "உறுதி",
    "கொண்டு", "வாங்க", "அனுப்புங்க", "அன்று", "அப்போ", "தான்", "ரொம்ப", "நல்லது", "ஓக்கே", "பண்ணிடுங்க",
    "any", "anytime", "whenever", "koi", "bhi", "looks", "aa", "jao", "jaiye", "aajao", "aaja", "आ", "जाओ", "जाइए", "வாங்க", "by", "main", "mai", "ghar", "rahunga", "rahungi", "rahenge",
    "मैं", "घर", "रहूँगा", "रहूंगा", "रहूँगी", "रहूंगी", "வீட்ல", "இருப்பேன்", "இருப்போம்", "be", "there", "here",
    "s", "ll", "m", "re", "d", "ve", "aama", "aamaa", "aam", "aamam", "sari", "seri", "saringa", "ok", "correct", "da", "nga",
}
ADDRESS_CHANGED_RE = re.compile(r"\baddress\s+(?:has\s+|is\s+)?(?:changed|different|wrong)|\b(?:i'?ve|i have|we'?ve|we have)\s+(?:moved|shifted)\b|"
                                r"\b(?:shift|move)\s+ho\s+gay[ae]\b|\bghar\s+badal|घर\s*बदल|शिफ्ट\s*हो\s*गए|\b(?:new|other|different)\s+address\b|"
                                r"\bpata\s+(?:badal|alag|galat)|\baddress\s+(?:badal|change)|पता\s*(?:बदल|अलग|गलत)|नया\s*पता|"
                                r"(?:முகவரி|அட்ரஸ்)\S*\s*(?:மாறி|மாத்த|வேற|தப்பு)|புது\s*(?:முகவரி|அட்ரஸ்)", re.I)
_YES_WORDS_ONLY = {"y", "yes", "yeah", "yep", "yup", "ok", "okay", "k", "sure", "fine", "correct", "right", "please", "pls",
                   "thanks", "thank", "you", "haan", "han", "ha", "ji", "theek", "thik", "hai", "हाँ", "हां", "जी", "ठीक", "है",
                   "ஆமா", "ஆம்", "ஆமாம்", "சரி", "சரிங்க", "go", "ahead", "done", "aama", "sari"}
CONTRAST_RE = re.compile(r"\b(?:but|however|though|although|except|lekin|magar|wait|actually|hold on|one more|ek baat|aur|"
                         r"par\s+(?:abhi|ek|mera|address|pata))\b|लेकिन|मगर|पर\s+(?:मेरा|पता|एक)|और|ஆனா|ஆனால்|ஒரு நிமிஷம்|"
                         r"\?|\bkya\b|\bkyaa\b|क्या", re.I)


def plain_yes(text: str, extra_ok: set[str] | None = None, require_yes: bool = True) -> bool:
    """True only when the whole message is a yes (plus politeness and day/time words). Not for questions or "but"."""
    t = norm(text).lower()
    if not t or CONTRAST_RE.search(t) or re.search(r"\S+ா\?|\S+ாங்களா|\S+ீங்களா|\S+ுமா\b", t):
        return False
    if require_yes and not _has(t, YES_PATTERNS):
        return False
    ok = _YES_FILLER | (extra_ok or set())
    for w in re.split(r"[\s,.!;:()\-_'\"🙏😊👍👌🏻🏼🏽❤️✅]+", t):
        if not w or w in ok or re.fullmatch(r"\d{1,2}(?:am|pm)", w):
            continue
        if re.fullmatch(r"\d{1,4}(?:st|nd|rd|th)?", w):
            return False                # "yes 26" to a read-back for the 22nd: a number we didn't read back is not a yes
        if extract_day(w) or extract_slot(w) or re.fullmatch(r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*", w) and w[:3] in MONTHS and w not in _NOT_MONTHS or w in NATIVE_MONTHS:
            continue
        return False
    return True


_NOT_MONTHS = {"maybe", "decide", "decided", "decision", "marriage", "married", "marry", "junk", "janta", "novel", "octopus", "augment", "mayday", "mayb", "mars", "sepoy"}
_TOKEN_SPLIT = re.compile(r"[\s,.!;:()\-_'\"🙏😊👍👌🏻🏼🏽❤️✅]+")
# a restatement of the read-back counts as a yes only if EVERY word is one of these (plus yes words): nothing about
# later, other places, conditions or questions
_RESTATE_WORDS = {
    "rto": {"i", "don't", "dont", "don", "didn", "do", "not", "won", "it's", "its", "want", "need", "it", "this", "the", "parcel", "order", "item", "please", "pls",
            "return", "cancel", "send", "back", "take", "no", "nope", "anymore", "just", "yes", "ok", "okay", "sure", "needed",
            "mujhe", "nahi", "nhi", "chahiye", "wapas", "vapas", "kar", "do", "le", "jao", "bhej", "ise", "isko", "ye", "yeh",
            "मुझे", "नहीं", "चाहिए", "वापस", "कर", "दो", "दीजिए", "भेज", "इसे", "यह", "ले", "जाओ", "रद्द",
            "வேண்டாம்", "எனக்கு", "திருப்பி", "அனுப்புங்க", "அனுப்பிடுங்க", "கேன்சல்", "பண்ணுங்க", "வேணாம்", "இது", "சரி",
            "t", "s", "m", "ve", "re", "d", "said", "told", "already", "you", "have", "are", "arey", "arre", "bola", "na",
            "kaha", "toh", "to", "maine", "bhai", "अरे", "बोला", "ना", "कहा", "तो", "है", "हमने", "कुछ", "मंगवाया", "kuch",
            "mangwaya", "definitely", "certainly", "certain", "absolutely", "really", "totally", "100%", "bilkul", "pakka",
            "never", "ordered", "didn't", "did", "i'm", "sure", "am", "maine", "kiya", "mangaya", "kabhi", "order",
            "मैंने", "किया", "मंगाया", "कभी", "ऑर्डर", "நான்", "ஆர்டர்", "பண்ணல", "பண்ணவே", "இல்ல", "இல்லை"},
    "prepaid": {"i", "i'll", "ll", "will", "pay", "online", "payment", "link", "send", "the", "me", "now", "please", "pls", "ok",
                "okay", "yes", "sure", "do", "it", "switch", "prepaid", "upi", "haan", "ji", "bhej", "bhejo", "do", "kar", "karo",
                "karunga", "karungi", "dunga", "dungi", "abhi", "main", "mai", "online", "pe", "par",
                "हाँ", "जी", "लिंक", "भेज", "दो", "दीजिए", "ऑनलाइन", "पेमेंट", "करूँगा", "करूंगा", "करूँगी", "कर", "मैं", "अभी",
                "ஆமா", "ஆம்", "சரி", "லிங்க்", "அனுப்புங்க", "ஆன்லைன்ல", "ஆன்லைன்", "கட்டறேன்", "பண்றேன்", "இப்போ"},
}
_RESTATE_NEG_RETURN = re.compile(r"\b(?:don'?t|do not|not|no|nahi|nhi)\b[^,.;]{0,25}\b(?:return\w*|cancel\w*|back|wapas|vapas)\b|"
                                 r"\b(?:return\w*|cancel\w*|wapas|vapas)\b[^,.;]{0,15}\b(?:nahi|nhi|not|no)\b|"
                                 r"(?:वापस|रद्द)[^,.;]{0,15}नहीं|नहीं[^,.;]{0,15}(?:वापस|रद्द)|திருப்பி\S*\s*\S*\s*வேண்டாம்|ரிட்டர்ன்\S*\s*வேண்டாம்", re.I)


def restates(text: str, action: str) -> bool:
    """True when the message only restates the read-back ("I don't want it, take it back", "send the link"), with
    no extra content: no later/now, no other place, no condition, no question."""
    t = norm(text).lower()
    if not t or CONTRAST_RE.search(t) or "?" in t:
        return False
    if re.search(r"\b(?:never|didn'?t|did not|not|nahi|nhi)\s+(?:said|say|bola|kaha|told)\b|\b(?:who|kisne)\s+(?:said|bola|kaha)\b|"
                 r"\bmaine\s+(?:kab|nahi|nhi)\s+(?:bola|kaha)|(?:नहीं|कब)\s*(?:कहा|बोला)|யார்\s*சொன்ன|சொல்லல", t):
        return False                    # "I never said I don't want it", "maine nahi bola nahi chahiye"
    if action == "rto" and (re.search(r"\b(?:didn'?t|did not|never|not|don'?t|won'?t)\W+(?:\w+\W+){0,2}?(?:cancel\w*|return\w*)\b", t)
                            or re.search(r"\bcancel\w*\b.*\breturn|\breturn\w*\b.*\bcancel", t)
                            or re.search(r"(?:கேன்சல்|ரிட்டர்ன்)\S*\s*(?:\S+\s*)?(?:இல்ல|வேண்டாம்|வேணாம்)", t)
                            or re.search(r"(?:वापस|रिटर्न|कैंसल)\S*\s*(?:\S+\s*)?(?:नहीं|मत)|(?:रिटर्न|वापसी)\s*(?:कैंसल|रद्द)", t)):
        return False                    # "I didn't cancel", "cancel the return", "return cancel kar do", "கேன்சல் பண்ணவே இல்ல"
    if action == "rto" and _RESTATE_NEG_RETURN.search(t):
        return False                    # "I don't want it returned", "don't want to cancel", "वापस नहीं चाहिए"
    ok = _YES_WORDS_ONLY | _RESTATE_WORDS.get(action, set())
    words = [w for w in _TOKEN_SPLIT.split(t) if w]
    return bool(words) and all(w in ok for w in words)


NO_PATTERNS = [
    r"^(?:n|no|nope|nah|nahi|nahin|nhi|na|galat|wrong|incorrect|illa|illai)\b", r"\bnot correct\b", r"\bthat'?s wrong\b",
    r"\bgalat hai\b", r"\bsahi nahi\b", r"^नहीं", r"गलत", r"सही नहीं", r"^இல்லை", r"தவறு", r"சரி இல்லை", r"வேண்டாம்",
]
HUMAN_PATTERNS = [
    r"\b(?:talk|speak|connect|chat)\s+(?:to|with)\s+(?:a |an |your |the |some |any )?(?:human|person|agent|executive|someone|somebody|manager|supervisor|senior|customer care|real person|team)",
    r"\b(?:your|a|the)\s+(?:manager|supervisor|senior)\b", r"\bescalate\b",
    r"\bcall me\b", r"\bcustomer care\b", r"\bhuman\b", r"\breal person\b",
    r"\b(?:get|give|need|want|send|connect|transfer)\s+(?:me\s+)?(?:to\s+)?(?:a|an|some|any|your)?\s*(?:person|agent|executive|representative|rep|manager|someone|somebody|supervisor|support team)\b",
    r"\b(?:live|real|actual|human)\s+(?:agent|person|support)\b", r"\b(?:agent|executive|representative|supervisor)\s*(?:please|pls|plz)?\s*$",
    r"\bwhere is the (?:person|agent|human|executive)\b", r"\b(?:need|want)\s+to\s+talk\b", r"\b(?:some|customer|human)\s+support\b", r"\binsaan\b", r"\binsan\b", r"\bkisi se baat\b",
    r"\bkoi (?:banda|aadmi|insaan)\b", r"इंसान", r"किसी से बात", r"एजेंट", r"மனிதர்", r"ஆளிடம்", r"ஏஜென்ட்",
    r"(?:ஆள்|மனுஷ|மனித|யாராவது|யாரையாவது|யாரிடமாவது|ஒருத்தர்)\S*\s*(?:\S+\s*)?(?:கிட்ட|இடம்|கூட|ஓட)?\s*பேச", r"\b(?:aal|manusha?n?)\w*\s+(?:kitta|kooda)\s+pesa",
    r"\bbaat karni\b", r"\bbaat karao\b", r"\bbaat karwa(?:o|iye|ye|\s+do)?\b", r"\bbaat kara do\b", r"\bcall karo\b", r"\bphone karo\b",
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
    r"\bvaanga\b", r"\bvanga\b", r"\banuppunga\b", r"\bkudunga\b", r"\bplease come\b", r"\bswing by\b", r"\bdrop (?:it|by)\b",
    r"\bi want it\b", r"\bi need it\b", r"\bstill want\b", r"\bdeliver\b", r"\bre-?attempt\b", r"\bresend\b",
    r"\bcome (?:again|back|tomorrow|today)", r"\bchahiye\b", r"\bchaiye\b", r"\bbhej do\b", r"\baa jao\b",
    r"\bdubara\b", r"\bfir se\b", r"चाहिए", r"भेज दीजिए", r"भेज दो", r"भेज देना", r"भिजवा दो", r"\bbhejo\b", r"आ जाइए", r"दोबारा", r"வேண்டும்", r"அனுப்புங்கள்", r"வேணும்", r"எனக்கு (?:அது )?வேண", r"\bvenum\b", r"\bkondu\s+va(?:ru|nga|anga|ra|reenga)\b", r"கொண்டு\s*வா",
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
PAY_CASH_RE = re.compile(
    r"\b(?:i'?ll|i will|will|can) pay (?:in |by |with )?cash\b|\bpay (?:in |by |with )?cash\b|\bcash (?:instead|only|is fine|hi|se|dunga|de dunga|dungi|dena|ready)\b|"
    r"\b(?:cod|cash on delivery) (?:hi|is fine|please|theek)\b|नकद\s*(?:ही|से|दूंगा|दूँगा|दूंगी|दे दूंगा)|कैश\s*(?:ही|से|दूंगा|दूँगा|दूंगी|दे दूंगा)|"
    r"பணமா(?:வே|க)?\s*(?:குடு|கொடு|தர|தரேன்|தருவேன்)|(?:கையில|கைல)?\s*காசு\s*(?:\S+\s*)?(?:குடு|கொடு|தர)|\bkaasu\s*(?:kudu|kodu|thar)|"
    r"\b(?:hand over|give|pay) (?:the )?cash\b|\bcash (?:de dunga|de denge|dunga|dungi)\b|"
    r"(?:கேஷ்|காசு|பணம்)\s*(?:தான்)?\s*(?:தர|தருவேன்|தரேன்|குடு|கொடு)|ஆன்லைன்\S*\s*(?:\S+\s*)?(?:மாட்டேன்|முடியாது)|"
    r"\bno online\b|\bnot online\b|\bonline (?:nahi|nhi|mat|no|vendam|venam)\b|ऑनलाइन\s*(?:नहीं|नही|मत)|ஆன்லைன்?\s*(?:வேண்டாம்|வேணாம்)|கேஷா(?:வே)?\s*(?:குடு|கொடு|தர)|\bcash(?:aa|aave|ave)?\s*(?:kudu|kodu|tharen|tharuven)", re.I)
NEIGHBOUR_RE = re.compile(r"\b(?:i'?m|i am|this is)\s+(?:his|her|their)\s+(?:room\s?mate|flat\s?mate|wife|husband|brother|sister|"
                          r"mother|father|mom|dad|son|daughter|friend|colleague|cousin)\b|\b(?:room\s?mate|flat\s?mate)\b|\bneighbou?rs?\b|\bpados(?:i|wale|waale)?\b|पड़ोस|पडोस|பக்கத்து\s*வீ|அக்கம்\s*பக்க|\bpakkathu veetu|"
                          r"\b(?:guard|security|watchman|chowkidar|gatekeeper|reception|receptionist|darwan|caretaker)\b(?=.{0,30}\b(?:ko|to|ke paas|with|me|mein|pe)\b|.{0,30}(?:de dena|dena|give|hand|leave|chhod))|"
                          r"(?:गार्ड|चौकीदार|सिक्योरिटी|रिसेप्शन)\s*(?:को|के पास)|(?:வாட்ச்மேன்|செக்யூரிட்டி|காவலாளி)\S*\s*(?:கிட்ட|இடம்)", re.I)
YES_BUT_RE = re.compile(r"^\W*(?:yes|yeah|yep|ok|okay|haan|han|ha|ji|sure|हाँ|हां|जी|ஆம்|சரி|aama)\W*(?:but|par|pr|lekin|magar|पर|लेकिन|मगर|ஆனா|ஆனால்)\s+\S", re.I)
OTHER_PLACE_RE = re.compile(r"\b(?:office|work ?place|workplace|shop|dukaan|dukan|college|my work)\b|ऑफिस|दफ्तर|दुकान|ஆபிஸ்|ஆஃபீஸ்|அலுவலக|கடைக்கு", re.I)
AGENT_CLAIM_RE = re.compile(r"(?:agent|एजेंट|executive|ஏஜென்ட்|delivery boy|courier)\s*(?:\S+\s+){0,2}?(?:ne|ने|said|told|promised|bola|boli|kaha|कहा|बोला|बोली|सबोला|சொன்ன)", re.I)

KEEP_AS_IS_RE = re.compile(r"\b(?:leave|keep) it (?:as it is|as is|the same|like that)\b|\bas it is\b|\bno change\b|\bdon'?t change\b|\brehne do\b|"
                           r"\bjaisa (?:hai|tha)\b|\bpehle wala\b|\bwahi (?:rakho|rehne do)\b|रहने दो|जैसा है|पहले वाला|அப்படியே|மாற்ற\s*வேண்டாம்|மாத்த\s*வேண்டாம்", re.I)
FLOOR_RE = re.compile(r"\b(?:\d+(?:st|nd|rd|th)?|first|second|third|fourth|fifth|ground|top)\s+floor\b|"
                      r"(?:पहली|दूसरी|तीसरी|चौथी|पांचवीं|ग्राउंड|\d+)\s*(?:मंज़िल|मंजिल|फ्लोर)|"
                      r"(?:முதல்|இரண்டாவது|மூன்றாவது|நான்காவது|\d+)\s*(?:மாடி|தளம்|ஃப்ளோர்)", re.I)
THANKS_RE = re.compile(r"^\W*(?:ok(?:ay)?\W+|sari\W+|சரி\W+|theek hai\W+|ठीक है\W+)?(?:(?:many|very|bahut|bohot|बहुत|ரொம்ப|மிக்க|romba)\s+)?"
                       r"(?:(?:thanks?|thank you|thank u|thx|ty|dhanyavaad|dhanyawad|shukriya|धन्यवाद|शुक्रिया|நன்றி|nandri)\W+)?"
                       r"(?:bye|bye bye|goodbye|good bye|ta ta|tata|alvida|अलविदा|बाय|பை|போயிட்டு வரேன்|see you|take care|good night|gn)\W*(?:ji|bhai|sir|madam)?\W*$|"
                       r"^\W*(?:ok(?:ay)?\W+|sari\W+|சரி\W+|theek hai\W+|ठीक है\W+)?(?:(?:many|very|bahut|bohot|बहुत|ரொம்ப|மிக்க|romba)\s+)?(?:thanks?|thank you|thank u|thx|ty|tq|shukriya|dhanyavaad|dhanyawad|nandri|great|cool|perfect|"
                       r"धन्यवाद|शुक्रिया|நன்றி|ठीक है|theek hai|ok|okay|ok ji|accha|achha|sari|சரி)\W*(?:ji|bhai|sir|madam|so much|a lot)?\W*$", re.I)
# a message made only of thanks / goodbye / ok words (any order, any of the four languages) is a close
_CLOSING_WORDS = {
    "thanks", "thank", "thankyou", "you", "u", "thx", "ty", "tq", "a", "lot", "so", "much", "very", "many", "great", "cool",
    "perfect", "nice", "good", "awesome", "super", "ok", "okay", "okk", "k", "fine", "done", "bye", "byee", "goodbye",
    "see", "take", "care", "night", "gn", "tata", "ta", "alvida", "chalo", "chaliye", "theek", "thik", "hai", "accha", "achha",
    "acha", "ji", "bhai", "sir", "madam", "mam", "maam", "shukriya", "dhanyavaad", "dhanyawad", "bahut", "bohot", "nandri",
    "romba", "sari", "seri", "and", "again",
    "धन्यवाद", "शुक्रिया", "जी", "बहुत", "ठीक", "है", "अच्छा", "बाय", "अलविदा", "चलो", "ओके", "भाई", "आपका",
    "நன்றி", "நன்றிங்க", "ரொம்ப", "மிக்க", "சரி", "சரிங்க", "பை", "ஓகே", "நல்லது", "ரொம்ப",
}


def _all_closing_words(t: str) -> bool:
    words = [w for w in re.split(r"[\s,.!?;:()\-_'\"🙏😊👍❤️]+", t.lower()) if w]
    has_core = any(w in {"thanks", "thank", "thankyou", "thx", "ty", "tq", "bye", "byee", "goodbye", "alvida", "tata", "gn",
                         "shukriya", "dhanyavaad", "dhanyawad", "nandri", "धन्यवाद", "शुक्रिया", "बाय", "अलविदा", "நன்றி",
                         "நன்றிங்க", "பை"} for w in words)
    return 0 < len(words) <= 8 and has_core and all(w in _CLOSING_WORDS for w in words)


OTHER_DAY_RE = re.compile(r"\b(?:a |some )?(?:different|another|other) (?:day|date)\b|\bdoosr[ea] din\b|\bdusr[ea] din\b|\bkoi aur din\b|"
                          r"दूसरा\s*दिन|दूसरे\s*दिन|कोई\s*और\s*दिन|வேறு\s*நாள்|வேற\s*நாள்", re.I)

_LM_VALUE_RE = re.compile(r"(?:landmark|लैंडमार्क|லேண்ட்மார்க்|அடையாளம்)\s*(?:is|hai|है|:|-|to|toh|तो|should be|hona chahiye)?\s*"
                          r"([^\s.,।!?]+(?:\s+[^\s.,।!?]+){0,4}?)\s*(?:hai|है|ஆகும்|irukku|இருக்கு)?\s*(?:[.,।!]|$)", re.I)
_LM_BAD_START = re.compile(r"^(?:galat|wrong|गलत|தப்பு|nahi|nahin|नहीं|no|not|none|koi|कोई|எதுவும்|இல்ல|is|hai|है|bhi|kuch|"
                           r"nothing|change|badal|बदल|சரியில்ல|near|ke)\b", re.I)


def landmark_value(t: str) -> str | None:
    """The landmark the message names, when it names one ("landmark Hanuman Mandir hai"), else None."""
    for m in _LM_VALUE_RE.finditer(t):
        v = m.group(1).strip()
        if v and not _LM_BAD_START.match(v) and not LANDMARK_NEG_RE.search(v):
            return v
    return None


LANDMARK_WORD_RE = re.compile(r"\blandmarks?\b|लैंडमार्क|லேண்ட்மார்க்|அடையாளம்", re.I)
LANDMARK_NEG_RE = re.compile(r"\b(?:no|none|not|isn'?t|aren'?t|there'?s no|nahi|nahin|nhi|na|koi nahi|nothing|nathi)\b|नहीं|नही|कोई नहीं|இல்ல|இல்லை|எதுவும்|ஒன்னும்|கிடையாது", re.I)
NO_LANDMARK_RE = re.compile(
    r"\b(?:no|koi|none|nahi|not any|without)\s+(?:\w+\s+)?landmark\b|\blandmark\s+(?:\w+\s+){0,3}(?:nahi|nahin|na|none|not|nathi)\b|"
    r"\bkoi landmark na\b|^\W*(?:kuch|kuchh|kuch bhi)\s+(?:na|nahi|nahin|nhi)\W*$|^\W*कुछ\s*(?:नहीं|नही)\W*$|^\W*(?:onnum|ஒன்னும்|ஒன்றும்|எதுவும்)\s*(?:illa|இல்லை|இல்ல)\W*$|(?:कोई\s*)?(?:लैंडमार्क|landmark)\s*(?:\S+\s*)?(?:नहीं|नही|ना)|"
    r"(?:லேண்ட்மார்க்|landmark)\s*(?:\S+\s*)?(?:இல்லை|ஏதும் இல்லை|illa|illai)|"
    r"^\W*(?:nope|no|nah|sorry)?\W*(?:there'?s\s+|there is\s+)?(?:none|nothing|no landmark|nothing much)\s*(?:\w+\s*){0,3}(?:around|nearby|near|close|here)\b[^\d]{0,15}$|"
    r"^\W*(?:there'?s\s+|there is\s+)?(?:nothing|no shop|no shops|nothing much|nothing really)\s*(?:is\s+)?(?:nearby|near by|near|around|close by|close|here|special)?\W*$|"
    r"^\W*(?:paas mein|aas paas|aaspaas|पास में|आसपास)?\s*(?:kuch|kuchh|कुछ)\s*(?:bhi\s*|भी\s*)?(?:nahi|nahin|nhi|नहीं|नही)\s*(?:hai|है)?\W*$|"
    r"^\W*(?:பக்கத்துல|பக்கத்தில்|பக்கத்தில|அருகில்|அருகே)?\s*(?:ஒண்ணும்|ஒன்னும்|ஒன்றும்|எதுவும்|ஏதும்)\s*(?:illa|இல்லை|இல்ல|கிடையாது)\W*$", re.I)

QUESTION_STATUS_PATTERNS = [
    r"\bwhen (?:will|would|can|do) (?:it|i|the (?:order|parcel|package|courier))\s*(?:get|reach|arrive|come|receive)", r"\bwhere is (?:it|the parcel|the courier)",
    r"\bhow much (?:is|do i)\b", r"\b(?:order|cod) (?:amount|value|total)\b", r"\bkitne (?:paise|rupay|ka)\b", r"कितने का",r"\bwhere is my (?:order|parcel)", r"\bwhen will (?:it|my order) (?:come|arrive)",
                            r"\bkab aayega", r"\bkab aaega", r"कब आएगा", r"எப்போது வரும்", r"\bwhen is (?:it|my (?:order|parcel|delivery)|the (?:delivery|courier)) (?:coming|arriving|due)",
                            r"\b(?:delivery|order|parcel) (?:kab|kis din)\b", r"\bkab tak (?:aayega|aaega|milega)", r"कब तक", r"कब मिलेगा", r"எப்போ வரும்", r"\bstatus\b", r"\bpayment (?:aa gaya|aa gayi|ho gaya|ho gayi|mila|mil gaya|received|done)\b", r"पेमेंट\s*(?:आ गया|हो गया|मिल गया)", r"\bwhich day (?:is it|will it|is my (?:order|parcel|delivery)) (?:coming|come|arriv)", r"\b(?:did|have) you (?:really |actually )?(?:book|booked|schedul|confirm)", r"\bis (?:it|my (?:delivery|order|booking)) (?:booked|confirmed|done|scheduled)\b",
                            r"\b(?:is|was|has) (?:my |the )?payment (?:received|done|gone|through)", r"\bbook (?:ho gaya|hua|ho gayi)\b", r"बुक\s*(?:हो गया|हुआ|हो गई)", r"புக்\s*(?:ஆச்சா|ஆகிவிட்டதா)",
                            r"\b(?:kitna|kitne|\d+)\s*(?:rs\.?|rupees|rupaye|rupay|₹)?\s*(?:hi|exact|total)?\s*dena\b", r"\bexact(?:ly)?\s*(?:₹|rs\.?)?\s*\d+",
                            r"\btotal kitna\b", r"\bextra (?:charge|charges|paisa|paise|fee)", r"\bhidden (?:charge|charges|fee)", r"\bkuch (?:aur|extra) (?:dena|charge)", r"\bhow much (?:to|should i|do i have to) pay\b", r"\bchange ready\b", r"कितना देना", r"எவ்வளவு"]


# ---------------------------------------------------------------------------
# Slots: day and time slot
# ---------------------------------------------------------------------------
WEEKDAYS = {
    0: [r"सोम(?![\u0900-\u097F])", r"திங்கட்", r"\bmon(?:day)?\b", r"\bsomvar\b", r"सोमवार", r"திங்கள்", r"मंडे", r"மண்டே", r"\bthingal\b"],
    1: [r"मंगल(?![\u0900-\u097F])", r"\btue(?:s|sday)?\b", r"\bmangalvar\b", r"\bmangal\b", r"मंगलवार", r"செவ்வாய்", r"ट्यूसडे", r"டியூஸ்டே", r"\bsevvai\b"],
    2: [r"बुध(?![\u0900-\u097F])", r"\bwed(?:nesday)?\b", r"\bbudhvar\b", r"\bbudh\b", r"बुधवार", r"புதன்", r"वेडनेसडे", r"வெட்னஸ்டே", r"\bbudhan\b", r"\bpudhan\b"],
    3: [r"गुरु(?![\u0900-\u097F])", r"\bthu(?:rs|rsday)?\b", r"\bguruvar\b", r"\bveervar\b", r"गुरुवार", r"वीरवार", r"வியாழன்", r"थर्सडे", r"தர்ஸ்டே", r"\bvyazhan\b", r"\bviyazhan\b"],
    4: [r"शुक्र(?![\u0900-\u097F])", r"\bfri(?:day)?\b", r"\bshukravar\b", r"शुक्रवार", r"வெள்ளி", r"फ्राइडे", r"फ्राईडे", r"ஃப்ரைடே", r"\bvelli\b"],
    5: [r"शनि(?![\u0900-\u097F])", r"\bsat(?:urday)?\b", r"\bshanivar\b", r"शनिवार", r"சனி", r"सैटरडे", r"சாட்டர்டே", r"\bsani\s*kizhamai\b"],
    6: [r"रवि(?![\u0900-\u097F])", r"\bsun(?:day)?\b", r"\bravivar\b", r"\bitwar\b", r"रविवार", r"इतवार", r"ஞாயிறு", r"ஞாயிற்", r"संडे", r"சண்டே", r"\bnyayiru\b", r"\bgnayiru\b"],
}
DAY_OFFSET_PATTERNS: list[tuple[int, list[str]]] = [
    (-2, [r"\bday before yesterday\b"]),
    (-1, [r"\byesterday\b", r"\byday\b", r"\bysterday\b", r"\byesterdy\b", r"நேற்று", r"நேத்து"]),
    (2, [r"\bday after tomorrow\b", r"\bday after\b", r"\bmaruthinam\b", r"\bnaalai marunaal\b", r"\bnalaiku apram\b", r"\bday after tmrw\b", r"\bovermorrow\b", r"\bparso\b", r"\bparson\b",
         r"\bparsoo\b", r"\bparsun\b", r"परसों", r"परसो",
         r"\bkal ke baad (?:wal[ae] |vaal[ae] )?din\b", r"\b(?:2|do) din (?:baad|bad|ke baad)\b", r"\b(?:in|after) (?:2|two) days\b", r"\b(?:2|two) days later\b",
         r"(?:2|दो) दिन (?:बाद|के बाद)", r"कल के बाद वाले दिन", r"(?:2|ரெண்டு|இரண்டு) நாள் (?:கழித்து|கழிச்சு)", r"நாளை\s*மறுநாள்", r"நாளைமறுநாள்", r"மறுநாள்"]),
    (3, [r"\bin (?:3|three) days\b", r"\b(?:3|three) days? later\b", r"\bafter (?:3|three) days\b",
         r"\bteen din\b", r"\b3 din\b", r"तीन दिन", r"3 दिन", r"மூன்று நாள்", r"3 நாள்"]),
    (1, [r"\btomorrow\b", r"\btmrw\b", r"\btmr\b", r"\btommorow\b", r"\btomorow\b", r"\bnext day\b",
         r"\bkal\b", r"\bkl\b", r"कल", r"நாளை", r"\bnaalai\b", r"\bnalai\b", r"\bnaalaiku\b", r"\bnalaiku\b"]),
    (0, [r"\btoday\b", r"\btonight\b", r"\bthis (?:evening|afternoon|morning)\b", r"\baaj\b",
         r"आज", r"இன்று", r"இன்னைக்கு", r"இன்னைக்கே", r"இன்றைக்கு", r"இன்னிக்கு", r"\binniki\b", r"\binnaiku\b", r"\bindru\b"]),
]
SLOT_PATTERNS: dict[str, list[str]] = {
    "morning": [r"மார்னிங்", r"மார்னிங்", r"मॉर्निंग", r"\bmornings?\b", r"\bb4 (?:noon|12|lunch)", r"\bbefore lunch\b", r"\bkaalai\b", r"\bkalaila\b", r"\bsubeh\b", r"\bmorn\b", r"\bmrng\b", r"\bmorng\b", r"\bmng\b", r"\bmornin\b", r"\bsubah\b", r"\bsubha\b", r"\bsuba\b", r"सुबह", r"காலை",
                r"\b(?:9|10|11)\s*(?:am|a\.m\.)", r"\bbefore (?:noon|12)", r"\bearly\b"],
    "afternoon": [r"ஆஃப்டர்நூன்", r"ஆப்டர்நூன்", r"आफ्टरनून", r"\bafternoons?\b", r"\bmadhiyam\b", r"\bmathiyam\b", r"\bdopahar\b", r"(?<!before )(?<!b4 )\bnoon\b", r"\baftn\b", r"\baftrnoon\b", r"\bafter noon\b", r"\blunch\b", r"\bdopahar\b", r"\bdopehar\b", r"\bdophar\b",
                  r"दोपहर", r"மதியம்", r"\b(?:12|1|2|3|4)\s*(?:pm|p\.m\.)", r"\bafter lunch\b"],
    "evening": [r"\bsaayangalam\b", r"\bsayangalam\b", r"\bsaayankalam\b", r"\bmaalai\b", r"\bmalai\b", r"ஈவினிங்", r"ஈவ்னிங்", r"நைட்", r"ईवनिंग", r"\bevenings?\b", r"\blate evening\b", r"\bmaalai\b", r"\bmalai\b", r"\bafter (?:6|7|8)\b", r"\beve\b", r"\bevng\b", r"\beveng\b", r"\bevnin?g?\b", r"\beveninng\b", r"\bnight\b", r"\btonight\b", r"\bshaam\b", r"\bsham\b", r"\bshyam\b",
                r"शाम", r"रात", r"மாலை", r"இரவு", r"ராத்திரி", r"ராத்ரி", r"சாயங்காலம்", r"சாயந்திரம்", r"மாலையில்", r"\braat(?:hiri|hri)\b", r"\brathiri\b", r"\biravu\b", r"\b(?:5|6|7|8)\s*(?:pm|p\.m\.)", r"\bafter (?:office|work)\b"],
}
# "available in a month", "next week", "after 10 days": later than the 3-day re-attempt window
FAR_FUTURE_PATTERNS = [
    r"\b(?:next|nxt|coming) (?:month|week)\b", r"\bin (?:a|one|1|two|2|few|a few|couple of) (?:months?|weeks?)\b",
    r"\bafter (?:a|one|1|two|2|few|a few|couple of) (?:months?|weeks?)\b", r"\b(?:a|one|1|two|2) (?:months?|weeks?) later\b",
    r"\bfor (?:a|one|1|two|2|few|a few|couple of) (?:months?|weeks?)\b", r"\bend of (?:the )?month\b",
    r"\b(?:in|after) (?:[4-9]|[1-9]\d|four|five|six|seven|ten|fifteen) days\b",
    r"\b(?:[4-9]|[1-9]\d|chaar|char|paanch|panch|das|pandrah) din (?:baad|bad|ke baad|tak|ke liye)\b",
    r"\b(?:ek|1|do|2|kuch|agle|agale) (?:mahin[ea]|mahine|month|hafte|hafta|week)\b",
    r"\bmahin[ea] (?:baad|bad|ke baad|ke end|ke aakhir)\b", r"\bmonth end\b", r"\bhafte (?:baad|bad|ke baad)\b", r"\bnext year\b", r"\bnew year\b",
    r"महीने", r"महीना", r"हफ्ते", r"हफ़्ते", r"सप्ताह", r"अगले महीने", r"அடுத்த மாதம்", r"ஒரு மாதம்", r"மாதம் கழித்து",
    r"அடுத்த வாரம்", r"\badutha (?:maasam|masam|vaaram|varam)\b", r"\boru (?:maasam|masam|vaaram|varam)\b",
    r"\b\d+\s*(?:-|to|se)\s*\d+\s*(?:hafte|hafton|weeks?|mahine|months?)\b", r"\b(?:[2-9]|1\d)\s*(?:hafte|hafton|weeks?|mahine|months?)\b",
    r"\b(?:mid|end of|after|by|in|till|until)[- ](?:jan|january|feb|february)\b", r"\b(?:jan|january|feb|february)\s+(?:ke\s+)?(?:mid|baad|end|me|mein)\b",
    r"हफ्ते बाद", r"वारம் கழித்து", r"வாரம் கழிச்சு", r"மாசம் கழிச்சு", r"வாரத்துக்கு அப்புறம்",
]
NATIVE_MONTHS = {
    "जनवरी": 1, "फरवरी": 2, "फ़रवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6, "जुलाई": 7, "अगस्त": 8,
    "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
    "ஜனவரி": 1, "பிப்ரவரி": 2, "மார்ச்": 3, "ஏப்ரல்": 4, "ஜூன்": 6, "ஜூலை": 7, "ஆகஸ்ட்": 8,
    "செப்டம்பர்": 9, "அக்டோபர்": 10, "நவம்பர்": 11, "டிசம்பர்": 12,
}
_NM = "|".join(sorted(NATIVE_MONTHS, key=len, reverse=True))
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
    m = re.search(r"(?<!\d)(\d{1,2})\s*(?:ம்\s*)?(?:तारीख\s*)?(" + _NM + r")", text) or \
        re.search(r"(" + _NM + r")\s*(\d{1,2})(?!\d)", text)
    if m:
        a, b = m.group(1), m.group(2)
        day, mon = (a, b) if a.isdigit() else (b, a)
        return DayRef(day_of_month=int(day), month=NATIVE_MONTHS[mon])
    m = re.search(r"(?<!\d)(\d{1,2})\s*-?\s*(?:तारीख|तारिख|\btarikh\b|\btareekh\b|\btaarikh\b|ஆம்\s*தேதி|ஆம்|தேதி|\bdate\b|\bko\b(?=\s*(?:subah|shaam|dopahar|morning|evening|afternoon)))", text, re.I)
    if m and 1 <= int(m.group(1)) <= 31:
        return DayRef(day_of_month=int(m.group(1)))    # "26 तारीख को", "26ஆம் தேதி"
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-]\d{2,4})?\b", t)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
        return DayRef(day_of_month=int(m.group(1)), month=int(m.group(2)))
    best = None                                   # the first one the customer said wins: "aaj shaam ya fir kal subah"
    for offset, pats in DAY_OFFSET_PATTERNS:
        for p in pats:
            m = re.search(p, text, re.I)
            if m and (best is None or m.start() < best[0] or (m.start() == best[0] and m.end() > best[1])):
                best = (m.start(), m.end(), offset)
    if best:
        return DayRef(offset=best[2])
    for wd, pats in WEEKDAYS.items():
        if _has(text, pats):
            return DayRef(weekday=wd)
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b(?!\s*(?:cross|floor|main|street|lane|block|stage|phase|road|sector|avenue|gali|tower|wing))", t)
    if m and not re.search(r"\b(?:flat|house|plot|sector|floor|cross|apartment|lane|block)\b", t):
        return DayRef(day_of_month=int(m.group(1)))
    return None


HOUR_RE = re.compile(r"(?<![\d:/-])(\d{1,2})(?::\d{2})?\s*(am|a\.m\.|pm|p\.m\.|baje|बजे|மணி|o'?clock|hrs?)", re.I)


BARE_HOUR_RE = re.compile(r"\b(?:after|post|from|around|by|at|before|between)\s+(\d{1,2})(?::\d{2})?\b(?!\s*(?:days?|din|st|nd|rd|th|%))", re.I)


def _slot_from_hour(text: str) -> str | None:
    m = HOUR_RE.search(text)
    if not m:
        b = BARE_HOUR_RE.search(text)        # "after 5", "around 7": delivery hours, so 1-7 means pm
        if not b:
            return None
        h = int(b.group(1))
        h = h + 12 if 1 <= h <= 7 else h
        if "before" in b.group(0).lower() and h <= 12:
            return "morning"
        return "morning" if 8 <= h < 12 else "afternoon" if 12 <= h < 16 else "evening" if 16 <= h <= 21 else None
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


ANY_DAY_PATTERNS = [r"\bany ?day\b", r"\bwhichever day\b", r"\byou decide\b", r"\bwhenever\b", r"\bkoi bhi din\b", r"\bkisi bhi din\b",
                    r"\bjab (?:marzi|marji|mann|man) (?:ho|kare|ho tab|aao|le aao)?", r"\bkabhi bhi\b", r"\baap (?:decide|dekh lo|bata do)\b",
                    r"कोई भी दिन", r"किसी भी दिन", r"जब मर्जी", r"जब मर्ज़ी", r"कभी भी", r"ஏதாவது ஒரு நாள்", r"எந்த நாளும்(?!\s*(?:சொல்ல|சொன்ன|கேட்க))",
                    r"எப்போ வேணாலும்", r"எப்ப வேணும்னாலும்", r"எப்போ வேணும்னாலும்"]
ANY_TIME_PATTERNS = [r"\bany ?time\b", r"\bjab marzi\b", r"जब मर्जी", r"जब मर्ज़ी", r"எப்போ வேணாலும்", r"\bkoi bhi time\b", r"\bwhenever\b", r"\ball day\b", r"\bfull day\b", r"\bany slot\b", r"\bkoi bhi (?:time|samay)\b",
                     r"\bkabhi bhi\b", r"\bpure din\b", r"कभी भी", r"किसी भी समय", r"எப்போது வேண்டுமானாலும்", r"எந்த நேரமும்"]


def extract_slot(text: str) -> str | None:
    found = [slot for slot, pats in SLOT_PATTERNS.items() if _has(text, pats)]
    if not found and _has(text, ANY_TIME_PATTERNS):
        return "any"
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
        if not positions:
            return found[0]
        between = text[positions[0][0]:positions[-1][0]]
        if re.search(r"\b(?:ya fir|ya phir|ya|or)\b|\sया\s|அல்லது", between, re.I):
            return positions[0][1]          # "aaj shaam ya fir kal subah": options, the first one leads
        return positions[-1][1]
    return None


# ---------------------------------------------------------------------------
# Address parsing (deterministic: addresses never go to an LLM)
# ---------------------------------------------------------------------------
PIN_LABEL = r"(?:pin\s*code|pincode|pin|zip|पिनकोड|पिन\s*कोड|पिन|பின்கோடு|பின்\s*கோடு|அஞ்சல்\s*குறியீடு)"
LANDMARK_PREFIX = re.compile(
    r"^(?:landmark\s*(?:is|:|-)?\s*|near(?:by)?\s+|opposite(?:\s+to)?\s+|opp\.?\s+|behind\s+|next to\s+|beside\s+|in front of\s+|"
    r"paas\s+(?:me|mein)\s+(?:wo\s+|ek\s+)?|saamne\s+(?:hi\s+)?(?:ek\s+)?|samne\s+(?:hi\s+)?(?:ek\s+)?)(.+?)(?:\s+(?:hai|h|है))?$",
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
SENTENCE_RE = re.compile(
    r"\b(?:is|was|were|are|wrong|galat|missing|likha|hai|couldn'?t|could not|please|bhaiya|bhai|sir|madam|courier|"
    r"delivery|boy|guy|find|found|incomplete|correct|change|update|tha|thi|nahi|mera|my|the address|number|"
    r"arey|arre|are|wahan|yahan|vahan|na|yaar|actually|wait)\b|गलत|था|है|தவறு", re.I)
ADDRESS_WORD_RE = re.compile(
    r"\b(?:flat|house|h\.?no|plot|sector|road|rd|street|st|nagar|colony|lane|cross|block|floor|apartment|apartments|"
    r"society|tower|wing|gali|mohalla|village|vill|post|extension|enclave|layout|phase|stage|main|salai|marg)\b|मकान|गली|नगर|"
    r"रोड|मार्ग|कॉलोनी|सोसाइटी|अपार्टमेंट|தெரு|நகர்|வீடு|ரோடு|சாலை|அபார்ட்மெண்ட்", re.I)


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


ADDR_LABEL_RE = re.compile(
    r"(?:\b(?:new |naya |mera |my |correct |sahi )?(?:address|addr|pata)\b|पता|அட்ரஸ்|முகவரி)\s*"
    r"(?:note\s*(?:karo|kar lo|karlo|kijiye)|likh\s*(?:lo|le|lijiye)|(?:wahi |yahi |ye |yeh |is |to )?(?:hai|h)\b|is\b|:|-|என்னன்னா|இது|(?=\s*\d))\s*[:\-]?\s*",
    re.I)
HOUSE_MARK_RE = re.compile(
    r"\b(?:flat|house|h\.?\s*no|door\s*no|plot|qtr|quarter|bldg|building\s*no|shop|office\s*no|room|apt)\b|#\s*\d|\b[A-Za-z]-\d{1,4}\b|"
    r"\b\d{1,4}[A-Za-z]?\s*,|हाउस नंबर|मकान|फ्लैट|प्लॉट|டோர்|வீட்டு எண்|எண்\s*\d|नंबर\s*\d|\bno\.?\s*\d", re.I)
CHATTY_RE = re.compile(
    r"\b(?:ki|le|lo|hai|bas|itna|samajh|bol|raha|rahi|please|pls|wahi|yaar|bhai|bhaiya|sir|so|just|wait|actually|"
    r"note|karo|likh|aur|and|my|mera|new|naya|deliver|bhej|send|to|kar|dijiye|tha|thi)\b|कर|दीजिए|भाई|है", re.I)
# words that end the chit-chat right before an address: "... kondu varu da | Anna Nagar 3rd street", "... स्पीकर है | 799 वाला ..."
CHATTER_END_RE = re.compile(
    r"\b(?:da|di|bhai|bhaiya|yaar|hai|hoon|hu|na|to|toh|please|pls|do|dena|dijiye|bhejo|bhej do|bhejna|kondu varu|kondu vanga|kudunga|"
    r"deliver|send|bring|address|adress|pe|par)\b(?:\s*[:,-])?|(?:है|हूँ|हूं|भाई|दो|देना|दीजिए|भेजो|पते पर|एड्रेस पर)(?=\s)|"
    r"(?:கொடுங்க|அனுப்புங்க|அட்ரசுக்கு|முகவரிக்கு|தம்பி|அண்ணா)(?=\s)", re.I)
TRAIL_FILLER_RE = re.compile(
    r"(?:\s+|^)(?:par|pe|per|pr|hai|h|bhai|yaar|please|pls|kar\s*(?:do|dijiye|dena)|likh\s*(?:le|lo)|note\s*kar\s*lo|"
    r"पर|पे|है|भाई|कर\s*(?:दीजिए|दो|देना)|சார்|அண்ணா)[\s.!,]*$", re.I)


LEAD_IN_RE = re.compile(
    r"^\s*(?:(?:fine|ok|okay|then|so|haan|ha|han|yes|yeah|whatever|theek hai|thik hai|accha|achha|acha|alright|right|well|please|pls|in that case)[\s,.!]+)*"
    r"(?:(?:can you|could you|please|pls|just|instead)\s+)*(?:deliver|send|ship|bring|drop|redirect)\s+(?:it|this|that|the (?:parcel|package|order|item)|my (?:parcel|package|order))?\s*"
    r"(?:instead\s+)?(?:to|at)\s+(?:my (?:new |other |office |friend'?s? )?(?:address|place|home|office)\s*[:,-]?\s*)?", re.I)


def _address_text(text: str) -> str:
    """Pull the address out of a chatty message before it is split into parts."""
    t = norm(text)
    # chit-chat joined by "aur haan", "also": keep only the pieces that look like an address
    pieces = [p for p in re.split(r"(?<=\w\w[.!?।])\s+|(?<=[!?।])\s+|\n+|\b(?:aur haan|aur ha|also|and also|aur suno)\b", t, flags=re.I) if p and p.strip(" ,")]
    def addressy(p: str) -> bool:
        return bool(re.search(r"(?<!\d)\d{6}(?!\d)", p) or (ADDRESS_WORD_RE.search(p) and re.search(r"\d", p))
                    or HOUSE_MARK_RE.search(p) or ADDR_LABEL_RE.search(p)
                    or re.match(r"\s*(?:landmark|near|opposite|opp\.?)\b", p, re.I))
    pieces = [re.sub(r"^\s*(?:mera|meri|my|hamara|मेरा|मेरी)\s+(?=\S)", "", p.strip(" ,"), flags=re.I) for p in pieces]
    keep = [p for p in pieces if addressy(p)]
    if keep and len(keep) < len(pieces):
        t = " , ".join(keep)
    m = SAME_ADDR_RE.match(t.strip())
    if m:                                   # "முகவரி சரிதான், 12 MG Road": drop the "address is right" part
        t = re.sub(r"^\S*[\s,:-]*", "", t.strip()[m.end():])
    # "... bas itna samajh le ki Flat 302 ..." / "Address: Flat 4B ..." : start at the label or the house number
    t = re.sub(r"^\s*(?:(?:new|naya|current)\s+)?(?:पता|pata|address|அட்ரஸ்|முகவரி)\s*(?:is|hai|है|:|-)?\s+(?=\S)", "", t, flags=re.I)
    # "Fine, then deliver it to 14 FC Road ...": drop the lead-in before the address itself
    t = LEAD_IN_RE.sub("", t)
    for lab in reversed(list(ADDR_LABEL_RE.finditer(t))):
        tail = t[lab.end():]
        if re.search(r"\d", tail) or ADDRESS_WORD_RE.search(tail):
            t = tail
            break
    if not HOUSE_MARK_RE.search(t):
        aw = ADDRESS_WORD_RE.search(t) or re.search(r"(?<!\d)\d{6}(?!\d)", t)
        if aw:
            head = t[:aw.start()]
            cuts = list(CHATTER_END_RE.finditer(head))
            if cuts and len(head.split()) > 4:
                t = t[cuts[-1].end():].lstrip(" ,.:-")
    m = next((mm for mm in HOUSE_MARK_RE.finditer(t) if re.search(r"\d", mm.group(0)) or re.match(r"[^.!?]{0,12}\d", t[mm.end():])), None)
    if m and m.start() > 0:
        head = t[:m.start()]
        last = head.split(",")[-1]           # only the words right before the house number
        if last.strip() and (CHATTY_RE.search(last) or len(last.split()) > 6
                             or not (re.search(r"\d", last) or ADDRESS_WORD_RE.search(last))):
            t = head[:len(head) - len(last)] + t[m.start():]
    # nothing after the pincode belongs to the address; then drop "kar dijiye bhai" style endings
    pm = re.search(r"(?<!\d)\d{6}(?!\d)", t)
    if pm:
        after = t[pm.end():]
        cue = re.search(r"\b(?:landmark|near|opposite|opp\.?|behind|beside|ke paas|ke pass|ke saamne|ke samne)\b|के पास|के सामने|"
                        r"அருகில்|அருகே|எதிரில்|பக்கத்தில்", after, re.I)
        # keep the part holding the landmark ("..., 800001, SBI bank ke paas"), drop chatter after the sentence
        t = t[:pm.end()] + ((" , " + re.split(r"[!?।\n]|\.\s", after.lstrip(" .,"))[0].strip(" ,.")) if cue else "")
    t = re.sub(r"^\s*(?:mera|meri|my|hamara|मेरा|मेरी)\s+(?=\S)", "", t, flags=re.I)
    for _ in range(4):
        t2 = TRAIL_FILLER_RE.sub("", t).strip(" ,.-")
        if t2 == t:
            break
        t = t2
    return t.strip(" ,.-")


def clean_landmark(text: str) -> str:
    """"Haan bhai, Mayur Vihar Metro station ke paas hi hai building, wahan aake call kar lega" -> "Mayur Vihar Metro station"."""
    t = norm(text).strip()
    m0 = re.search(r"(?:landmark|लैंडमार्क|லேண்ட்மார்க்|அடையாளம்)[^:：]{0,30}[:：]\s*(.+)$", t, re.I)
    if m0:
        t = m0.group(1)
    t = re.sub(r"\s+(?:ke|ka|ki)\s+(?:bagal|bagal mein|paas|pass|saamne|samne|peeche|piche|aage)(?:\s+(?:mein|me|hai|hi))*\W*$", "", t, flags=re.I)
    t = re.sub(r"^(?:daal do|dal do|daalo|add kar do|add kar dijiye|add kardo|daal dijiye|likh do|likh lo|likh lijiye|likhiye|note karo|note kar lo|note kar lijiye|likho|add karo|add kar do|jod do|jodo|put|add|write|डाल दो|लिख दो|जोड़ दो)\s+", "", t, flags=re.I)                    # "bas landmark jod do: Saraswati School" -> "Saraswati School"
    t = re.split(r"[.!?।\n]|,\s*(?:wahan|vahan|aur|and|but|par)\b", t)[0]
    for _ in range(4):
        t2 = re.sub(r"^(?:haan|han|ha|haa|yes|yeah|yep|ji|ok|okay|sure|bhai|bhaiya|sir|madam|हां|हाँ|जी|ஆம்|ஆமா|சரி|"
                    r"landmark\s*(?:to|toh|तो)?\s*(?:hai|is|:)?|to|toh|तो|near\s*by|पास में|அருகில்|ஒரு|there is a|there's a|it's|its)(?=[\s,.!:-]|$)[\s,.!:-]*", "", t, flags=re.I).strip()
        t2 = re.sub(r"[\s,]*(?:hai|है|hi hai|ही है|है वहां|hai wahan|wahan|वहां|वहाँ|building|irukku|இருக்கு|உள்ளது|சார்|sir|"
                    r"hai na|है ना|ka|ke paas hi hai|जी|ji|hai ji|(?:hai\s+)?(?:bilkul\s+)?paas\s+(?:me|mein)(?:\s+hi)?|"
                    r"है\s+(?:बिल्कुल\s+)?पास\s+में(?:\s+ही)?)$", "", t2, flags=re.I).strip()
        if t2 == t:
            break
        t = t2
    m = re.match(r"^(.+?)\s+(?:ke\s+paas|ke\s+pass|ke\s+saamne|के\s+पास|के\s+सामने|அருகில்|பக்கத்தில்)(?:\s+(?:hi|ही))?(.*)$", t, re.I)
    if m and len(m.group(1).split()) <= 6:
        rest = re.sub(r"\b(?:hi|hai|building|ghar|flat|है|ही|बिल्डिंग|घर)\b|है|ही", " ", m.group(2), flags=re.I).strip(" ,.")
        if not rest:
            return m.group(1).strip(" ,.")
        return re.sub(r"\s+(?:hi\s+)?hai\s+|\s+ही\s+है\s+", " ", t).strip(" ,.")
    return t.strip(" ,.") or text.strip()


LANDMARK_CUE_RE = re.compile(r"\b(?:landmark|near|opposite|opp|behind|samne|saamne|paas me|paas mein|ke paas|ke pass)\b|के पास|के सामने|"
                             r"அருகில்|அருகே|எதிரில்|பக்கத்தில்|கிட்ட", re.I)


def find_landmark(text: str) -> str | None:
    for clause in re.split(r"[,.!?।\n]+|\.\.", norm(text)):
        if LANDMARK_CUE_RE.search(clause):
            lm = clean_landmark(clause)
            if lm and len(lm) > 2:
                return lm
    return None


CONTACT_RE = re.compile(r"(?:\b(?:call|phone|mobile|contact|whatsapp)\b[^,]{0,12}?)?(?:\+?91[\s-]?)?(?<!\d)\d{5}[\s-]?\d{5}(?!\d)|"
                        r"\S+@\S+\.\w+|\b(?:or|ya)\s*(?=,)", re.I)
STAY_RE = re.compile(r"\b(?:i\s+(?:stay|live|am staying|reside)\s+(?:at|in)|we\s+(?:stay|live)\s+(?:at|in)|"
                     r"main\s+\S+\s+(?:mein|me)\s+rehta|my (?:house|home|flat) is (?:at|in)?)\s*", re.I)


def parse_address(text: str) -> AddressParse:
    res = AddressParse()
    res.pincode, res.bad_pincode = extract_pincode(text)
    # a phone number or email is not part of the address: drop the whole piece that carries one
    phone_mail = re.compile(r"(?:\+?91[\s-]?)?(?<!\d)\d{5}[\s-]?\d{5}(?!\d)|\S+@\S+\.\w+")
    pieces = re.split(r"(,)", text)
    text = "".join(p for p in pieces if not phone_mail.search(p)) if phone_mail.search(text) else text
    text = STAY_RE.sub("", CONTACT_RE.sub(" ", text)).strip(" ,")
    body = _strip_preamble(_address_text(text))
    parts = [p.strip(" .।-") for p in re.split(r"[,\n;]", body) if p.strip(" .।-")]
    line_parts: list[str] = []
    for p in parts:
        # pincode segment
        if re.fullmatch(PIN_LABEL + r"?\s*(?:is|:|-)?\s*\d[\d\s]{2,8}\d\s*(?:hai|है)?", p, re.I):
            continue
        p_clean = re.sub(PIN_LABEL + r"\s*(?:is|:|-)?\s*\d[\d\s]{2,8}\d", "", p, flags=re.I).strip(" .")
        for num in (res.pincode, res.bad_pincode):
            if num and re.search(rf"(?<!\d){num}(?!\d)", p_clean):
                p_clean = re.sub(rf"(?<!\d){num}(?!\d)", "", p_clean).strip(" .")
        p_clean = p_clean.strip(" .-")
        if not p_clean:
            continue
        lm = re.search(r"\s*\b(?:aur|and|और)?\s*landmark\s*(?:hai|is|:|-)?\s*(.+)$", p_clean, re.I)
        if lm and not res.landmark:
            res.landmark = clean_landmark(lm.group(1))
            p_clean = p_clean[:lm.start()].strip(" ,.")
            if not p_clean:
                continue
        im = re.search(r"\s(?:near|opposite|opp\.?|behind|beside|next to)\s+(.+)$", p_clean, re.I)
        if im and not res.landmark and re.search(r"\d|" + ADDRESS_WORD_RE.pattern, p_clean[:im.start()], re.I):
            words = im.group(1).split()
            res.landmark = " ".join(words[:3]).strip(" ,.")
            rest = " ".join(words[3:])
            p_clean = (p_clean[:im.start()] + (" " + rest if rest else "")).strip(" ,.")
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
        # "Bhaiya address hai H.No 56" -> "H.No 56"; "it's 14B" -> "14B"; "please deliver to 22 MG Road" -> "22 MG Road"
        p_clean = re.sub(r"^.{0,60}?\b(?:address|pata|पता|முகவரி)\s*(?:is|hai|है|:|-)\s*", "", p_clean, flags=re.I).strip()
        p_clean = re.sub(r"^(?:it'?s|it is|its|please\s+)?(?:deliver(?:\s+it)?\s+to|send(?:\s+it)?\s+to|it'?s|it is|its)\s+", "",
                         p_clean, flags=re.I).strip()
        if not p_clean:
            continue
        if not re.search(r"\d", p_clean) and SENTENCE_RE.search(p_clean):
            continue      # a sentence about the address, not part of it

        titled = len(p_clean.split()) >= 2 and all(w[:1].isupper() for w in p_clean.split() if w[:1].isalpha())
        if not re.search(r"\d", p_clean) and (extract_day(p_clean) or extract_slot(p_clean)) \
                and not ADDRESS_WORD_RE.search(p_clean) and not titled:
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
    # money and clock times are not house numbers: "₹799 ka change", "7 மணிக்கு", "after 5"
    text = re.sub(r"\b(?:after|before|by|till|until|around|at|ke baad|se pehle|baad|pehle)\s+\d{1,2}(?:[:.]\d{2})?(?!\d)|"
                  r"\d{1,2}(?:[:.]\d{2})?\s+(?:ke baad|se pehle|ke pehle|baje|o'?clock|के बाद|से पहले|மணிக்கு\s*(?:மேல|பிறகு|அப்புறம்))", " ", text, flags=re.I)
    text = re.sub(r"₹\s*\d+|\b\d+\s*(?:rs|rupees|rupaye|rupay|/-)|\b\d{1,2}\s*(?:am|pm|baje|बजे|மணி\S*)|\b\d+\s*%|\b\d+\s*-\s*\d+\s*(?:hafte|weeks?|din|days?)",
                  " ", text, flags=re.I)
    has_num = bool(re.search(r"\d", text))
    strong = ADDRESS_WORD_RE.search(text) or HOUSE_MARK_RE.search(text) or \
        re.search(r"\b(?:address|pin ?code|landmark)\b|पता|पिन|முகவரி|பின்கோடு", text, re.I)
    return (has_num and bool(strong)) or bool(re.search(r"(?<!\d)\d{6}(?!\d)", text))


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------
NEGATION_RE = re.compile(
    r"\b(?:not|no(?!\.?\s*\d)|never|can'?t|cannot|won'?t|isn'?t|doesn'?t|don'?t|busy|unavailable|nahi|nahin|nhi|mat|"
    r"na(?=\s+(?:aana|aao|aaye|aaiye|bhejo|bhejna|bhejiye|ho|hoga|chalega|ho payega|ho paega|possible|milega|rahunga|rahungi))|"
    r"mushkil|nai)\b|not possible|won't be|\bis bad\b|\bbad day\b|\bnot good\b|\bno good\b|\bdoesn'?t (?:work|suit)|\bwon'?t (?:work|suit)|"
    r"\S+ாதீங்க|\S+ாதீர்கள்|\S+ாதே(?!\S)|வேணாம்|மாட்டேன்|\bnot (?:free|around|home|available)\b|\b(?:i'?m|i am|i'?ll be|i will be|we'?re|we will be)\s+(?:out|away|travell?ing|at work|in office|in college)\b|\bnahi chalega\b|\bnahi chal(?:ega|egi)\b|ठीक नहीं|नहीं|नही|मत(?!लब)|मुश्किल|இல்லை|வேண்டாம்|முடியாது|இயலாது|வர வேண்டாம்",
    re.I)
# "par"/"पर" is also "on" ("ghar par nahi"): only a "but" when it doesn't follow a place word
_PAR_LB = "".join(f"(?<!{w})" for w in ("ghar", "gher", "office", "dukaan", "address", "kaam", "phone", "gate", "time",
                                          "घर", "ऑफिस", "दफ्तर", "दुकान", "पते", "काम", "फोन", "गेट", "टाइम"))
LEAD_NO_RE = re.compile(r"^\W*(?:nahi|nahin|nhi|no|nope|na|नहीं|नही|இல்லை|இல்ல)\W+(?!more\b|chahiye|चाहिए|वेண்டாம்)(?=.*(?:kar do|kardo|kar dijiye|bhej|please|pls|chahiye|karo|rakh|kijiye|कर दो|कर दीजिए|भेज|रख|வேணும்|வேண்டும்|பண்ணுங்க|வாங்க|மாத்து))", re.I)
_DAYW = r"(?:parso|parson|kal|aaj|tomorrow|today|monday|tuesday|wednesday|thursday|friday|saturday|परसों|कल|आज)"
# "kal nahi parso subah": the "nahi" closes the first day; a clause boundary goes after it
DAY_NOT_DAY_RE = re.compile(r"(" + _DAYW + r"\s+(?:nahi|nhi|नहीं))\s+(?=" + _DAYW + r"|subah|shaam|dopahar|सुबह|शाम|दोपहर)", re.I)
CLAUSE_SPLIT_RE = re.compile(r"[,.;!?।\n]+|\s(?:but|lekin|magar|instead|rather|warna|varna|nahi toh?|otherwise|fine|chalo|so|and|aur|also|"
                             r"ஆனால்|लेकिन|बल्कि|वरना|और)\s|" + _PAR_LB + r"\s(?:par|पर)\s", re.I)


DELIVER_WISH_RE = re.compile(r"\b(?:deliver|redeliver|re-deliver|send|bring|come|ship)\b|\bbhej\w*|\bde dena\b|\bde do\b|\blao\b|\bla dena\b|"
                             r"\baa jao\b|\baana\b|भेज|दे देना|दे दो|दे दीजिए|ले आना|लाना|ले आइए|आ जाना|வாங்க|கொண்டு\s*வா|அனுப்பு|குடுங்க|கொடுங்க",
                             re.I)
MISTAKE_RE = re.compile(r"\bby mistake\b|\bmistakenly\b|\baccident\w*|\bgalti se\b|गलती से|தெரியாம|தவறுதலா", re.I)
CORRECTION_RE = re.compile(r"\b(?:no wait|wait|actually|sorry|instead|rather|make it|change (?:it )?to|nahi nahi|matlab)\b", re.I)


def split_clauses(text: str) -> list[str]:
    text = LEAD_NO_RE.sub(lambda m: m.group(0).strip(" ,.") + ", ", text, count=1)
    return [c.strip() for c in CLAUSE_SPLIT_RE.split(DAY_NOT_DAY_RE.sub(r"\1, ", text)) if c and c.strip()]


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
    after_day: DayRef | None = None    # "Wednesday tak busy hoon": deliver only after this day
    landmark: str | None = None        # a landmark the message names outright
    floor: str | None = None           # "second floor" added to an address the customer otherwise confirmed

    def has(self, intent: str) -> bool:
        return intent in self.intents


# "abhi message mat bhejo, office mein hoon": a "not now", not an opt-out
TEMPORAL_RE = re.compile(r"\b(?:abhi|abi|now|right now|for now|today|aaj|filhaal|fil haal|is waqt|at the moment|currently)\b"
                         r"|अभी|फिलहाल|फ़िलहाल|आज|இப்போ|இப்போது|இப்ப\b", re.I)
BUSY_RE = re.compile(r"\b(?:busy|office|meeting|bahar|out of (?:town|station)|travel\w*|away|driving|class|kaam|work)\b"
                     r"|बाहर|ऑफिस|दफ्तर|मीटिंग|व्यस्त|बिज़ी|बिजी|काम|வெளியே|ஆபிஸ்|ஆஃபீஸ்|பிஸி|வேலை|மீட்டிங்", re.I)
STRONG_STOP_RE = re.compile(r"\b(?:never|again|any ?more|no more|ever|unsubscribe|opt[\s-]?out|dobara|phir se|fir se|aage se|kabhi|kitn[ae]|bas karo)\b"
                            r"|दोबारा|फिर से|आगे से|कभी|और मैसेज|कितने|மறுபடியும்|இனிமே|இனி|எத்தனை", re.I)
# "kal office par rahunga", "I'm busy tomorrow": the customer is away that day
AWAY_RE = re.compile(r"\b(?:office|bahar|busy|travel\w*|out of (?:town|station)|away)\s*(?:par|pe|mein|me|mai)?\s*(?:rahunga|rahungi|hoon|hun|hu|hoga|hogi|rahenge|hai|h)\b"
                     r"|\b(?:i'?m|i am|i will be|i'?ll be|will be)\s+(?:busy|away|out|travell?ing|at (?:work|office))\b"
                     r"|(?:ऑफिस|बाहर|व्यस्त)\s*(?:में|पर)?\s*(?:रहूँगा|रहूंगा|रहूँगी|रहूंगी|हूँ|हूं)"
                     r"|\b(?:won'?t|will not|wont) be (?:home|there|around|available|in town)\b|\b(?:ghar (?:pe|par) )?nahi rahunga\b|\bnahi rahungi\b"
                     r"|घर\s*(?:पर|पे)?\s*नहीं\s*(?:रहूँगा|रहूंगा|रहूँगी|रहूंगी|हूँ|हूं)"
                     r"|\b(?:nobody|no one|no-one) (?:will be|is|would be) (?:home|there|in)\b|\bkoi (?:nahi|nhi) (?:hoga|rahega)\b|कोई\s*नहीं\s*(?:होगा|रहेगा)"
                     r"|யாரும்\s*(?:\S+\s*)?இருக்க\s*மாட்ட|இருக்க\s*மாட்டாங்க|இருக்க\s*மாட்டேன்|இருக்க\s*மாட்டோம்|ஊர்ல\s*இல்ல|ஊரில்\s*இல்லை|வெளியூர்|வீட்ல\s*இல்ல|வீட்டில்\s*இல்லை", re.I)
# "Wednesday tak busy hoon", "till Friday I'm away", "வெள்ளி வரை ஊர்ல இல்ல"
UNTIL_RE = re.compile(r"\b(?:tak|tk|until|till|untill|upto)\b|तक|வரை", re.I)
AFTER_RE = re.compile(r"\b(?:uske baad|us ke baad|after that|after|ke baad|baad me|baad mein)\b|उसके बाद|के बाद|அப்புறம்|பிறகு|அதுக்கு அப்புறம்", re.I)

# "address sahi hai", "same address", "அதே முகவரி தான்": the address on file is right; nothing to change
SAME_ADDR_RE = re.compile(r"^\W*same\W*$|\bsame (?:address|place|addr)\b|\b(?:old|purana|pehle wala) (?:address|pata) (?:hi )?(?:sahi|theek|thik|ok)|\b(?:address|addr|pata)\s+(?:is\s+)?(?:sahi|theek|thik|correct|right|same|wahi|vahi)\b|"
                          r"\b(?:wahi|vahi|wohi) (?:address|pata)\b|\baddress (?:is )?fine\b|"
                          r"(?:पता|एड्रेस|ऐड्रेस)\s*(?:सही|वही|ठीक)|वही (?:पता|एड्रेस)|அதே\s*(?:முகவரி|அட்ரஸ்|அட்ரெஸ்)|(?:முகவரி|அட்ரஸ்)\s*சரி", re.I)

PAST_RE = re.compile(r"\b(?:i was|we were|was|were|tha|thi|the|baithi|baitha|wait kiya|kiya)\b|था|थी|थे|இருந்தேன்|இருந்தோம்|வந்தாங்க", re.I)
WANT_VERB_RE = re.compile(r"\b(?:deliver|send|bring|come|bhej|bhejo|bhejna|le aao|aana|karo|do|please|pls|can you)\b|भेज|लाइए|கொண்டு|அனுப்ப", re.I)


WHY_NOT_RE = re.compile(r"\bwhy (?:can'?t|cant|cannot|not|won'?t)\b|\bkyun? nahi\b|\bkyon nahi\b|क्यों नहीं|ஏன் முடியாது", re.I)


def _dont_want_is_conditional(t: str) -> bool:
    """"warna cancel karo", "nahi toh return kar do": the return is a threat tied to a condition, not a decision."""
    for clause in re.split(r"[.!?।\n]+", t):
        m = CONDITIONAL_RE.search(clause)
        if m and _has(clause[m.start():], DONT_WANT_PATTERNS) and not _has(clause[:m.start()], DONT_WANT_PATTERNS):
            return True
    return False


# "stop fooling me", "stop the return", "டெலிவரியை நிறுத்துங்க", "வண்டிய நிறுத்துங்க": stop with an object
# other than messages, calls or contact is not an opt-out
STOP_OTHER_OBJECT_RE = re.compile(
    r"\bstop\s+(?!(?:bother|disturb|messag|call|text|ping|spam|contact|remind|send|following|chasing)\w*)\w+ing\b|"
    r"\bstop\s+(?:the\s+|my\s+|this\s+)?(?:return|rto|delivery|order|parcel|vehicle|bike|car|van|truck|courier|cancel\w*)\b|"
    r"(?:டெலிவரி|வண்டி|பைக்|ஆர்டர்|ரிட்டர்ன்|கூரியர்|பார்சல்)\S*\s*(?:\S+\s*)?நிறுத்த", re.I)
MSG_WORD_RE = re.compile(r"\b(?:messag\w*|msgs?|texts?|texting|sms|whatsapp\w*|pings?|pinging|notifications?|reminders?)\b|"
                         r"मैसेज|मेसेज|संदेश|एसएमएस|मेसेज़|மெசேஜ்\S*|மெஸேஜ்\S*|செய்தி\S*|எஸ்எம்எஸ்", re.I)
STOPWORD_RE = re.compile(r"\b(?:stop\w*|quit\w*|no more|any ?more|don'?t|do not|never|mat|band|bandh|nahi|nahin|nhi|enough|cease|unsubscribe|"
                         r"vendam|venam|vendaam|venaam)\b|बंद|मत(?!लब)|नहीं|न\s+भेज|बस\s+करो|வேண்டாம்|வேணாம்|அனுப்பாத\S*|நிறுத்து\S*|போதும்", re.I)
# "message me", "just text me", "msg kar dena": a request to be messaged, not a STOP
MSG_ME_RE = re.compile(r"(?<!don't )(?<!dont )(?<!do not )(?<!never )(?<!stop )\b(?:just |please |pls |only )?(?:message|msg|text|whatsapp|sms) (?:me|karna|kar dena|kar do|kijiye)\b"
                       r"(?!\s+(?:again|any ?more|after|now))", re.I)


def _clause_stop(t: str) -> bool:
    """A messages word and a stop or negative word in the same clause: "quit messaging me after this",
    "இனி எனக்கு மெசேஜ் வேண்டாம்", "ab message mat bhejna"."""
    for c in split_clauses(t):
        strong = re.search(r"\b(?:stop\w*|quit\w*|band|bandh|unsubscribe|no more|any ?more|cease|enough|bas karo)\b|बंद|बस\s*करो|நிறுத்து|போதும்", c, re.I)
        if not strong and ("?" in t or re.search(r"\b(?:kya|kyun|kyon|is (?:this|it)|hai na|toh nahi)\b|क्या|है ना", c, re.I)):
            continue                       # "ye fraud message toh nahi hai na?": a question about a message, not a STOP
        if MSG_WORD_RE.search(c) and STOPWORD_RE.search(c) and not MSG_ME_RE.search(c) \
                and not re.search(r"\bstop\s+(?:at|by|near)\b|\bbus stop\b|\bdon'?t stop\b|reminder\s+(?:bhej|send)|"
                                  r"(?:nahi|nhi|nahin)\s+(?:aaya|aayi|aaye|mila|mili)|(?:नहीं|नही)\s*(?:आया|आई|मिला|मिली)|"
                                  r"\bdidn'?t (?:get|receive|see)|\bnot (?:got|received|getting|receiving)|\bnever (?:got|received)|"
                                  r"வரல|வரவில்லை|கிடைக்கல|கிடைக்கவில்லை", c, re.I):
            return True
    return False


def understand(text: str, fallback_lang: str = "en") -> Understanding:
    t = norm(text)
    # "Good morning, tomorrow evening is fine": a greeting is not a slot (only stripped when more follows)
    g = re.match(r"^\W*(?:good\s+(?:morning|afternoon|evening|night)|gm|suprabhat|शुभ\s*प्रभात|सुप्रभात|காலை\s*வணக்கம்|"
                 r"மாலை\s*வணக்கம்)(?:\s+(?:sir|madam|ji|bhai|ma'?am))?\W+(?=\S)", t, re.I)
    if g:
        t = t[g.end():]
    low = t.lower()
    u = Understanding(language=detect_language(t, fallback_lang))
    stripped = low.strip(" .!?")
    if stripped in STOP_EXACT or t.strip() in STOP_EXACT or re.fullmatch(r"\s*stop\s*[.!]*\s*", low):
        u.intents.append("stop")
        return u
    if _has(t, ABUSE_PATTERNS):
        u.intents.append("abuse")
    # "thanks. now STOP", "STOP, I will not take this parcel", "S.T.O.P": a capital STOP is the keyword wherever it is
    other_obj = bool(STOP_OTHER_OBJECT_RE.search(t)) and not MSG_WORD_RE.search(t)
    caps_stop = re.search(r"(?<![A-Za-z])S\.?T\.?O\.?P(?![A-Za-z])", t) and not re.search(r"BUS\s+STOP|STOP\s+(?:BY|AT|NEAR)", t, re.I)
    if caps_stop or _clause_stop(t) or (_has(t, STOP_PATTERNS) and not other_obj
                                        and not re.search(r"stop wasting|bus stop|don'?t stop", low)):
        if TEMPORAL_RE.search(t) and BUSY_RE.search(t) and not STRONG_STOP_RE.search(t):
            u.intents.append("busy_now")    # "not now, I'm in office": hold off, don't opt them out
        else:
            u.intents.append("stop")
    if _has(t, HUMAN_PATTERNS):
        u.intents.append("human")
    if _has(t, DISCOUNT_PATTERNS):
        u.intents.append("discount")
    time_neg_clauses = [c for c in split_clauses(t) if NEGATION_RE.search(c) and (extract_day(c) or extract_slot(c))]
    t_wo_time_neg = t
    for c in time_neg_clauses:
        t_wo_time_neg = t_wo_time_neg.replace(c, " ")
    if _has(t, WRONG_NUMBER_PATTERNS):
        u.intents.append("wrong_number")
    if _has(t, TRUST_PATTERNS):
        u.intents.append("trust")
    if _has(t, DISPUTE_PATTERNS):
        u.intents.append("dispute")
    if _has(t, PICKUP_PATTERNS):
        u.intents.append("pickup")
    if _has(t, ITEM_INFO_PATTERNS):
        u.intents.append("item_info")
    if u.has("wrong_number"):
        pass  # a stranger's "not my order" is not the customer's return request
    elif _has(t, NOT_ORDERED_PATTERNS):
        u.intents.append("not_ordered")
    elif _has(t_wo_time_neg, DONT_WANT_PATTERNS) and not _has(t, [r"\bdon'?t want (?:to )?(?:pay )?cash", r"cash nahi",
                                                                   r"\bdon'?t want (?:other|another|different|any other|those) (?:days?|dates?|times?|slots?)\b",
                                                                   r"\b(?:dusra|doosra|aur koi) din nahi chahiye\b"]) \
            and not _has(t, KEEP_IT_PATTERNS) and not _dont_want_is_conditional(t):
        u.intents.append("dont_want")
    if _has(t, KEEP_IT_PATTERNS):
        u.intents.append("want_it")
    if "dont_want" in u.intents and MISTAKE_RE.search(t) and re.search(r"\b(?:i|we)\s+(?:still\s+)?(?:want|need)\s+it\b|"
                                                                      r"(?<!nahi )(?<!nhi )\bchahiye\b|(?<!नहीं )चाहिए|வேணும்|வேண்டும்", t, re.I):
        u.intents = [i for i in u.intents if i != "dont_want"] + ["want_it"]   # "my son refused it by accident, I want it"
    if "dont_want" in u.intents and DELIVER_WISH_RE.search(t) and \
            not re.search(r"\bback\b|\breturn|\brto\b|\bwapas\b|\bvapas\b|वापस|रिटर्न|திருப்பி|ரிட்டர்ன்", t, re.I) and (
            MISTAKE_RE.search(t) or extract_day(t) or extract_slot(t) or re.search(r"\bnew address\b|नए पते|नया पता|புது\s*(?:அட்ரஸ்|முகவரி)", t, re.I)):
        # "I refused by mistake, deliver it tomorrow", "abhi nahi chahiye, shanivar ko de dena": they want it, later
        u.intents.remove("dont_want")
        u.intents = [i for i in u.intents if i != "want_it"] + ["want_it"]
    if "dont_want" in u.intents and "dispute" in u.intents and \
            not _has(re.sub(r"\brefus\w*|रिफ्यूज|ரிஃபியூஸ்", " ", t, flags=re.I), DONT_WANT_PATTERNS):
        u.intents.remove("dont_want")       # "maine kab refuse kiya?" disputes the courier, it doesn't refuse
    if "dont_want" in u.intents:
        corr = CORRECTION_RE.search(t)
        if corr and _has(t[corr.end():], WANT_IT_PATTERNS + [r"\bwants? it\b", r"\bdeliver\b", r"\bsend it\b"]) \
                and not _has(t[corr.end():], DONT_WANT_PATTERNS):
            u.intents.remove("dont_want")   # "i don't want it... wait actually my brother wants it": the later wish counts
            u.intents.append("want_it")
    if ("busy_now" in u.intents or "stop" in u.intents) and "dont_want" in u.intents \
            and not _has(t, [r"\b(?:cancel|return|refuse|wapas|vapas)", r"रद्द|कैंसिल|वापस|लौटा", r"ரத்து|கேன்சல்|திருப்பி"]):
        u.intents.remove("dont_want")       # "message nahi chahiye" / "abhi mat bhejo" is about messages, not the parcel
    if _has(t, PREPAID_PATTERNS) or (_has(t, NO_CASH_PATTERNS) and _has(t, [r"online", r"upi", r"link", r"pay"])):
        u.intents.append("prepaid")
    elif _has(t, NO_CASH_PATTERNS):
        u.intents.append("no_cash")
    neg_pairs, pos_days, wish_days = [], [], []
    story = "dispute" in u.intents
    for clause in split_clauses(t):
        d, sl = extract_day(clause), extract_slot(clause)
        if story and PAST_RE.search(clause) and not WANT_VERB_RE.search(clause):
            continue          # "I was home the whole morning": a story about the failed attempt, not a wish
        if d and UNTIL_RE.search(clause) and (BUSY_RE.search(t) or AFTER_RE.search(t) or NEGATION_RE.search(clause)
                                              or _has(clause, [r"ghar (?:pe|par) nahi", r"घर पर नहीं", r"ஊர்ல இல்ல", r"இருக்க மாட்டேன்"])):
            u.after_day = u.after_day or d          # busy until that day; the delivery comes after it
            continue
        if d and AWAY_RE.search(clause) and not WANT_VERB_RE.search(clause) and not NEGATION_RE.search(clause):
            neg_pairs.append((d, None))            # "kal office par rahunga": that day is out
            continue
        if NEGATION_RE.search(clause) and not _has(clause, DISPUTE_PATTERNS) and not WHY_NOT_RE.search(clause):
            neg_pairs.append((d, sl))
        else:
            if d:
                pos_days.append(d)
                if WANT_VERB_RE.search(clause) or sl:
                    wish_days.append(d)
            u.slot = u.slot or sl
    if wish_days and len(wish_days) < len(pos_days):
        pos_days = wish_days      # "match chal raha hai kya aaj? ... kal subah bhej dena": the day in the wish counts
    if pos_days:
        # "I was home yesterday ... come today evening": a past day in a story is not the day they want
        future = [d for d in pos_days if d.offset is None or d.offset >= 0] or pos_days
        # "friday? no wait, wednesday works": after a correction the later day is the one they mean
        u.day = future[-1] if CORRECTION_RE.search(t) else future[0]
    if not u.day and _has(t, ANY_DAY_PATTERNS):
        u.intents.append("any_day")
    for d, sl in neg_pairs:
        # "kal subah nahi, shaam ko": the negation is about the time; tomorrow still stands.
        if d and sl and u.slot and not u.day:
            u.day = d
            d = None
        elif d and sl and u.day and not u.slot:
            sl = None
        u.not_day = u.not_day or d
        u.not_slot = u.not_slot or sl
    if _has(t, FAR_FUTURE_PATTERNS):
        u.intents.append("far_date")
    if u.day or u.slot or u.after_day or "any_day" in u.intents:
        u.intents.append("schedule")
    if u.not_day or u.not_slot:
        u.intents.append("reject_time")
    if looks_like_address(t) or re.search(PIN_LABEL, t, re.I):
        u.address = parse_address(t)
        u.intents.append("address")
        if u.day:
            rest = t
            for part in (u.address.line1, u.address.landmark):
                if part:
                    rest = rest.replace(part, " ")
            rest = re.sub(r"\b(?:near|opp(?:osite)?|behind)\s+[A-Z][\w ]{0,30}", " ", rest)
            if not extract_day(rest):
                u.day = None             # "12B, Friday Market Lane, near Sunday Bazaar": street names, not a day
                if not u.slot and not u.after_day and "any_day" not in u.intents:
                    u.intents = [i for i in u.intents if i != "schedule"]
    elif (re.search(r"(?<![\d/:-])\d{4,7}(?![\d/:-])", t) or re.search(r"(?<!\d)\d{3}\s\d{3}(?!\d)", t)) and len(t) < 60:
        pin, bad = extract_pincode(t)
        if not pin and not bad:
            m = re.search(r"(?<![\d/:-])(\d{4,7})(?![\d/:-])", t)
            bad = m.group(1) if m else None
        u.address = AddressParse(pincode=pin, bad_pincode=bad)
        u.intents.append("pincode_only")
    if SAME_ADDR_RE.search(t):
        u.intents.append("same_address")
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
    if OTHER_DAY_RE.search(t) and not u.day:
        u.intents.append("other_day")
    if PAY_CASH_RE.search(t):
        # "no, I'll pay cash, tomorrow evening": the "no" is about paying online, not about the parcel
        u.intents = [i for i in u.intents if i not in ("prepaid", "dont_want", "no", "unknown")]
        u.intents += ["pay_cash", "want_it"]
    if NEIGHBOUR_RE.search(t) and not (u.address and u.address.pincode):
        # "give it to my neighbour at 210": a handover note, not a new address
        u.intents = [i for i in u.intents if i not in ("address", "unknown")]
        u.address = None
        u.intents.append("neighbour")
    if YES_BUT_RE.search(t):
        u.intents = [i for i in u.intents if i != "yes"]
        u.intents.append("yes_but")
        if OTHER_PLACE_RE.search(t) and not u.has("address"):
            u.intents.append("other_place")
    if "discount" in u.intents and "human" in u.intents and AGENT_CLAIM_RE.search(t):
        u.intents = [i for i in u.intents if i != "human"]   # "your agent promised 10% off" is a discount ask
    if "abuse" in u.intents:
        u.intents = [i for i in u.intents if i not in ("want_it",)] if re.search(
            r"(?:दोबारा|फिर से|dobara|dubara|phir se|fir se)\s*(?:\S+\s+)?(?:मत|mat|na|nahi)", t, re.I) else u.intents
    if THANKS_RE.search(t) or _all_closing_words(t):
        u.intents.append("thanks")
    if KEEP_AS_IS_RE.search(t) and not u.day and not u.slot:
        u.intents = [i for i in u.intents if i not in ("dont_want", "unknown")] + ["keep_as_is"]
    if FLOOR_RE.search(t) and not u.has("address"):
        u.intents.append("floor")
        u.floor = FLOOR_RE.search(t).group(0)
    lmv = landmark_value(t)
    if lmv:
        u.intents.append("landmark_value")    # "landmark galat hai. landmark Hanuman Mandir hai": a new landmark
        u.landmark = lmv
    elif LANDMARK_WORD_RE.search(t) and LANDMARK_NEG_RE.search(t) and not re.search(r"\d{6}", t) and len(t.split()) <= 8:
        u.intents.append("_nolm")
    if NO_LANDMARK_RE.search(t) or "_nolm" in u.intents:
        u.intents = [i for i in u.intents if i != "_nolm"]
        # "no landmark" / "koi landmark nahi": an answer about the landmark, not a "no" to the delivery
        u.intents = [i for i in u.intents if i not in ("no", "dont_want", "unknown", "reject_time")]
        u.intents.append("no_landmark")
        if u.address and u.address.landmark and NO_LANDMARK_RE.search(u.address.landmark):
            u.address.landmark = None
    if not u.intents:
        u.intents.append("unknown")
    return u
