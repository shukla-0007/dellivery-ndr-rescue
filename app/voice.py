"""Voice channel: a keypad phone menu (IVR) that drives the same agent, guardrails and TMS writes as chat.

How it fits:
- Each call turn maps a key press (or, if VOICE_SPEECH is on, a spoken phrase) to text the agent already
  understands ("yes", "evening", "24 Dec", "STOP"), runs it through orchestrator.handle_customer_message,
  and speaks the agent's reply back. So confirm-before-write, the double-booking preflight, opt-out and
  the no-promise filter all apply to calls with no extra code.
- The menu is rendered as Twilio TwiML (<Say>/<Gather>/<Hangup>) for real calls, or as JSON for the
  free in-browser call simulator at /voice-sim/{conversation_id}.
- Keypad-only by default: no audio of the customer leaves our server except through the phone carrier,
  so addresses and numbers never reach a third-party speech AI (client legal rule). Address changes are
  sent back to WhatsApp or the desk instead of being read out on the phone.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from xml.sax.saxutils import escape, quoteattr

import httpx

from .agent import dates as D
from .agent.templates import human_date
from .config import settings

log = logging.getLogger("voice")

# Voices that read each of our languages well. Polly.Aditi is a bilingual en-IN/hi-IN voice, so it also reads
# romanised Hinglish naturally. Both are standard Twilio <Say> voices.
SAY = {
    "en": ("en-IN", "Polly.Aditi"),
    "hinglish": ("hi-IN", "Polly.Aditi"),
    "hi": ("hi-IN", "Polly.Aditi"),
    "ta": ("ta-IN", "Google.ta-IN-Standard-A"),
}
BROWSER_LANG = {"en": "en-IN", "hinglish": "en-IN", "hi": "hi-IN", "ta": "ta-IN"}
DONE_STAGES = ("done", "opted_out", "closed", "handoff")

V = {
    "intro": {
        "en": "Hello {name}, this is {brand} delivery support. We tried to deliver your {item} but could not reach you.",
        "hinglish": "Namaste {name}, main {brand} delivery support se bol rahi hoon. Hum aapka {item} deliver karne aaye the, par aap se baat nahi ho payi.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से बोल रही हूँ। हम आपका {item} देने आए थे, पर आपसे बात नहीं हो पाई।",
        "ta": "வணக்கம் {name}, இது {brand} டெலிவரி உதவி மையம். உங்கள் {item} டெலிவரி செய்ய வந்தோம், ஆனால் உங்களை தொடர்பு கொள்ள முடியவில்லை.",
    },
    # the reason the parcel was not delivered, said truthfully per NDR reason
    "intro_ADDRESS_ISSUE": {
        "en": "Hello {name}, this is {brand} delivery support. Our courier could not find your address for your {item}.",
        "hinglish": "Namaste {name}, main {brand} delivery support se bol rahi hoon. Courier ko aapke {item} ke liye aapka address nahi mila.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से बोल रही हूँ। कूरियर को आपके {item} के लिए आपका पता नहीं मिला।",
        "ta": "வணக்கம் {name}, இது {brand} டெலிவரி உதவி மையம். உங்கள் {item} க்கு உங்கள் முகவரியை கூரியரால் கண்டுபிடிக்க முடியவில்லை.",
    },
    "intro_CUSTOMER_REFUSED": {
        "en": "Hello {name}, this is {brand} delivery support. Our courier marked your {item} as refused, and we want to check that with you.",
        "hinglish": "Namaste {name}, main {brand} delivery support se bol rahi hoon. Courier ne aapka {item} refused mark kiya hai, hum aapse confirm karna chahte hain.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से बोल रही हूँ। कूरियर ने आपका {item} लेने से मना किया हुआ दर्ज किया है, हम आपसे पुष्टि करना चाहते हैं।",
        "ta": "வணக்கம் {name}, இது {brand} டெலிவரி உதவி மையம். உங்கள் {item} மறுக்கப்பட்டதாக கூரியர் குறித்துள்ளார், அதை உங்களிடம் உறுதிப்படுத்த விரும்புகிறோம்.",
    },
    "intro_COD_NOT_READY": {
        "en": "Hello {name}, this is {brand} delivery support. Our courier could not collect the cash payment for your {item}.",
        "hinglish": "Namaste {name}, main {brand} delivery support se bol rahi hoon. Courier aapke {item} ka cash payment nahi le paya.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से बोल रही हूँ। कूरियर आपके {item} का नकद भुगतान नहीं ले पाया।",
        "ta": "வணக்கம் {name}, இது {brand} டெலிவரி உதவி மையம். உங்கள் {item} க்கான பணத்தை கூரியரால் பெற முடியவில்லை.",
    },
    "intro_FUTURE_DELIVERY_REQUESTED": {
        "en": "Hello {name}, this is {brand} delivery support. You asked for your {item} to come later, so let's pick a day.",
        "hinglish": "Namaste {name}, main {brand} delivery support se bol rahi hoon. Aapne apna {item} baad mein mangwaya tha, chaliye din chun lete hain.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से बोल रही हूँ। आपने अपना {item} बाद में मंगवाया था, चलिए दिन चुन लेते हैं।",
        "ta": "வணக்கம் {name}, இது {brand} டெலிவரி உதவி மையம். உங்கள் {item} ஐ பிறகு கொண்டு வரச் சொன்னீர்கள், ஒரு நாளை தேர்வு செய்வோம்.",
    },
    "menu_open": {
        "en": "To get it delivered again, press 1. If you don't want it, press 2. To talk to our team, press 9. To stop all messages and calls, press 8.",
        "hinglish": "Dobara delivery ke liye 1 dabayein. Agar nahi chahiye, to 2 dabayein. Team se baat ke liye 9. Saare messages aur calls band karne ke liye 8.",
        "hi": "दोबारा डिलीवरी के लिए 1 दबाएँ। अगर नहीं चाहिए, तो 2 दबाएँ। टीम से बात के लिए 9। सारे संदेश और कॉल बंद करने के लिए 8।",
        "ta": "மீண்டும் டெலிவரிக்கு 1 அழுத்தவும். வேண்டாம் என்றால் 2. எங்கள் குழுவிடம் பேச 9. எல்லா செய்திகளையும் அழைப்புகளையும் நிறுத்த 8.",
    },
    "menu_pay": {
        "en": "To pay online instead of cash, press 3.",
        "hinglish": "Cash ki jagah online pay karne ke liye 3 dabayein.",
        "hi": "नकद की जगह ऑनलाइन भुगतान के लिए 3 दबाएँ।",
        "ta": "பணத்துக்கு பதிலாக ஆன்லைனில் செலுத்த 3 அழுத்தவும்.",
    },
    "menu_day": {
        "en": "Choose a day. {options}",
        "hinglish": "Din chuniye. {options}",
        "hi": "दिन चुनिए। {options}",
        "ta": "நாளைத் தேர்ந்தெடுக்கவும். {options}",
    },
    "day_option": {"en": "For {day}, press {n}.", "hinglish": "{day} ke liye {n} dabayein.",
                   "hi": "{day} के लिए {n} दबाएँ।", "ta": "{day} க்கு {n} அழுத்தவும்."},
    "menu_slot": {
        "en": "For morning press 1, afternoon press 2, evening press 3.",
        "hinglish": "Subah ke liye 1, dopahar ke liye 2, shaam ke liye 3 dabayein.",
        "hi": "सुबह के लिए 1, दोपहर के लिए 2, शाम के लिए 3 दबाएँ।",
        "ta": "காலைக்கு 1, மதியத்துக்கு 2, மாலைக்கு 3 அழுத்தவும்.",
    },
    "menu_confirm": {
        "en": "To confirm, press 1. To change it, press 2.",
        "hinglish": "Confirm karne ke liye 1, badalne ke liye 2 dabayein.",
        "hi": "पक्का करने के लिए 1, बदलने के लिए 2 दबाएँ।",
        "ta": "உறுதிப்படுத்த 1, மாற்ற 2 அழுத்தவும்.",
    },
    "menu_far": {
        "en": "Press the number of the option you want.",
        "hinglish": "Jo option chahiye, uska number dabayein.",
        "hi": "जो विकल्प चाहिए, उसका नंबर दबाएँ।",
        "ta": "உங்களுக்கு வேண்டிய வழியின் எண்ணை அழுத்தவும்.",
    },
    "address_on_chat": {
        "en": "For an address change, please reply on WhatsApp with the full address and pincode, or press 9 for our team.",
        "hinglish": "Address badalne ke liye WhatsApp par poora address aur pincode bhejein, ya team ke liye 9 dabayein.",
        "hi": "पता बदलने के लिए व्हाट्सऐप पर पूरा पता और पिनकोड भेजें, या टीम के लिए 9 दबाएँ।",
        "ta": "முகவரி மாற்ற, வாட்ஸ்அப்பில் முழு முகவரியும் பின்கோடும் அனுப்புங்கள், அல்லது குழுவுக்கு 9 அழுத்தவும்.",
    },
    "already_booked": {
        "en": "Your delivery is already booked for {date}, {slot}. Nothing more is needed from you.",
        "hinglish": "Aapki delivery {date}, {slot} ke liye pehle se book hai. Aapko aur kuch karne ki zaroorat nahi.",
        "hi": "आपकी डिलीवरी {date}, {slot} के लिए पहले से बुक है। आपको और कुछ करने की ज़रूरत नहीं।",
        "ta": "உங்கள் டெலிவரி {date}, {slot} க்கு ஏற்கனவே பதிவு செய்யப்பட்டுள்ளது. நீங்கள் வேறு எதுவும் செய்ய வேண்டியதில்லை.",
    },
    "already_return": {
        "en": "Your return is already confirmed. You won't be charged.",
        "hinglish": "Aapka return pehle se confirm hai. Aapse koi paisa nahi liya jayega.",
        "hi": "आपका रिटर्न पहले से पक्का है। आपसे कोई पैसा नहीं लिया जाएगा।",
        "ta": "உங்கள் திருப்பி அனுப்புதல் ஏற்கனவே உறுதி செய்யப்பட்டது. கட்டணம் இல்லை.",
    },
    "already_address": {
        "en": "Your new address is already saved for the next delivery.",
        "hinglish": "Aapka naya address agli delivery ke liye save ho chuka hai.",
        "hi": "आपका नया पता अगली डिलीवरी के लिए सेव हो चुका है।",
        "ta": "உங்கள் புதிய முகவரி அடுத்த டெலிவரிக்காக ஏற்கனவே சேமிக்கப்பட்டுள்ளது.",
    },
    "already_prepaid": {
        "en": "Your order is already switched to online payment.",
        "hinglish": "Aapka order pehle se online payment par hai.",
        "hi": "आपका ऑर्डर पहले से ऑनलाइन भुगतान पर है।",
        "ta": "உங்கள் ஆர்டர் ஏற்கனவே ஆன்லைன் கட்டணத்துக்கு மாற்றப்பட்டுள்ளது.",
    },
    "already_desk": {
        "en": "Our team is already handling your delivery and will contact you soon. You can also call {ops}.",
        "hinglish": "Hamari team aapki delivery dekh rahi hai aur jald sampark karegi. Aap {ops} par call bhi kar sakte hain.",
        "hi": "हमारी टीम आपकी डिलीवरी देख रही है और जल्द संपर्क करेगी। आप {ops} पर कॉल भी कर सकते हैं।",
        "ta": "எங்கள் குழு உங்கள் டெலிவரியைக் கவனித்து வருகிறது, விரைவில் தொடர்பு கொள்வார்கள். {ops} க்கும் அழைக்கலாம்.",
    },
    "already_closed": {
        "en": "This request is already closed. For any help, call {ops}.",
        "hinglish": "Yeh request band ho chuki hai. Madad ke liye {ops} par call karein.",
        "hi": "यह अनुरोध बंद हो चुका है। मदद के लिए {ops} पर कॉल करें।",
        "ta": "இந்த கோரிக்கை ஏற்கனவே முடிந்துவிட்டது. உதவிக்கு {ops} அழைக்கவும்.",
    },
    "no_input": {
        "en": "Sorry, I didn't get that.",
        "hinglish": "Maaf kijiye, samajh nahi aaya.",
        "hi": "माफ़ कीजिए, समझ नहीं आया।",
        "ta": "மன்னிக்கவும், புரியவில்லை.",
    },
    "goodbye": {
        "en": "Thank you. You can also reply to us on WhatsApp. Goodbye.",
        "hinglish": "Dhanyavaad. Aap WhatsApp par bhi reply kar sakte hain. Namaste.",
        "hi": "धन्यवाद। आप व्हाट्सऐप पर भी जवाब दे सकते हैं। नमस्ते।",
        "ta": "நன்றி. வாட்ஸ்அப்பிலும் பதிலளிக்கலாம். வணக்கம்.",
    },
    "no_order": {
        "en": "Hello, we couldn't find a pending delivery for this number. Goodbye.",
        "hinglish": "Namaste, is number par koi pending delivery nahi mili. Dhanyavaad.",
        "hi": "नमस्ते, इस नंबर पर कोई बाकी डिलीवरी नहीं मिली। धन्यवाद।",
        "ta": "வணக்கம், இந்த எண்ணுக்கு நிலுவையில் உள்ள டெலிவரி இல்லை. நன்றி.",
    },
}


def vt(key: str, lang: str, **kw) -> str:
    entry = V[key]
    return entry.get(lang, entry["en"]).format(**kw)


@dataclass
class VoiceTurn:
    """One step of the call: what to say, and whether to wait for a key press."""
    lang: str
    say: list[str] = field(default_factory=list)
    gather: bool = True
    tries: int = 0
    options: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"lang": self.lang, "bcp47": BROWSER_LANG.get(self.lang, "en-IN"), "say": self.say,
                "gather": self.gather, "speech": settings.voice_speech, "tries": self.tries,
                "options": self.options if self.gather else []}


# ---------------------------------------------------------------------------
# Configuration and auth
# ---------------------------------------------------------------------------
def twilio_configured() -> bool:
    return bool(settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from)


def call_token(conv_id: str) -> str:
    """Per-conversation secret in the call URLs, so nobody can drive someone else's call menu."""
    secret = settings.twilio_auth_token or settings.ops_token or settings.tms_api_key or "dev"
    return hashlib.sha256(f"voice|{conv_id}|{secret}".encode()).hexdigest()[:20]


def twilio_signature_ok(url: str, params: dict, signature: str | None) -> bool:
    """Twilio's request signature: base64(HMAC-SHA1(auth_token, url + sorted key+value pairs))."""
    if not settings.twilio_auth_token:
        return True                         # simulator / local use: the per-call token still applies
    if not signature:
        return False
    data = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    mac = hmac.new(settings.twilio_auth_token.encode(), data.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(mac).decode(), signature)


# ---------------------------------------------------------------------------
# Menus: what the keypad means at each point of the conversation
# ---------------------------------------------------------------------------
def _day_options(now, state: dict | None = None) -> list[date]:
    excluded = set((state or {}).get("excluded_dates") or [])
    days = [d for d in D.allowed_dates(now) if d.isoformat() not in excluded
            and any(D.slot_open(d, x, now) for x in D.SLOTS)]
    return (days or D.allowed_dates(now))[:7]


LABELS = {
    "again": {"en": "Deliver again", "hinglish": "Dobara delivery", "hi": "दोबारा डिलीवरी", "ta": "மீண்டும் டெலிவரி"},
    "return": {"en": "Don't want it (return)", "hinglish": "Nahi chahiye (wapas)", "hi": "नहीं चाहिए (वापस)", "ta": "வேண்டாம் (திருப்பி அனுப்பு)"},
    "pay": {"en": "Pay online instead of cash", "hinglish": "Cash ki jagah online pay", "hi": "नकद की जगह ऑनलाइन भुगतान", "ta": "பணத்துக்கு பதில் ஆன்லைனில் செலுத்து"},
    "team": {"en": "Talk to our team", "hinglish": "Team se baat", "hi": "टीम से बात", "ta": "எங்கள் குழுவிடம் பேச"},
    "stop": {"en": "Stop all messages and calls", "hinglish": "Saare messages aur calls band", "hi": "सारे संदेश और कॉल बंद", "ta": "எல்லா செய்தி, அழைப்பும் நிறுத்து"},
    "confirm": {"en": "Confirm", "hinglish": "Confirm karein", "hi": "पक्का करें", "ta": "உறுதிப்படுத்து"},
    "change": {"en": "Change it", "hinglish": "Badlein", "hi": "बदलें", "ta": "மாற்று"},
    "someone": {"en": "Someone else at home receives it", "hinglish": "Ghar pe koi aur le lega", "hi": "घर पर कोई और ले लेगा", "ta": "வீட்டில் வேறு யாராவது வாங்குவார்கள்"},
    "address": {"en": "Deliver to another address", "hinglish": "Doosre address par bhejein", "hi": "दूसरे पते पर भेजें", "ta": "வேறு முகவரிக்கு அனுப்பு"},
    "far_return": {"en": "Return the order", "hinglish": "Order wapas bhej dein", "hi": "ऑर्डर वापस भेज दें", "ta": "ஆர்டரை திருப்பி அனுப்பு"},
}
OPT_LINE = {"en": "{label}: press {n}.", "hinglish": "{label}: {n} dabayein.", "hi": "{label}: {n} दबाएँ।", "ta": "{label}: {n} அழுத்தவும்."}


def _lbl(key: str, lang: str) -> str:
    return LABELS[key].get(lang, LABELS[key]["en"])


def menu_options(state: dict, lang: str, allowed: tuple[str, ...], now) -> tuple[str, list[dict]]:
    """What the menu says at this point of the conversation, and the same choices for the screen.
    Every spoken menu names each key, so it works on a real phone with no screen."""
    from .agent.templates import human_slot
    stage = state.get("stage")
    draft = state.get("draft") or {}
    always = [{"key": "9", "label": _lbl("team", lang)}, {"key": "8", "label": _lbl("stop", lang)}]

    def listed(opts: list[dict], intro: str = "") -> tuple[str, list[dict]]:
        said = " ".join(OPT_LINE.get(lang, OPT_LINE["en"]).format(label=o["label"], n=o["key"]) for o in opts)
        return (f"{intro} {said}".strip(), opts + [a for a in always if a["key"] not in {o["key"] for o in opts}])

    if stage == "confirm":
        return listed([{"key": "1", "label": _lbl("confirm", lang)}, {"key": "2", "label": _lbl("change", lang)}])
    if state.get("asked") == "far_choice":
        names = {"someone": "someone", "address": "address", "return": "far_return", "team": "team"}
        opts = [{"key": str(i), "label": _lbl(names.get(c, "team"), lang)}
                for i, c in enumerate(state.get("far_choices") or ["someone", "return", "team"], 1)]
        return listed(opts)
    if state.get("focus") == "address":
        return vt("address_on_chat", lang), always
    if stage == "collect" and state.get("focus") == "reattempt":
        if draft.get("date") and not draft.get("slot"):
            return listed([{"key": str(i), "label": human_slot(sl, lang)}
                           for i, sl in enumerate(("morning", "afternoon", "evening"), 1)])
        if not draft.get("date"):
            return listed([{"key": str(i), "label": human_date(d, lang)} for i, d in enumerate(_day_options(now, state), 1)],
                          intro=vt("menu_day", lang, options="").strip())
    opts = [{"key": "1", "label": _lbl("again", lang)}, {"key": "2", "label": _lbl("return", lang)}]
    if "prepaid" in allowed and str(state.get("payment_mode") or "COD").upper() == "COD":
        opts.append({"key": "3", "label": _lbl("pay", lang)})
    return listed(opts + always)


def menu_for(state: dict, lang: str, allowed: tuple[str, ...], now) -> str:
    return menu_options(state, lang, allowed, now)[0]


def text_for_key(state: dict, digit: str, now) -> str | None:
    """Turns a key press into words the agent understands, given where the conversation is."""
    stage = state.get("stage")
    draft = state.get("draft") or {}
    if digit == "8":
        return "STOP"
    if digit == "9":
        return "I want to talk to a person"
    if stage == "confirm":
        if (state.get("pending") or {}).get("action") == "reattempt":
            return {"1": "yes", "2": "no, a different day or time"}.get(digit)
        return {"1": "yes", "2": "no, I want to change it"}.get(digit)
    if state.get("asked") == "far_choice":
        return digit if digit in "1234" else None
    if stage == "collect" and state.get("focus") == "reattempt":
        if draft.get("date") and not draft.get("slot"):
            return {"1": "morning", "2": "afternoon", "3": "evening"}.get(digit)
        if not draft.get("date"):
            days = _day_options(now, state)
            if digit.isdigit() and 1 <= int(digit) <= len(days):
                d = days[int(digit) - 1]
                return f"{d.day} {d.strftime('%b')}"
            return None
    return {"1": "please deliver it again", "2": "I don't want it, please return it",
            "3": "I want to pay online"}.get(digit)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render_twiml(turn: VoiceTurn, action_url: str) -> str:
    bcp, voice = SAY.get(turn.lang, SAY["en"])
    says = "".join(f"<Say language={quoteattr(bcp)} voice={quoteattr(voice)}>{escape(s)}</Say>" for s in turn.say if s)
    if not turn.gather:
        return f'<?xml version="1.0" encoding="UTF-8"?><Response>{says}<Hangup/></Response>'
    inputs = "dtmf speech" if settings.voice_speech else "dtmf"
    speech_attrs = f' language="{bcp}" speechTimeout="auto"' if settings.voice_speech else ""
    nxt = escape(action_url + ("&" if "?" in action_url else "?") + f"tries={turn.tries + 1}")
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Gather input="{inputs}" numDigits="1" timeout="7" action={quoteattr(action_url)} method="POST"{speech_attrs}>'
            f"{says}</Gather>"
            # nothing pressed: come back to the same handler with no digits, which re-asks once and then hangs up
            f'<Redirect method="POST">{nxt}</Redirect></Response>')


# ---------------------------------------------------------------------------
# Outbound calls (Twilio REST)
# ---------------------------------------------------------------------------
def e164(phone: str | None) -> str | None:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    return None


def place_call(conv_id: str, phone: str | None, http: httpx.Client | None = None) -> dict:
    """Starts a Twilio call whose menu is served by /api/voice/{conv_id}/twiml. Returns Twilio's answer."""
    to = settings.voice_test_to or e164(phone)
    if not to:
        raise ValueError("no callable phone number")
    base = settings.public_base_url.rstrip("/")
    if not base:
        raise ValueError("PUBLIC_BASE_URL is needed so Twilio can reach the call menu")
    tok = call_token(conv_id)
    data = {"To": to, "From": settings.twilio_from, "Method": "POST", "Timeout": "30",
            "Url": f"{base}/api/voice/{conv_id}/twiml?t={tok}",
            "StatusCallback": f"{base}/api/voice/{conv_id}/status?t={tok}", "StatusCallbackMethod": "POST"}
    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls.json"
    client = http or httpx.Client(timeout=15)
    r = client.post(url, data=data, auth=(settings.twilio_account_sid, settings.twilio_auth_token))
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"raw": r.text[:200]}
    if r.status_code >= 300:
        raise RuntimeError(f"Twilio {r.status_code}: {body.get('message') or body}")
    return {"sid": body.get("sid"), "status": body.get("status")}


# ---------------------------------------------------------------------------
# The call itself: one turn per key press, all through the chat agent
# ---------------------------------------------------------------------------
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_ANSWER_HINT = re.compile(r"\((?:yes/no|haan/nahi|हाँ/नहीं|ஆம்/இல்லை)\)", re.I)
_STOP_HINT = re.compile(r"\((?:[^()]*\bSTOP\b[^()]*)\)")


def spoken(text: str, menu_follows: bool) -> str:
    """A chat reply, made fit to be read aloud: no emoji or "(Yes/No)", and when a keypad menu follows,
    no closing question (the menu asks it)."""
    t = _STOP_HINT.sub("", _ANSWER_HINT.sub("", _EMOJI.sub("", text)))
    t = re.sub(r"https?://\S+", "", t)            # a payment link is sent by message; never read it aloud
    t = re.sub(r"[*_]", "", t).replace("\n", " ")
    if menu_follows:
        parts = re.split(r"(?<=[.!?।])\s+", t.strip())
        kept = [p for p in parts if not p.rstrip().endswith("?")]
        t = " ".join(kept) if kept else ""
    return re.sub(r"\s+", " ", t).strip()


def _load(conv_id: str):
    from .db import Conversation, session_scope
    with session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if conv is None:
            raise KeyError(conv_id)
        return dict(conv.state or {}), conv.status, dict(conv.ndr or {}), conv.brand


def _ctx(conv_id: str):
    from .orchestrator import brands
    state, status, ndr, brand_name = _load(conv_id)
    brand = brands.get(brand_name)
    lang = state.get("lang") or "en"
    state = {**state, "payment_mode": ndr.get("payment_mode")}
    return state, status, ndr, brand, lang


def _event(conv_id: str, type_: str, detail: dict | None = None) -> None:
    from .db import Conversation, session_scope
    from .orchestrator import add_event
    with session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if conv:
            add_event(s, conv, conv.awb, type_, detail or {})


def _lock_language(conv_id: str, on: bool) -> None:
    from .db import Conversation, session_scope
    with session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if conv:
            st = dict(conv.state or {})
            if on:
                st["lang_locked"] = True
            else:
                st.pop("lang_locked", None)
            conv.state = st


def _finished(state: dict, status: str) -> bool:
    return state.get("stage") in DONE_STAGES or status in ("opted_out", "resolved", "closed", "needs_ops", "human")


def why_finished(state: dict, status: str, lang: str, ops: str) -> str:
    from datetime import date as _date
    from .agent.templates import human_slot
    out = state.get("outcome") or {}
    act = out.get("action")
    if state.get("stage") == "done" or status == "resolved":
        if act == "reattempt" and out.get("date"):
            try:
                d = human_date(_date.fromisoformat(out["date"]), lang)
            except ValueError:
                d = out["date"]
            return vt("already_booked", lang, date=d, slot=human_slot(out.get("slot") or "any", lang) if out.get("slot") else "")
        if act == "rto":
            return vt("already_return", lang)
        if act == "address_update":
            return vt("already_address", lang)
        if act == "prepaid":
            return vt("already_prepaid", lang)
        if status == "resolved" and not act:
            return vt("already_desk", lang, ops=ops)
    if state.get("stage") == "closed" or status in ("closed", "closed_abuse"):
        return vt("already_closed", lang, ops=ops)
    return vt("already_desk", lang, ops=ops)        # with the desk: handoff, needs_ops or a person has taken over


def start_turn(conv_id: str, now=None) -> VoiceTurn:
    """The customer picked up: who we are, why we call, and the menu for where the chat stands."""
    from .agent.engine import _fmt_vars
    state, status, ndr, brand, lang = _ctx(conv_id)
    if status == "opted_out" or state.get("stage") == "opted_out":
        return VoiceTurn(lang=lang, say=[], gather=False)       # never speak to a customer who said STOP
    _event(conv_id, "VOICE_CALL_ANSWERED", {})
    v = _fmt_vars(ndr, brand, lang)
    reason = str(ndr.get("reason_code") or "").upper()
    key = f"intro_{reason}" if f"intro_{reason}" in V else "intro"
    intro = vt(key, lang, name=v.get("name", ""), brand=v.get("brand", ""), item=v.get("item", ""))
    if _finished(state, status):
        # nothing left to choose: say why, so the call never just ends without a reason
        return VoiceTurn(lang=lang, say=[intro, why_finished(state, status, lang, v.get("ops", "")), vt("goodbye", lang)],
                         gather=False)
    menu, opts = menu_options(state, lang, brand.allowed_actions, now or _now())
    return VoiceTurn(lang=lang, say=[intro, *_open_readback(state), menu], options=opts)


def _open_readback(state: dict) -> list[str]:
    """At a read-back, say WHAT pressing 1 confirms before the menu, never a bare "Confirm: press 1"."""
    if state.get("stage") == "confirm" and state.get("pending") and state.get("confirm_text"):
        return [spoken(state["confirm_text"], menu_follows=True)]
    return []


def key_turn(conv_id: str, digit: str | None, tries: int = 0, now=None) -> VoiceTurn:
    """A key press: map it to words, let the agent handle them exactly like a chat message, speak the answer."""
    from .orchestrator import handle_customer_message
    state, status, ndr, brand, lang = _ctx(conv_id)
    if status == "opted_out" or state.get("stage") == "opted_out":
        return VoiceTurn(lang=lang, say=[], gather=False)
    if _finished(state, status):
        # e.g. the desk took over while the call was open: say so, don't just hang up
        from .agent.engine import _fmt_vars
        ops = _fmt_vars(ndr, brand, lang).get("ops", "")
        return VoiceTurn(lang=lang, say=[why_finished(state, status, lang, ops), vt("goodbye", lang)], gather=False)
    now = now or _now()
    text = text_for_key(state, (digit or "").strip()[:1], now) if digit else None
    if not text:
        if tries >= 2:
            return VoiceTurn(lang=lang, say=[vt("goodbye", lang)], gather=False)
        menu, opts = menu_options(state, lang, brand.allowed_actions, now)
        return VoiceTurn(lang=lang, say=[vt("no_input", lang), *_open_readback(state), menu], tries=tries + 1, options=opts)
    _event(conv_id, "VOICE_KEY", {"digit": digit, "as": text})
    _lock_language(conv_id, True)
    try:
        replies = handle_customer_message(conv_id, text)
    finally:
        _lock_language(conv_id, False)
    state, status, ndr, brand, lang = _ctx(conv_id)
    if _finished(state, status):
        says = [spoken(r, menu_follows=False) for r in replies]
        if state.get("stage") != "opted_out":
            says.append(vt("goodbye", lang))
        _event(conv_id, "VOICE_CALL_ENDED", {"stage": state.get("stage")})
        return VoiceTurn(lang=lang, say=[x for x in says if x], gather=False)
    says = [spoken(r, menu_follows=True) for r in replies]
    menu, opts = menu_options(state, lang, brand.allowed_actions, now)
    says.append(menu)
    return VoiceTurn(lang=lang, say=[x for x in says if x], options=opts)


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


def call_url(conv_id: str) -> str:
    return f"/voice/{conv_id}?t={call_token(conv_id)}"


def start_call(conv_id: str, phone: str | None = None, reason: str = "no reply after the reminder") -> dict:
    """Rings the customer: a real Twilio call when it is configured, otherwise the free browser call page."""
    if twilio_configured() and settings.public_base_url:
        try:
            res = place_call(conv_id, phone)
            _event(conv_id, "VOICE_CALL_STARTED", {"via": "twilio", "reason": reason, "status": res.get("status")})
            return {"via": "twilio", **res, "call_url": call_url(conv_id)}
        except Exception as exc:  # noqa: BLE001 - a failed call must never break the reminder loop
            log.warning("twilio call failed: %s", exc)
            _event(conv_id, "VOICE_CALL_FAILED", {"error": str(exc)[:200]})
    _event(conv_id, "VOICE_CALL_STARTED", {"via": "browser", "reason": reason})
    return {"via": "browser", "call_url": call_url(conv_id)}
