"""Every customer-facing message, in English, Hinglish (Roman script), Hindi (Devanagari) and Tamil script.

Templates are the default voice of the agent: deterministic, reviewed, and free. Brand tone
(config/brands.yaml) only changes the greeting and sign-off.
"""
from __future__ import annotations

from datetime import date

LANGS = ("en", "hinglish", "hi", "ta")

WEEKDAY_NAMES = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hinglish": ["Somvar", "Mangalvar", "Budhvar", "Guruvar", "Shukravar", "Shanivar", "Ravivar"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SLOT_NAMES = {
    "en": {"morning": "morning (9am-12pm)", "afternoon": "afternoon (12pm-4pm)", "evening": "evening (4pm-8pm)"},
    "hinglish": {"morning": "subah (9-12 baje)", "afternoon": "dopahar (12-4 baje)", "evening": "shaam (4-8 baje)"},
    "hi": {"morning": "सुबह (9-12 बजे)", "afternoon": "दोपहर (12-4 बजे)", "evening": "शाम (4-8 बजे)"},
    "ta": {"morning": "காலை (9-12 மணி)", "afternoon": "மதியம் (12-4 மணி)", "evening": "மாலை (4-8 மணி)"},
}


def human_date(d: date, lang: str) -> str:
    wd = WEEKDAY_NAMES.get(lang, WEEKDAY_NAMES["en"])[d.weekday()]
    return f"{wd}, {d.day} {MONTH_NAMES[d.month - 1]}"


def human_slot(slot: str, lang: str) -> str:
    return SLOT_NAMES.get(lang, SLOT_NAMES["en"]).get(slot, slot)


T: dict[str, dict[str, str]] = {
    # ---------------- openings, one per failure reason ----------------
    "open_CUSTOMER_NOT_REACHABLE": {
        "en": "Hi {name}, this is {brand} delivery support. Our courier tried to deliver your {item} (COD ₹{amount}) but couldn't reach you. Would you still like it? Tell me a day ({first_day} to {last_day}) and a time: morning, afternoon or evening.",
        "hinglish": "Namaste {name}, main {brand} delivery support se bol raha hoon. Courier aapka {item} (COD ₹{amount}) deliver karne aaya tha par aapse baat nahi ho payi. Kya aapko abhi bhi chahiye? Din batayein ({first_day} se {last_day} tak) aur time: subah, dopahar ya shaam.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से बात कर रहा हूँ। कूरियर आपका {item} (COD ₹{amount}) देने आया था, पर आपसे संपर्क नहीं हो पाया। क्या आपको अभी भी चाहिए? दिन बताइए ({first_day} से {last_day} तक) और समय: सुबह, दोपहर या शाम।",
        "ta": "வணக்கம் {name}, நான் {brand} டெலிவரி உதவி மையத்திலிருந்து பேசுகிறேன். உங்கள் {item} (COD ₹{amount}) டெலிவரி செய்ய கூரியர் வந்தார், ஆனால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. இன்னும் வேண்டுமா? ஒரு நாள் ({first_day} முதல் {last_day} வரை) மற்றும் நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை.",
    },
    "open_FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi {name}, this is {brand} delivery support. You asked the courier to come later for your {item} (COD ₹{amount}). Which day suits you ({first_day} to {last_day}, no Sundays), and morning, afternoon or evening?",
        "hinglish": "Namaste {name}, main {brand} delivery support se hoon. Aapne courier ko apna {item} (COD ₹{amount}) baad mein laane ko kaha tha. Kaunsa din theek rahega ({first_day} se {last_day} tak, Ravivar nahi) aur subah, dopahar ya shaam?",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से हूँ। आपने कूरियर से अपना {item} (COD ₹{amount}) बाद में लाने को कहा था। कौन सा दिन ठीक रहेगा ({first_day} से {last_day} तक, रविवार नहीं) और सुबह, दोपहर या शाम?",
        "ta": "வணக்கம் {name}, நான் {brand} டெலிவரி உதவி மையத்திலிருந்து பேசுகிறேன். உங்கள் {item} (COD ₹{amount}) பின்னர் கொண்டு வரச் சொன்னீர்கள். எந்த நாள் வசதி ({first_day} முதல் {last_day} வரை, ஞாயிறு இல்லை), காலை, மதியம் அல்லது மாலை?",
    },
    "open_ADDRESS_ISSUE": {
        "en": "Hi {name}, this is {brand} delivery support. Our courier couldn't find your address for your {item} (COD ₹{amount}). Please send the full address with house/flat number, a nearby landmark and the 6-digit pincode.",
        "hinglish": "Namaste {name}, main {brand} delivery support se hoon. Courier ko aapka {item} (COD ₹{amount}) ke liye address nahi mila. Please poora address bhejein: ghar/flat number, paas ka landmark aur 6 digit pincode.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से हूँ। कूरियर को आपके {item} (COD ₹{amount}) के लिए पता नहीं मिला। कृपया पूरा पता भेजें: मकान/फ्लैट नंबर, पास का लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": "வணக்கம் {name}, நான் {brand} டெலிவரி உதவி மையத்திலிருந்து பேசுகிறேன். உங்கள் {item} (COD ₹{amount}) டெலிவரிக்கு கூரியரால் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீடு/பிளாட் எண், அருகிலுள்ள அடையாளம் (landmark) மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "open_CUSTOMER_REFUSED": {
        "en": "Hi {name}, this is {brand} delivery support. Our courier noted that your {item} (COD ₹{amount}) was refused at the door. Could you tell me what happened? If you still want it, I can arrange another delivery; if not, we will return it.",
        "hinglish": "Namaste {name}, main {brand} delivery support se hoon. Courier ne bataya ki aapka {item} (COD ₹{amount}) door par refuse hua. Kya hua tha, batayenge? Agar abhi bhi chahiye to main dobara delivery set kar sakta hoon, nahi to hum wapas bhej denge.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से हूँ। कूरियर के अनुसार आपका {item} (COD ₹{amount}) दरवाज़े पर लेने से मना किया गया। क्या हुआ था, बताएँगे? अगर अभी भी चाहिए तो मैं दोबारा डिलीवरी करवा सकता हूँ, नहीं तो हम इसे वापस भेज देंगे।",
        "ta": "வணக்கம் {name}, நான் {brand} டெலிவரி உதவி மையத்திலிருந்து பேசுகிறேன். உங்கள் {item} (COD ₹{amount}) வாசலில் மறுக்கப்பட்டதாக கூரியர் குறிப்பிட்டுள்ளார். என்ன நடந்தது என்று சொல்ல முடியுமா? இன்னும் வேண்டுமென்றால் மீண்டும் டெலிவரி ஏற்பாடு செய்கிறேன்; இல்லையென்றால் திருப்பி அனுப்புவோம்.",
    },
    "open_COD_NOT_READY": {
        "en": "Hi {name}, this is {brand} delivery support. Our courier came with your {item} but the cash (₹{amount}) wasn't ready. No problem: you can pay online and I'll switch the order to prepaid (you'll get a payment link), or pick a day for the courier to come again with cash.",
        "hinglish": "Namaste {name}, main {brand} delivery support se hoon. Courier aapka {item} laaya tha par cash (₹{amount}) ready nahi tha. Koi baat nahi: aap online pay kar sakte hain, main order prepaid kar dunga (payment link aayega), ya courier ke dobara aane ka din bata dijiye.",
        "hi": "नमस्ते {name}, मैं {brand} डिलीवरी सपोर्ट से हूँ। कूरियर आपका {item} लाया था पर नकद (₹{amount}) तैयार नहीं था। कोई बात नहीं: आप ऑनलाइन भुगतान कर सकते हैं, मैं ऑर्डर प्रीपेड कर दूँगा (भुगतान लिंक मिलेगा), या कूरियर के दोबारा आने का दिन बता दीजिए।",
        "ta": "வணக்கம் {name}, நான் {brand} டெலிவரி உதவி மையத்திலிருந்து பேசுகிறேன். கூரியர் உங்கள் {item} கொண்டு வந்தார், ஆனால் பணம் (₹{amount}) தயாராக இல்லை. பரவாயில்லை: ஆன்லைனில் செலுத்தலாம், ஆர்டரை ப்ரீபெய்டாக மாற்றுகிறேன் (பணம் செலுத்தும் இணைப்பு வரும்), அல்லது கூரியர் மீண்டும் வர ஒரு நாளைச் சொல்லுங்கள்.",
    },
    "stop_hint": {
        "en": "(Reply STOP to stop these messages.)",
        "hinglish": "(Messages band karne ke liye STOP likhein.)",
        "hi": "(संदेश बंद करने के लिए STOP लिखें।)",
        "ta": "(இந்த செய்திகளை நிறுத்த STOP என்று அனுப்புங்கள்.)",
    },
    # ---------------- re-attempt ----------------
    "ask_day": {
        "en": "Sure. Which day works for you: {options}?",
        "hinglish": "Zaroor. Kaunsa din theek rahega: {options}?",
        "hi": "ज़रूर। कौन सा दिन ठीक रहेगा: {options}?",
        "ta": "சரி. எந்த நாள் வசதி: {options}?",
    },
    "slot_over": {
        "en": "Sorry, today's {slot} slot is too late for the courier now. Today we can still do: {options}. Or tell me another day.",
        "hinglish": "Maaf kijiye, aaj ka {slot} slot ab courier ke liye late hai. Aaj abhi bhi ho sakta hai: {options}. Ya koi aur din bataiye.",
        "hi": "माफ़ कीजिए, आज का {slot} स्लॉट अब कूरियर के लिए देर हो चुका है। आज अभी भी हो सकता है: {options}। या कोई और दिन बताइए।",
        "ta": "மன்னிக்கவும், இன்றைய {slot} நேரம் கூரியருக்கு இப்போது தாமதம். இன்று இன்னும் முடியும்: {options}. அல்லது வேறு நாள் சொல்லுங்கள்.",
    },
    "today_over": {
        "en": "Sorry, it's too late for a delivery today. Which day works for you: {options}?",
        "hinglish": "Maaf kijiye, aaj delivery ke liye der ho chuki hai. Kaunsa din theek rahega: {options}?",
        "hi": "माफ़ कीजिए, आज डिलीवरी के लिए देर हो चुकी है। कौन सा दिन ठीक रहेगा: {options}?",
        "ta": "மன்னிக்கவும், இன்று டெலிவரிக்கு நேரம் ஆகிவிட்டது. எந்த நாள் வசதி: {options}?",
    },
    "ask_day_other": {
        "en": "No problem. Which other day works for you: {options}?",
        "hinglish": "Koi baat nahi. Kaunsa doosra din theek rahega: {options}?",
        "hi": "कोई बात नहीं। कौन सा दूसरा दिन ठीक रहेगा: {options}?",
        "ta": "பரவாயில்லை. வேறு எந்த நாள் வசதி: {options}?",
    },
    "ask_slot_other": {
        "en": "No problem. Which time works instead on {date}: {options}?",
        "hinglish": "Koi baat nahi. {date} ko kaunsa time theek rahega: {options}?",
        "hi": "कोई बात नहीं। {date} को कौन सा समय ठीक रहेगा: {options}?",
        "ta": "பரவாயில்லை. {date} அன்று எந்த நேரம் வசதி: {options}?",
    },
    "ask_slot": {
        "en": "Got it, {date}. Which time suits you: morning, afternoon or evening?",
        "hinglish": "Theek hai, {date}. Kaunsa time: subah, dopahar ya shaam?",
        "hi": "ठीक है, {date}। कौन सा समय: सुबह, दोपहर या शाम?",
        "ta": "சரி, {date}. எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
    },
    "confirm_reattempt": {
        "en": "Just to confirm: we will deliver your {item} on {date}, {slot}, to {address}. Is that correct? (Yes/No)",
        "hinglish": "Confirm kar dijiye: aapka {item} {date} ko {slot} mein {address} par deliver hoga. Sahi hai? (Haan/Nahi)",
        "hi": "पुष्टि कर दीजिए: आपका {item} {date} को {slot} में {address} पर डिलीवर होगा। क्या यह सही है? (हाँ/नहीं)",
        "ta": "உறுதிப்படுத்துகிறேன்: உங்கள் {item} {date} அன்று {slot} நேரத்தில் {address} முகவரிக்கு டெலிவரி செய்யப்படும். சரியா? (ஆம்/இல்லை)",
    },
    "done_reattempt": {
        "en": "Done. Your delivery is booked for {date}, {slot}. Please keep ₹{amount} ready for the courier. Thank you!",
        "hinglish": "Ho gaya. Aapki delivery {date}, {slot} ke liye book ho gayi hai. Courier ke liye ₹{amount} ready rakhiye. Dhanyavaad!",
        "hi": "हो गया। आपकी डिलीवरी {date}, {slot} के लिए बुक हो गई है। कृपया कूरियर के लिए ₹{amount} तैयार रखें। धन्यवाद!",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {date}, {slot} நேரத்திற்கு பதிவு செய்யப்பட்டது. கூரியருக்கு ₹{amount} தயாராக வைத்திருங்கள். நன்றி!",
    },
    "done_reattempt_prepaid": {
        "en": "Done. Your delivery is booked for {date}, {slot}. Thank you!",
        "hinglish": "Ho gaya. Aapki delivery {date}, {slot} ke liye book ho gayi hai. Dhanyavaad!",
        "hi": "हो गया। आपकी डिलीवरी {date}, {slot} के लिए बुक हो गई है। धन्यवाद!",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {date}, {slot} நேரத்திற்கு பதிவு செய்யப்பட்டது. நன்றி!",
    },
    "date_sunday": {
        "en": "Sorry, we don't deliver on Sundays. The nearest day is {date}. Shall I book {date}, {slot}?",
        "hinglish": "Maaf kijiye, Ravivar ko delivery nahi hoti. Sabse paas ka din {date} hai. Kya {date}, {slot} book kar doon?",
        "hi": "माफ़ कीजिए, रविवार को डिलीवरी नहीं होती। सबसे नज़दीकी दिन {date} है। क्या {date}, {slot} बुक कर दूँ?",
        "ta": "மன்னிக்கவும், ஞாயிறு அன்று டெலிவரி இல்லை. அருகிலுள்ள நாள் {date}. {date}, {slot} பதிவு செய்யட்டுமா?",
    },
    "date_sunday_noslot": {
        "en": "Sorry, we don't deliver on Sundays. The nearest day is {date}. Would {date} work, and morning, afternoon or evening?",
        "hinglish": "Maaf kijiye, Ravivar ko delivery nahi hoti. Sabse paas ka din {date} hai. Kya {date} chalega, aur subah, dopahar ya shaam?",
        "hi": "माफ़ कीजिए, रविवार को डिलीवरी नहीं होती। सबसे नज़दीकी दिन {date} है। क्या {date} चलेगा, और सुबह, दोपहर या शाम?",
        "ta": "மன்னிக்கவும், ஞாயிறு அன்று டெலிவரி இல்லை. அருகிலுள்ள நாள் {date}. {date} சரியா, காலை, மதியம் அல்லது மாலை?",
    },
    "date_too_far": {
        "en": "Sorry, we can only re-attempt up to {date} (3 days ahead). Please choose one of: {options}.",
        "hinglish": "Maaf kijiye, hum sirf {date} tak (3 din aage tak) dobara aa sakte hain. Inme se chuniye: {options}.",
        "hi": "माफ़ कीजिए, हम केवल {date} तक (3 दिन आगे तक) दोबारा आ सकते हैं। इनमें से चुनिए: {options}।",
        "ta": "மன்னிக்கவும், {date} வரை (3 நாட்கள் வரை) மட்டுமே மீண்டும் வர முடியும். இவற்றில் ஒன்றைத் தேர்வு செய்யுங்கள்: {options}.",
    },
    "date_far": {
        "en": "I understand you're not available until later. We can only re-attempt up to {date} (3 days ahead), so we can't hold it that long. Here's what we can do:\n{choices}\nWhich works for you?",
        "hinglish": "Samajh gaya, aap abhi uplabdh nahi hain. Hum sirf {date} tak (3 din aage tak) dobara aa sakte hain, isse zyada parcel rok nahi sakte. Yeh ho sakta hai:\n{choices}\nAapke liye kya theek rahega?",
        "hi": "समझ गया, आप अभी उपलब्ध नहीं हैं। हम केवल {date} तक (3 दिन आगे तक) दोबारा आ सकते हैं, इससे ज़्यादा पार्सल रोक नहीं सकते। यह हो सकता है:\n{choices}\nआपके लिए क्या ठीक रहेगा?",
        "ta": "புரிகிறது, நீங்கள் இப்போது இல்லை. {date} வரை (3 நாட்கள் வரை) மட்டுமே மீண்டும் வர முடியும், அதற்கு மேல் பார்சலை வைத்திருக்க முடியாது. நாங்கள் செய்யக்கூடியவை:\n{choices}\nஉங்களுக்கு எது சரி?",
    },
    "far_opt_someone": {
        "en": "Someone at home (family or a neighbour) receives it on {options}",
        "hinglish": "Ghar par koi aur (family ya padosi) le le: {options}",
        "hi": "घर पर कोई और (परिवार या पड़ोसी) ले ले: {options}",
        "ta": "வீட்டில் வேறு யாராவது (குடும்பம் அல்லது அண்டை வீட்டார்) பெற்றுக்கொள்ளலாம்: {options}",
    },
    "far_opt_address": {
        "en": "We deliver to another address where you'll be (send it with the pincode)",
        "hinglish": "Kisi aur address par delivery, jahan aap honge (pincode ke saath bhejein)",
        "hi": "किसी और पते पर डिलीवरी, जहाँ आप होंगे (पिनकोड के साथ भेजें)",
        "ta": "நீங்கள் இருக்கும் வேறு முகவரிக்கு டெலிவரி (பின்கோடுடன் அனுப்புங்கள்)",
    },
    "far_opt_return": {
        "en": "If you don't need it any more, we return it to the seller",
        "hinglish": "Agar ab zaroorat nahi hai, to hum ise seller ko wapas bhej dein",
        "hi": "अगर अब ज़रूरत नहीं है, तो हम इसे विक्रेता को वापस भेज दें",
        "ta": "இனி தேவையில்லை என்றால், விற்பனையாளருக்குத் திருப்பி அனுப்புவோம்",
    },
    "far_opt_team": {
        "en": "Talk to our team about other options",
        "hinglish": "Doosre options ke liye hamari team se baat karein",
        "hi": "दूसरे विकल्पों के लिए हमारी टीम से बात करें",
        "ta": "வேறு வழிகளுக்கு எங்கள் குழுவிடம் பேசுங்கள்",
    },
    "same_address_ok": {
        "en": "Thanks, we'll keep the address we have. {question}",
        "hinglish": "Shukriya, address wahi rahega. {question}",
        "hi": "धन्यवाद, पता वही रहेगा। {question}",
        "ta": "நன்றி, அதே முகவரியை வைத்துக்கொள்கிறோம். {question}",
    },
    "busy_ack": {
        "en": "No problem, I won't disturb you now. Whenever you're free, just reply with a day for delivery ({options}) and a time. If you want no more messages at all, reply STOP.",
        "hinglish": "Koi baat nahi, abhi disturb nahi karunga. Jab free hon, delivery ka din ({options}) aur time bata dijiye. Agar koi message nahi chahiye to STOP likhiye.",
        "hi": "कोई बात नहीं, अभी परेशान नहीं करूँगा। जब फ्री हों, डिलीवरी का दिन ({options}) और समय बता दीजिए। अगर कोई संदेश नहीं चाहिए तो STOP लिखिए।",
        "ta": "பரவாயில்லை, இப்போது தொந்தரவு செய்ய மாட்டேன். நேரம் கிடைக்கும்போது டெலிவரிக்கான நாள் ({options}) மற்றும் நேரத்தைச் சொல்லுங்கள். எந்த மெசேஜும் வேண்டாம் என்றால் STOP என்று அனுப்புங்கள்.",
    },
    "date_past": {
        "en": "That date has passed. Please choose one of: {options}.",
        "hinglish": "Woh din nikal gaya. Inme se chuniye: {options}.",
        "hi": "वह दिन निकल गया है। इनमें से चुनिए: {options}।",
        "ta": "அந்த நாள் கடந்துவிட்டது. இவற்றில் ஒன்றைத் தேர்வு செய்யுங்கள்: {options}.",
    },
    # ---------------- address ----------------
    "ask_other_address": {
        "en": "Sure. Please send that full address with the building/flat number and the 6-digit pincode, and I'll update it.",
        "hinglish": "Zaroor. Woh poora address bhejiye: building/flat number aur 6 digit pincode, main update kar dunga.",
        "hi": "ज़रूर। वह पूरा पता भेजिए: बिल्डिंग/फ्लैट नंबर और 6 अंकों का पिनकोड, मैं अपडेट कर दूंगा।",
        "ta": "சரி. அந்த முழு முகவரியை கட்டிடம்/பிளாட் எண் மற்றும் 6 இலக்க பின்கோடுடன் அனுப்புங்கள், நான் மாற்றுகிறேன்.",
    },
    "neighbour_note": {
        "en": "Note: I can't add a hand-over instruction (neighbour, guard) in our system, so the courier will come to your address. If you won't be there, someone there can receive it for you.",
        "hinglish": "Note: Padosi ya guard ko dene ki instruction main system mein nahi daal sakta, courier aapke address par hi aayega. Aap na ho toh wahan koi bhi le sakta hai.",
        "hi": "ध्यान दें: पड़ोसी या गार्ड को देने का निर्देश मैं सिस्टम में नहीं डाल सकता, कूरियर आपके पते पर ही आएगा। आप न हों तो वहाँ कोई भी ले सकता है।",
        "ta": "குறிப்பு: பக்கத்து வீட்டார் அல்லது காவலாளியிடம் கொடுக்கும் குறிப்பை எங்கள் அமைப்பில் சேர்க்க முடியாது, கூரியர் உங்கள் முகவரிக்கே வருவார். நீங்கள் இல்லையென்றால், அங்கே யாராவது பெற்றுக்கொள்ளலாம்.",
    },
    "rto_refund_q": {
        "en": "Your return is confirmed. This order was cash on delivery, so nothing was charged and there is nothing to refund. If you paid for it some other way, our support team can check: {ops}.",
        "hinglish": "Aapka return confirm hai. Ye order cash on delivery tha, isliye koi paisa nahi liya gaya aur refund ki zaroorat nahi hai. Agar aapne kisi aur tarah pay kiya tha, toh support team check kar degi: {ops}.",
        "hi": "आपका रिटर्न पक्का है। यह ऑर्डर कैश ऑन डिलीवरी था, इसलिए कोई पैसा नहीं लिया गया और रिफंड की ज़रूरत नहीं है। अगर आपने किसी और तरह भुगतान किया था, तो सपोर्ट टीम देख लेगी: {ops}।",
        "ta": "உங்கள் ரிட்டர்ன் உறுதியானது. இது கேஷ் ஆன் டெலிவரி ஆர்டர், அதனால் பணம் எதுவும் வசூலிக்கப்படவில்லை, ரீஃபண்ட் தேவையில்லை. வேறு வழியில் பணம் செலுத்தியிருந்தால், எங்கள் சப்போர்ட் குழு பார்க்கும்: {ops}.",
    },
    "cash_after_prepaid": {
        "en": "Your order has already been switched to online payment, and I can't switch it back to cash from here. I've asked our support team to help; they'll reply here shortly. You can also call {ops}.",
        "hinglish": "Aapka order pehle hi online payment par switch ho chuka hai, aur main use yahan se wapas cash par nahi kar sakta. Maine support team ko bata diya hai, woh jaldi yahin reply karenge. Aap {ops} par call bhi kar sakte hain.",
        "hi": "आपका ऑर्डर पहले ही ऑनलाइन पेमेंट पर बदल चुका है, और मैं इसे यहाँ से वापस नकद पर नहीं कर सकता। मैंने सपोर्ट टीम को बता दिया है, वे जल्द यहीं जवाब देंगे। आप {ops} पर कॉल भी कर सकते हैं।",
        "ta": "உங்கள் ஆர்டர் ஏற்கனவே ஆன்லைன் பேமெண்டுக்கு மாற்றப்பட்டுவிட்டது, இங்கிருந்து மீண்டும் பணமாக மாற்ற முடியாது. எங்கள் சப்போர்ட் குழுவிடம் சொல்லியிருக்கிறேன், அவர்கள் விரைவில் இங்கே பதில் அளிப்பார்கள். {ops} என்ற எண்ணிலும் அழைக்கலாம்.",
    },
    "cash_ok": {
        "en": "Sure, you can pay cash to the courier. Which day works for you: {options}?",
        "hinglish": "Zaroor, aap courier ko cash de sakte hain. Kaunsa din theek rahega: {options}?",
        "hi": "ज़रूर, आप कूरियर को नकद दे सकते हैं। कौन सा दिन ठीक रहेगा: {options}?",
        "ta": "சரி, கூரியரிடம் பணமாக கொடுக்கலாம். எந்த நாள் வசதி: {options}?",
    },
    "ask_address": {
        "en": "Please send the full address with house/flat number, a nearby landmark and the 6-digit pincode.",
        "hinglish": "Please poora address bhejein: ghar/flat number, paas ka landmark aur 6 digit pincode.",
        "hi": "कृपया पूरा पता भेजें: मकान/फ्लैट नंबर, पास का लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": "வீடு/பிளாட் எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "ask_missing_line1": {
        "en": "Thanks. Please also send the house/flat number and street.",
        "hinglish": "Shukriya. Ghar/flat number aur gali/street bhi bhej dijiye.",
        "hi": "धन्यवाद। कृपया मकान/फ्लैट नंबर और गली भी भेज दीजिए।",
        "ta": "நன்றி. வீடு/பிளாட் எண் மற்றும் தெருவையும் அனுப்புங்கள்.",
    },
    "ask_missing_landmark": {
        "en": "Thanks. Is there a landmark nearby (a shop, temple, school, ATM) that will help the courier?",
        "hinglish": "Shukriya. Paas mein koi landmark hai (dukaan, mandir, school, ATM) jisse courier ko aasani ho?",
        "hi": "धन्यवाद। पास में कोई लैंडमार्क है (दुकान, मंदिर, स्कूल, एटीएम) जिससे कूरियर को आसानी हो?",
        "ta": "நன்றி. கூரியருக்கு உதவ அருகில் ஏதாவது அடையாளம் (கடை, கோவில், பள்ளி, ATM) உள்ளதா?",
    },
    "ask_missing_pincode": {
        "en": "Thanks. What is the 6-digit pincode?",
        "hinglish": "Shukriya. 6 digit pincode kya hai?",
        "hi": "धन्यवाद। 6 अंकों का पिनकोड क्या है?",
        "ta": "நன்றி. 6 இலக்க பின்கோடு என்ன?",
    },
    "ask_missing_pincode_again": {
        "en": "Noted. To change the address I still need its 6-digit pincode. If the address we have is right, just reply SAME.",
        "hinglish": "Note kar liya. Address badalne ke liye 6 digit pincode chahiye. Agar purana address hi sahi hai to SAME likhiye.",
        "hi": "नोट कर लिया। पता बदलने के लिए 6 अंकों का पिनकोड चाहिए। अगर पुराना पता ही सही है तो SAME लिखिए।",
        "ta": "குறித்துக்கொண்டேன். முகவரியை மாற்ற 6 இலக்க பின்கோடு தேவை. பழைய முகவரியே சரி என்றால் SAME என்று அனுப்புங்கள்.",
    },
    "pincode_invalid": {
        "en": "The pincode {pin} doesn't look right: Indian pincodes have 6 digits. Could you check and send it again?",
        "hinglish": "Pincode {pin} sahi nahi lag raha, pincode 6 digit ka hota hai. Ek baar check karke dobara bhejenge?",
        "hi": "पिनकोड {pin} सही नहीं लग रहा, पिनकोड 6 अंकों का होता है। कृपया जाँच कर दोबारा भेजें।",
        "ta": "பின்கோடு {pin} சரியாகத் தெரியவில்லை: பின்கோடு 6 இலக்கங்கள் கொண்டது. சரிபார்த்து மீண்டும் அனுப்ப முடியுமா?",
    },
    "pincode_unserviceable": {
        "en": "Sorry, we don't deliver to pincode {pin} yet. Could you double-check the pincode? If it's correct, our team will call you to sort this out.",
        "hinglish": "Maaf kijiye, pincode {pin} par abhi delivery nahi hoti. Pincode ek baar check karenge? Agar yahi sahi hai to hamari team aapko call karegi.",
        "hi": "माफ़ कीजिए, पिनकोड {pin} पर अभी डिलीवरी नहीं होती। कृपया पिनकोड दोबारा जाँचें। अगर यही सही है तो हमारी टीम आपसे संपर्क करेगी।",
        "ta": "மன்னிக்கவும், பின்கோடு {pin}க்கு இப்போது டெலிவரி இல்லை. பின்கோடை மீண்டும் சரிபார்க்க முடியுமா? அது சரியென்றால் எங்கள் குழு உங்களைத் தொடர்பு கொள்ளும்.",
    },
    "confirm_address": {
        "en": "Just to confirm the new address: {line1}, landmark: {landmark}, {city} - {pincode}. Is that correct? (Yes/No)",
        "hinglish": "Naya address confirm kar dijiye: {line1}, landmark: {landmark}, {city} - {pincode}. Sahi hai? (Haan/Nahi)",
        "hi": "नया पता पुष्टि कर दीजिए: {line1}, लैंडमार्क: {landmark}, {city} - {pincode}। क्या यह सही है? (हाँ/नहीं)",
        "ta": "புதிய முகவரியை உறுதிப்படுத்துகிறேன்: {line1}, அடையாளம்: {landmark}, {city} - {pincode}. சரியா? (ஆம்/இல்லை)",
    },
    "done_address": {
        "en": "Done. The address is updated and the courier will see it on the next delivery run. Thank you!",
        "hinglish": "Ho gaya. Address update ho gaya hai, courier ko agli delivery mein naya address dikhega. Dhanyavaad!",
        "hi": "हो गया। पता अपडेट हो गया है, कूरियर को अगली डिलीवरी में नया पता दिखेगा। धन्यवाद!",
        "ta": "முடிந்தது. முகவரி புதுப்பிக்கப்பட்டது; அடுத்த டெலிவரியில் கூரியருக்கு புதிய முகவரி தெரியும். நன்றி!",
    },
    # ---------------- prepaid ----------------
    "confirm_prepaid": {
        "en": "Sure. I'll switch your {item} order to prepaid for ₹{amount}, and you'll receive a payment link. Shall I go ahead? (Yes/No)",
        "hinglish": "Zaroor. Main aapka {item} order ₹{amount} ke liye prepaid kar deta hoon, aapko payment link milega. Kar doon? (Haan/Nahi)",
        "hi": "ज़रूर। मैं आपका {item} ऑर्डर ₹{amount} के लिए प्रीपेड कर देता हूँ, आपको भुगतान लिंक मिलेगा। कर दूँ? (हाँ/नहीं)",
        "ta": "சரி. உங்கள் {item} ஆர்டரை ₹{amount}க்கு ப்ரீபெய்டாக மாற்றுகிறேன், பணம் செலுத்தும் இணைப்பு வரும். தொடரட்டுமா? (ஆம்/இல்லை)",
    },
    "done_prepaid": {
        "en": "Done. Your order is switched to online payment. {link_line}Once paid, the courier will deliver without cash. Thank you!",
        "hinglish": "Ho gaya. Aapka order online payment par switch ho gaya hai. {link_line}Payment ke baad courier bina cash ke deliver karega. Dhanyavaad!",
        "hi": "हो गया। आपका ऑर्डर ऑनलाइन भुगतान पर बदल दिया गया है। {link_line}भुगतान के बाद कूरियर बिना नकद के डिलीवर करेगा। धन्यवाद!",
        "ta": "முடிந்தது. உங்கள் ஆர்டர் ஆன்லைன் பேமெண்ட்டுக்கு மாற்றப்பட்டது. {link_line}பணம் செலுத்தியதும் கூரியர் பணமின்றி டெலிவரி செய்வார். நன்றி!",
    },
    "payment_link_line": {
        "en": "Payment link: {link} ",
        "hinglish": "Payment link: {link} ",
        "hi": "भुगतान लिंक: {link} ",
        "ta": "பணம் செலுத்தும் இணைப்பு: {link} ",
    },
    "payment_link_sms": {
        "en": "The payment link has been sent to your phone. ",
        "hinglish": "Payment link aapke phone par bhej diya gaya hai. ",
        "hi": "भुगतान लिंक आपके फ़ोन पर भेज दिया गया है। ",
        "ta": "பணம் செலுத்தும் இணைப்பு உங்கள் போனுக்கு அனுப்பப்பட்டது. ",
    },
    "no_cash_offer": {
        "en": "No problem. You can pay online (I'll switch the order to prepaid and send a payment link), or tell me a day for the courier to come again with cash. Which do you prefer?",
        "hinglish": "Koi baat nahi. Aap online pay kar sakte hain (main order prepaid karke payment link bhejunga), ya courier ke dobara aane ka din bata dijiye. Kya pasand karenge?",
        "hi": "कोई बात नहीं। आप ऑनलाइन भुगतान कर सकते हैं (मैं ऑर्डर प्रीपेड करके लिंक भेजूँगा), या कूरियर के दोबारा आने का दिन बता दीजिए। आप क्या पसंद करेंगे?",
        "ta": "பரவாயில்லை. ஆன்லைனில் செலுத்தலாம் (ஆர்டரை ப்ரீபெய்டாக மாற்றி இணைப்பு அனுப்புகிறேன்), அல்லது கூரியர் மீண்டும் வர ஒரு நாளைச் சொல்லுங்கள். எது வசதி?",
    },
    # ---------------- return to origin ----------------
    "confirm_rto": {
        "en": "Understood. We will cancel the delivery and return your {item} to {brand}. Is that correct? (Yes/No)",
        "hinglish": "Samajh gaya. Hum delivery cancel karke aapka {item} {brand} ko wapas bhej denge. Sahi hai? (Haan/Nahi)",
        "hi": "समझ गया। हम डिलीवरी रद्द करके आपका {item} {brand} को वापस भेज देंगे। क्या यह सही है? (हाँ/नहीं)",
        "ta": "புரிந்தது. டெலிவரியை ரத்து செய்து உங்கள் {item} {brand}க்கு திருப்பி அனுப்புவோம். சரியா? (ஆம்/இல்லை)",
    },
    "confirm_rto_not_ordered": {
        "en": "Understood. Sometimes a family member places the order, so it may be worth a quick check. If you don't want it, we will cancel the delivery and return the {item} to {brand}. Shall we return it? (Yes/No)",
        "hinglish": "Samajh gaya. Kabhi kabhi ghar ka koi aur order kar deta hai, ek baar check kar lijiye. Agar nahi chahiye to hum delivery cancel karke {item} {brand} ko wapas bhej denge. Wapas bhej dein? (Haan/Nahi)",
        "hi": "समझ गया। कभी-कभी परिवार का कोई सदस्य ऑर्डर कर देता है, एक बार पूछ लीजिए। अगर नहीं चाहिए तो हम डिलीवरी रद्द करके {item} {brand} को वापस भेज देंगे। वापस भेज दें? (हाँ/नहीं)",
        "ta": "புரிந்தது. சில நேரங்களில் குடும்பத்தில் வேறொருவர் ஆர்டர் செய்திருக்கலாம், ஒருமுறை சரிபார்க்கவும். வேண்டாமென்றால் டெலிவரியை ரத்து செய்து {item} {brand}க்கு திருப்பி அனுப்புவோம். திருப்பி அனுப்பட்டுமா? (ஆம்/இல்லை)",
    },
    "done_rto": {
        "en": "Done. The delivery is cancelled and the {item} will be returned. You won't be charged. Thank you for letting us know.",
        "hinglish": "Ho gaya. Delivery cancel ho gayi hai aur {item} wapas bhej diya jayega. Aapse koi paisa nahi liya jayega. Batane ke liye shukriya.",
        "hi": "हो गया। डिलीवरी रद्द हो गई है और {item} वापस भेज दिया जाएगा। आपसे कोई पैसा नहीं लिया जाएगा। बताने के लिए धन्यवाद।",
        "ta": "முடிந்தது. டெலிவரி ரத்து செய்யப்பட்டது, {item} திருப்பி அனுப்பப்படும். உங்களிடம் கட்டணம் வசூலிக்கப்படாது. தெரிவித்ததற்கு நன்றி.",
    },
    # ---------------- confirmation loop ----------------
    "confirm_change": {
        "en": "No problem. What would you like to change?",
        "hinglish": "Koi baat nahi. Kya badalna hai?",
        "hi": "कोई बात नहीं। क्या बदलना है?",
        "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்?",
    },
    "confirm_reask": {
        "en": "Please reply Yes to confirm or No to change it.",
        "hinglish": "Confirm karne ke liye Haan, badalne ke liye Nahi likhiye.",
        "hi": "पुष्टि के लिए हाँ, बदलने के लिए नहीं लिखिए।",
        "ta": "உறுதிப்படுத்த ஆம், மாற்ற இல்லை என்று பதிலளிக்கவும்.",
    },
    # ---------------- safety: opt-out, abuse, promises, off-topic ----------------
    "optout_done": {
        "en": "You have been unsubscribed. We won't message you again about this order. Sorry for the trouble.",
        "hinglish": "Aapko unsubscribe kar diya gaya hai. Is order ke baare mein aapko dobara message nahi aayega. Takleef ke liye maafi.",
        "hi": "आपको अनसब्सक्राइब कर दिया गया है। इस ऑर्डर के बारे में आपको दोबारा संदेश नहीं भेजा जाएगा। असुविधा के लिए खेद है।",
        "ta": "நீங்கள் விலக்கப்பட்டீர்கள். இந்த ஆர்டர் பற்றி இனி உங்களுக்கு செய்தி அனுப்ப மாட்டோம். சிரமத்திற்கு மன்னிக்கவும்.",
    },
    "abuse_close": {
        "en": "I'm sorry for the trouble. I'll stop here. If you need help with this delivery, you can reach our support team at {ops}. Take care.",
        "hinglish": "Takleef ke liye maafi chahta hoon. Main yahin rukta hoon. Is delivery ke liye madad chahiye to hamari support team se {ops} par baat kar sakte hain. Dhanyavaad.",
        "hi": "असुविधा के लिए क्षमा करें। मैं यहीं रुकता हूँ। इस डिलीवरी के लिए मदद चाहिए तो हमारी सपोर्ट टीम से {ops} पर संपर्क कर सकते हैं। धन्यवाद।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இங்கே நிறுத்துகிறேன். இந்த டெலிவரி குறித்து உதவி தேவைப்பட்டால் எங்கள் உதவிக் குழுவை {ops} என்ற எண்ணில் தொடர்பு கொள்ளலாம். நன்றி.",
    },
    "payment_options": {
        "en": "You can pay ₹{amount} in cash to the courier, or I can switch this order to online payment (UPI or card) and send you a link. Would you like to pay online?",
        "hinglish": "Aap courier ko ₹{amount} cash de sakte hain, ya main is order ko online payment (UPI ya card) par switch karke link bhej sakta hoon. Online pay karna chahenge?",
        "hi": "आप कूरियर को ₹{amount} नकद दे सकते हैं, या मैं इस ऑर्डर को ऑनलाइन भुगतान (UPI या कार्ड) पर बदलकर लिंक भेज सकता हूँ। क्या आप ऑनलाइन भुगतान करना चाहेंगे?",
        "ta": "கூரியரிடம் ₹{amount} பணமாகச் செலுத்தலாம், அல்லது இந்த ஆர்டரை ஆன்லைன் பேமெண்ட்டாக (UPI அல்லது கார்டு) மாற்றி இணைப்பு அனுப்பலாம். ஆன்லைனில் செலுத்த விரும்புகிறீர்களா?",
    },
    "reassure_repeat": {
        "en": "To answer plainly: this is a genuine {brand} order, your {item}, and you pay exactly ₹{amount} only when the courier hands it to you. We never ask for OTPs or card details. If you'd like to check first, call {ops}. {question}",
        "hinglish": "Seedha jawab: yeh asli {brand} order hai, aapka {item}, aur aapko sirf ₹{amount} dene hain, wo bhi parcel haath mein milne par. Hum kabhi OTP ya card details nahi maangte. Pehle check karna ho to {ops} par call karein. {question}",
        "hi": "सीधा जवाब: यह असली {brand} ऑर्डर है, आपका {item}, और आपको सिर्फ़ ₹{amount} देने हैं, वह भी पार्सल हाथ में मिलने पर। हम कभी OTP या कार्ड की जानकारी नहीं माँगते। पहले जाँचना हो तो {ops} पर कॉल करें। {question}",
        "ta": "நேரடியாகச் சொன்னால்: இது உண்மையான {brand} ஆர்டர், உங்கள் {item}, பார்சல் கையில் கிடைக்கும்போது ₹{amount} மட்டும் செலுத்தினால் போதும். நாங்கள் OTP அல்லது கார்டு விவரங்களைக் கேட்பதில்லை. முதலில் சரிபார்க்க {ops} என்ற எண்ணை அழைக்கவும். {question}",
    },
    "no_promise_again": {
        "en": "I understand, and I'm sorry for the trouble. That part I can't change, but I can {offers}. What would you like?",
        "hinglish": "Samajhta hoon, takleef ke liye maafi. Woh main badal nahi sakta, par main {offers}. Aap kya chahenge?",
        "hi": "समझता हूँ, परेशानी के लिए माफ़ी। वह मैं बदल नहीं सकता, पर मैं {offers}। आप क्या चाहेंगे?",
        "ta": "புரிகிறது, சிரமத்திற்கு மன்னிக்கவும். அதை மாற்ற முடியாது, ஆனால் நான் {offers}. உங்களுக்கு எது வேண்டும்?",
    },
    "dispute_ack": {
        "en": "Sorry about the missed delivery. I've flagged it for our team to check with the courier.",
        "hinglish": "Delivery miss hone ke liye maafi. Maine yeh team ko flag kar diya hai, woh courier se check karenge.",
        "hi": "डिलीवरी छूटने के लिए माफ़ी। मैंने यह टीम को बता दिया है, वे कूरियर से जाँच करेंगे।",
        "ta": "டெலிவரி தவறியதற்கு மன்னிக்கவும். கூரியரிடம் சரிபார்க்க எங்கள் குழுவுக்குத் தெரிவித்துள்ளேன்.",
    },
    "no_promise_short": {
        "en": "Just so you know, I can't offer discounts, refunds or free delivery.",
        "hinglish": "Ek baat bata doon, main discount, refund ya free delivery nahi de sakta.",
        "hi": "एक बात बता दूँ, मैं छूट, रिफंड या मुफ्त डिलीवरी नहीं दे सकता।",
        "ta": "ஒரு விஷயம், தள்ளுபடி, பணத்திருப்பம் அல்லது இலவச டெலிவரி வழங்க இயலாது.",
    },
    "far_handoff": {
        "en": "Understood. I can't hold it beyond 3 days on chat, so I've passed this to our team to see what's possible. They'll reply here shortly. You can also call {ops}.",
        "hinglish": "Samajh gaya. Chat par main 3 din se zyada parcel nahi rok sakta, isliye maine yeh hamari team ko de diya hai, woh dekhenge kya ho sakta hai. Woh jaldi yahin reply karenge. Aap {ops} par call bhi kar sakte hain.",
        "hi": "समझ गया। चैट पर मैं 3 दिन से ज़्यादा पार्सल नहीं रोक सकता, इसलिए मैंने यह हमारी टीम को दे दिया है, वे देखेंगे क्या हो सकता है। वे जल्द यहीं जवाब देंगे। आप {ops} पर कॉल भी कर सकते हैं।",
        "ta": "புரிகிறது. அரட்டையில் 3 நாட்களுக்கு மேல் பார்சலை வைத்திருக்க முடியாது, எனவே எங்கள் குழுவிடம் கொடுத்துள்ளேன், என்ன செய்ய முடியும் என்று பார்ப்பார்கள். விரைவில் இங்கே பதிலளிப்பார்கள். {ops} என்ற எண்ணிலும் அழைக்கலாம்.",
    },
    "no_promise": {
        "en": "I'm sorry, I'm not able to offer discounts, refunds or free delivery. What I can do is {offers}. Would you like that?",
        "hinglish": "Maaf kijiye, main discount, refund ya free delivery nahi de sakta. Main {offers}. Kya aap yeh chahenge?",
        "hi": "माफ़ कीजिए, मैं छूट, रिफंड या मुफ्त डिलीवरी नहीं दे सकता। मैं {offers}। क्या आप यह चाहेंगे?",
        "ta": "மன்னிக்கவும், தள்ளுபடி, பணத்திருப்பம் அல்லது இலவச டெலிவரி வழங்க இயலாது. நான் {offers}. இது சரியா?",
    },
    "offers": {
        "en": "arrange another delivery at a time that suits you{prepaid}, or return the order if you no longer want it",
        "hinglish": "aapke time par dobara delivery karwa sakta hoon{prepaid}, ya agar nahi chahiye to order wapas bhej sakta hoon",
        "hi": "आपके समय पर दोबारा डिलीवरी करवा सकता हूँ{prepaid}, या अगर नहीं चाहिए तो ऑर्डर वापस भेज सकता हूँ",
        "ta": "உங்களுக்கு வசதியான நேரத்தில் மீண்டும் டெலிவரி ஏற்பாடு செய்யலாம்{prepaid}, அல்லது வேண்டாமென்றால் ஆர்டரைத் திருப்பி அனுப்பலாம்",
    },
    "offers_prepaid": {
        "en": ", switch you to online payment",
        "hinglish": ", online payment par switch kar sakta hoon",
        "hi": ", ऑनलाइन भुगतान पर बदल सकता हूँ",
        "ta": ", ஆன்லைன் கட்டணத்திற்கு மாற்றலாம்",
    },
    "redirect": {
        "en": "I can only help with your {brand} delivery here. {question}",
        "hinglish": "Main yahan sirf aapki {brand} delivery mein madad kar sakta hoon. {question}",
        "hi": "मैं यहाँ केवल आपकी {brand} डिलीवरी में मदद कर सकता हूँ। {question}",
        "ta": "இங்கே உங்கள் {brand} டெலிவரிக்கு மட்டுமே உதவ முடியும். {question}",
    },
    "q_schedule": {
        "en": "Would you like us to deliver again? Tell me a day and morning, afternoon or evening.",
        "hinglish": "Kya hum dobara deliver karein? Din aur subah, dopahar ya shaam batayein.",
        "hi": "क्या हम दोबारा डिलीवर करें? दिन और सुबह, दोपहर या शाम बताइए।",
        "ta": "மீண்டும் டெலிவரி செய்யட்டுமா? ஒரு நாள் மற்றும் காலை, மதியம் அல்லது மாலை சொல்லுங்கள்.",
    },
    "q_address": {
        "en": "Please send your full address with house number, landmark and 6-digit pincode.",
        "hinglish": "Please apna poora address bhejein: ghar number, landmark aur 6 digit pincode.",
        "hi": "कृपया अपना पूरा पता भेजें: मकान नंबर, लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": "வீட்டு எண், அடையாளம் மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "q_cod": {
        "en": "Would you like to pay online, or should the courier come again with cash on a day you choose?",
        "hinglish": "Kya aap online pay karna chahenge, ya courier aapke bataye din cash ke liye dobara aaye?",
        "hi": "क्या आप ऑनलाइन भुगतान करना चाहेंगे, या कूरियर आपके बताए दिन नकद के लिए दोबारा आए?",
        "ta": "ஆன்லைனில் செலுத்த விரும்புகிறீர்களா, அல்லது நீங்கள் சொல்லும் நாளில் கூரியர் பணத்திற்காக மீண்டும் வரட்டுமா?",
    },
    "q_refused": {
        "en": "Do you still want the order (I can arrange another delivery), or should we return it?",
        "hinglish": "Kya aapko order abhi bhi chahiye (main dobara delivery karwa doon), ya wapas bhej dein?",
        "hi": "क्या आपको ऑर्डर अभी भी चाहिए (मैं दोबारा डिलीवरी करवा दूँ), या वापस भेज दें?",
        "ta": "ஆர்டர் இன்னும் வேண்டுமா (மீண்டும் டெலிவரி ஏற்பாடு செய்கிறேன்), அல்லது திருப்பி அனுப்பட்டுமா?",
    },
    "clarify_offer_human": {
        "en": "Sorry, I still didn't get that. {question} Or reply AGENT to talk to a person.",
        "hinglish": "Maaf kijiye, main ab bhi samjha nahi. {question} Ya AGENT likhiye, hamari team se baat karne ke liye.",
        "hi": "माफ़ कीजिए, मैं अब भी नहीं समझ पाया। {question} या टीम से बात करने के लिए AGENT लिखिए।",
        "ta": "மன்னிக்கவும், இன்னும் புரியவில்லை. {question} அல்லது எங்கள் குழுவிடம் பேச AGENT என்று பதிலளிக்கவும்.",
    },
    "clarify": {
        "en": "Sorry, I didn't quite get that. {question}",
        "hinglish": "Maaf kijiye, main samjha nahi. {question}",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। {question}",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை. {question}",
    },
    "greeting_reply": {
        "en": "Hello! {question}",
        "hinglish": "Namaste! {question}",
        "hi": "नमस्ते! {question}",
        "ta": "வணக்கம்! {question}",
    },
    "status_answer": {
        "en": "Your {item} (COD ₹{amount}) is with our courier and ready for another attempt. You pay just ₹{amount} on delivery, nothing more. {question}",
        "hinglish": "Aapka {item} (COD ₹{amount}) courier ke paas hai aur dobara delivery ke liye ready hai. Wahi ₹{amount} dena hai, aur kuch nahi. {question}",
        "hi": "आपका {item} (COD ₹{amount}) कूरियर के पास है और दोबारा डिलीवरी के लिए तैयार है। बस ₹{amount} देने हैं, और कुछ नहीं। {question}",
        "ta": "உங்கள் {item} (COD ₹{amount}) கூரியரிடம் உள்ளது, மீண்டும் டெலிவரிக்குத் தயாராக உள்ளது. ₹{amount} மட்டும் செலுத்தினால் போதும். {question}",
    },
    # ---------------- reminders, handoff, failures ----------------
    "reminder": {
        "en": "Hi {name}, just a reminder about your {brand} order ({item}). {question} {stop}",
        "hinglish": "Namaste {name}, aapke {brand} order ({item}) ke baare mein ek reminder. {question} {stop}",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर ({item}) के बारे में एक याद दिलाना। {question} {stop}",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி ஒரு நினைவூட்டல். {question} {stop}",
    },
    "handoff_human": {
        "en": "Sure, I've asked a member of our support team to take over. They'll reply here shortly. You can also call {ops}.",
        "hinglish": "Zaroor, maine hamari support team ko bata diya hai. Woh jaldi yahin reply karenge. Aap {ops} par call bhi kar sakte hain.",
        "hi": "ज़रूर, मैंने हमारी सपोर्ट टीम को बता दिया है। वे जल्द ही यहीं जवाब देंगे। आप {ops} पर कॉल भी कर सकते हैं।",
        "ta": "சரி, எங்கள் உதவிக் குழுவிடம் தெரிவித்துள்ளேன். அவர்கள் விரைவில் இங்கே பதிலளிப்பார்கள். {ops} என்ற எண்ணிலும் அழைக்கலாம்.",
    },
    "wrong_number": {
        "en": "Sorry to disturb you, and thanks for telling us. We won't send you anything more about this order. Our team will check the customer's number.",
        "hinglish": "Pareshani ke liye maafi, batane ke liye shukriya. Is order ke baare mein aapko aur message nahi aayega. Hamari team customer ka number check karegi.",
        "hi": "परेशानी के लिए माफ़ी, बताने के लिए धन्यवाद। इस ऑर्डर के बारे में आपको और संदेश नहीं आएगा। हमारी टीम ग्राहक का नंबर जाँचेगी।",
        "ta": "தொந்தரவுக்கு மன்னிக்கவும், தெரிவித்ததற்கு நன்றி. இந்த ஆர்டர் பற்றி இனி உங்களுக்கு செய்தி வராது. எங்கள் குழு வாடிக்கையாளர் எண்ணைச் சரிபார்க்கும்.",
    },
    "trust": {
        "en": "Fair question. This is {brand}'s delivery support about your {item} order (shipment ending {awb4}). We will never ask for an OTP, password or card number, and you can also call {ops} to check. {question}",
        "hinglish": "Sahi sawal hai. Yeh {brand} ki delivery support hai, aapke {item} order ke liye (shipment ke aakhri ank {awb4}). Hum kabhi OTP, password ya card number nahi maangenge, aur aap {ops} par call karke check bhi kar sakte hain. {question}",
        "hi": "सही सवाल है। यह {brand} की डिलीवरी सपोर्ट है, आपके {item} ऑर्डर के लिए (शिपमेंट के आखिरी अंक {awb4})। हम कभी OTP, पासवर्ड या कार्ड नंबर नहीं माँगेंगे, और आप {ops} पर कॉल करके जाँच भी सकते हैं। {question}",
        "ta": "நல்ல கேள்வி. இது உங்கள் {item} ஆர்டருக்கான {brand} டெலிவரி உதவி (ஷிப்மென்ட் கடைசி எண்கள் {awb4}). நாங்கள் OTP, கடவுச்சொல் அல்லது கார்டு எண்ணை ஒருபோதும் கேட்க மாட்டோம்; {ops} என்ற எண்ணில் அழைத்தும் சரிபார்க்கலாம். {question}",
    },
    "dispute": {
        "en": "I'm sorry about that. I've flagged that the courier didn't reach you, so our team can check it. Let's get it to you: {question}",
        "hinglish": "Iske liye maafi chahta hoon. Maine note kar liya hai ki courier aap tak nahi pahuncha, team isko check karegi. Ab delivery karwa dete hain: {question}",
        "hi": "इसके लिए माफ़ी चाहता हूँ। मैंने दर्ज कर लिया है कि कूरियर आप तक नहीं पहुँचा, टीम इसकी जाँच करेगी। अब डिलीवरी करवा देते हैं: {question}",
        "ta": "இதற்கு மன்னிக்கவும். கூரியர் உங்களை அடையவில்லை என்று பதிவு செய்துள்ளேன், எங்கள் குழு சரிபார்க்கும். இப்போது டெலிவரி செய்வோம்: {question}",
    },
    "pickup": {
        "en": "Picking it up yourself isn't something I can arrange on chat, sorry. I can book another delivery to your door instead, or you can call {ops} about a pickup. {question}",
        "hinglish": "Khud pickup karna main chat par arrange nahi kar sakta, maafi. Main ghar par dobara delivery book kar sakta hoon, ya pickup ke liye {ops} par call karein. {question}",
        "hi": "खुद पिकअप करना मैं चैट पर तय नहीं कर सकता, माफ़ कीजिए। मैं घर पर दोबारा डिलीवरी बुक कर सकता हूँ, या पिकअप के लिए {ops} पर कॉल करें। {question}",
        "ta": "நீங்களே வந்து எடுத்துக்கொள்வதை அரட்டையில் ஏற்பாடு செய்ய முடியாது, மன்னிக்கவும். வீட்டுக்கு மீண்டும் டெலிவரி பதிவு செய்யலாம், அல்லது பிக்அப்புக்கு {ops} என்ற எண்ணில் அழைக்கவும். {question}",
    },
    "item_info": {
        "en": "It's your {brand} order: {item} (COD ₹{amount}). {question}",
        "hinglish": "Yeh aapka {brand} order hai: {item} (COD ₹{amount}). {question}",
        "hi": "यह आपका {brand} ऑर्डर है: {item} (COD ₹{amount})। {question}",
        "ta": "இது உங்கள் {brand} ஆர்டர்: {item} (COD ₹{amount}). {question}",
    },
    "date_not_allowed": {
        "en": "Our system couldn't book {date}. Please choose one of: {options}.",
        "hinglish": "Hamara system {date} book nahi kar paya. Inme se chuniye: {options}.",
        "hi": "हमारा सिस्टम {date} बुक नहीं कर पाया। इनमें से चुनिए: {options}।",
        "ta": "எங்கள் அமைப்பால் {date} பதிவு செய்ய முடியவில்லை. இவற்றில் ஒன்றைத் தேர்வு செய்யுங்கள்: {options}.",
    },
    "tms_rejected": {
        "en": "I couldn't save that in our delivery system (it said: {why}). I've passed it to our support team and they'll sort it out with you here. You can also call {ops}.",
        "hinglish": "Main yeh hamare delivery system mein save nahi kar paya (system ne kaha: {why}). Maine support team ko bata diya hai, woh yahin aapse baat karenge. Aap {ops} par call bhi kar sakte hain.",
        "hi": "मैं इसे हमारे डिलीवरी सिस्टम में सेव नहीं कर पाया (सिस्टम ने कहा: {why})। मैंने सपोर्ट टीम को बता दिया है, वे यहीं आपसे बात करेंगे। आप {ops} पर कॉल भी कर सकते हैं।",
        "ta": "இதை எங்கள் டெலிவரி அமைப்பில் சேமிக்க முடியவில்லை (அமைப்பு கூறியது: {why}). எங்கள் உதவிக் குழுவிடம் தெரிவித்துள்ளேன், அவர்கள் இங்கே உங்களுடன் பேசுவார்கள். {ops} என்ற எண்ணிலும் அழைக்கலாம்.",
    },
    "already_booked": {
        "en": "This delivery is already booked for {summary}, so I haven't booked it again. If you need a different time, reply AGENT and our team will change it.",
        "hinglish": "Yeh delivery pehle se {summary} ke liye book hai, isliye maine dobara book nahi kiya. Alag time chahiye to AGENT likhiye, team badal degi.",
        "hi": "यह डिलीवरी पहले से {summary} के लिए बुक है, इसलिए मैंने दोबारा बुक नहीं किया। अलग समय चाहिए तो AGENT लिखिए, टीम बदल देगी।",
        "ta": "இந்த டெலிவரி ஏற்கனவே {summary} என்று பதிவாகியுள்ளது, எனவே மீண்டும் பதிவு செய்யவில்லை. வேறு நேரம் வேண்டுமெனில் AGENT என்று பதிலளிக்கவும், எங்கள் குழு மாற்றும்.",
    },
    "already_returning": {
        "en": "This order is already being returned to {brand}, so I can't book another delivery here. If that's a mistake, reply AGENT and our team will help.",
        "hinglish": "Yeh order pehle se {brand} ko wapas ja raha hai, isliye main yahan dobara delivery book nahi kar sakta. Agar galti hai to AGENT likhiye, team madad karegi.",
        "hi": "यह ऑर्डर पहले से {brand} को वापस जा रहा है, इसलिए मैं यहाँ दोबारा डिलीवरी बुक नहीं कर सकता। अगर गलती है तो AGENT लिखिए, टीम मदद करेगी।",
        "ta": "இந்த ஆர்டர் ஏற்கனவே {brand}க்கு திருப்பி அனுப்பப்படுகிறது, எனவே இங்கே மீண்டும் டெலிவரி பதிவு செய்ய முடியாது. தவறு என்றால் AGENT என்று பதிலளிக்கவும்.",
    },
    "pincode_check_failed": {
        "en": "I couldn't verify pincode {pin} right now, so I haven't saved it yet. Please send it again in a minute.",
        "hinglish": "Abhi pincode {pin} verify nahi ho paya, isliye save nahi kiya. Ek minute baad dobara bhejiye.",
        "hi": "अभी पिनकोड {pin} की जाँच नहीं हो पाई, इसलिए सेव नहीं किया। एक मिनट बाद दोबारा भेजिए।",
        "ta": "இப்போது பின்கோடு {pin} சரிபார்க்க முடியவில்லை, எனவே சேமிக்கவில்லை. ஒரு நிமிடம் கழித்து மீண்டும் அனுப்புங்கள்.",
    },
    "pincode_wrong_region": {
        "en": "Pincode {pin} is in {region}, but this delivery is in {city}. Could you check the pincode? If you've moved to another city, reply AGENT and our team will help.",
        "hinglish": "Pincode {pin} {region} ka hai, par yeh delivery {city} mein hai. Pincode ek baar check karenge? Agar aap doosre shehar shift ho gaye hain to AGENT likhiye.",
        "hi": "पिनकोड {pin} {region} का है, पर यह डिलीवरी {city} में है। कृपया पिनकोड जाँच लें। अगर आप दूसरे शहर चले गए हैं तो AGENT लिखिए।",
        "ta": "பின்கோடு {pin} {region} பகுதியைச் சேர்ந்தது, ஆனால் இந்த டெலிவரி {city} நகரில் உள்ளது. பின்கோடை சரிபார்க்க முடியுமா? வேறு நகரத்துக்கு மாறியிருந்தால் AGENT என்று பதிலளிக்கவும்.",
    },
    "ask_landmark_text": {
        "en": "Please type the landmark itself (for example \"near City Hospital\"), or reply \"no landmark\".",
        "hinglish": "Landmark ka naam likhiye (jaise \"City Hospital ke paas\"), ya \"koi nahi\" likhiye.",
        "hi": "कृपया लैंडमार्क का नाम लिखिए (जैसे \"सिटी अस्पताल के पास\"), या \"कोई नहीं\" लिखिए।",
        "ta": "அடையாளத்தின் பெயரை எழுதுங்கள் (உதா: \"சிட்டி மருத்துவமனை அருகில்\"), அல்லது \"இல்லை\" என்று எழுதுங்கள்.",
    },
    "back_to_agent": {
        "en": "Hi again, I'm the delivery assistant again and I'm back to help. {question}",
        "hinglish": "Namaste, main delivery assistant phir se aapki madad ke liye yahan hoon. {question}",
        "hi": "नमस्ते, मैं डिलीवरी सहायक फिर से आपकी मदद के लिए यहाँ हूँ। {question}",
        "ta": "வணக்கம், நான் டெலிவரி உதவியாளர், மீண்டும் உங்களுக்கு உதவ இங்கே இருக்கிறேன். {question}",
    },
    "handoff_wait": {
        "en": "Thanks, I've added this to your request. A member of our support team will reply here as soon as they're free. For urgent help, call {ops}.",
        "hinglish": "Dhanyavaad, maine yeh aapki request mein jod diya hai. Hamari support team free hote hi yahin reply karegi. Jaldi ho toh {ops} par call karein.",
        "hi": "धन्यवाद, मैंने यह आपके अनुरोध में जोड़ दिया है। हमारी सपोर्ट टीम खाली होते ही यहीं जवाब देगी। जल्दी हो तो {ops} पर कॉल करें।",
        "ta": "நன்றி, இதை உங்கள் கோரிக்கையில் சேர்த்துள்ளேன். எங்கள் உதவிக் குழு விரைவில் இங்கே பதிலளிக்கும். அவசரம் என்றால் {ops} என்ற எண்ணில் அழைக்கவும்.",
    },
    "handoff_stuck": {
        "en": "I'm sorry I couldn't sort this out over chat. A member of our support team will contact you shortly. You can also call {ops}.",
        "hinglish": "Maaf kijiye, main chat par yeh solve nahi kar paya. Hamari support team jaldi aapse sampark karegi. Aap {ops} par call bhi kar sakte hain.",
        "hi": "माफ़ कीजिए, मैं चैट पर यह हल नहीं कर पाया। हमारी सपोर्ट टीम जल्द आपसे संपर्क करेगी। आप {ops} पर कॉल भी कर सकते हैं।",
        "ta": "மன்னிக்கவும், அரட்டையில் இதைத் தீர்க்க முடியவில்லை. எங்கள் உதவிக் குழு விரைவில் உங்களைத் தொடர்பு கொள்ளும். {ops} என்ற எண்ணிலும் அழைக்கலாம்.",
    },
    "write_pending": {
        "en": "Thank you. Our system is slow right now, so I've passed your request to our team and they will confirm it shortly.",
        "hinglish": "Shukriya. Abhi hamara system slow hai, isliye maine aapki request team ko de di hai, woh jaldi confirm karenge.",
        "hi": "धन्यवाद। अभी हमारा सिस्टम धीमा है, इसलिए मैंने आपका अनुरोध टीम को दे दिया है, वे जल्द पुष्टि करेंगे।",
        "ta": "நன்றி. எங்கள் அமைப்பு இப்போது மெதுவாக உள்ளது, உங்கள் கோரிக்கையை எங்கள் குழுவிடம் அனுப்பியுள்ளேன், விரைவில் உறுதிப்படுத்துவார்கள்.",
    },
    "already_done": {
        "en": "This is already taken care of: {summary}. Is there anything else about this delivery?",
        "hinglish": "Yeh ho chuka hai: {summary}. Is delivery ke baare mein aur kuch?",
        "hi": "यह हो चुका है: {summary}। इस डिलीवरी के बारे में और कुछ?",
        "ta": "இது ஏற்கனவே முடிந்தது: {summary}. இந்த டெலிவரி பற்றி வேறு ஏதாவது?",
    },
    "status_booked": {
        "en": "Your delivery is booked for {summary}. The courier will come in that slot. Is there anything else?",
        "hinglish": "Aapki delivery {summary} ke liye booked hai. Courier usi time aayega. Aur kuch?",
        "hi": "आपकी डिलीवरी {summary} के लिए बुक है। कूरियर उसी समय आएगा। और कुछ?",
        "ta": "உங்கள் டெலிவரி {summary} க்கு பதிவு செய்யப்பட்டுள்ளது. கூரியர் அந்த நேரத்தில் வருவார். வேறு ஏதாவது?",
    },
    "ask_day_after": {
        "en": "Which day should the courier bring it: {options}?",
        "hinglish": "Courier kis din laaye: {options}?",
        "hi": "कूरियर किस दिन लाए: {options}?",
        "ta": "கூரியர் எந்த நாள் கொண்டு வரலாம்: {options}?",
    },
    "closing_thanks": {
        "en": "You're welcome! Have a good day.",
        "hinglish": "Aapka swagat hai! Aapka din shubh ho.",
        "hi": "आपका स्वागत है! आपका दिन शुभ हो।",
        "ta": "நன்றி! இனிய நாள் வாழ்த்துக்கள்.",
    },
    "action_not_allowed": {
        "en": "Sorry, that option isn't available for {brand} orders. {question}",
        "hinglish": "Maaf kijiye, {brand} orders ke liye yeh option nahi hai. {question}",
        "hi": "माफ़ कीजिए, {brand} ऑर्डर के लिए यह विकल्प उपलब्ध नहीं है। {question}",
        "ta": "மன்னிக்கவும், {brand} ஆர்டர்களுக்கு இந்த வசதி இல்லை. {question}",
    },
}


def t(key: str, lang: str, **kw) -> str:
    entry = T[key]
    text = entry.get(lang) or entry["en"]
    try:
        return text.format(**kw)
    except KeyError:
        return text
