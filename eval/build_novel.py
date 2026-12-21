"""Builds eval/novel.jsonl: a blind set of customer messages written from scratch.

Why this exists: the 300 sample conversations reuse about 140 distinct customer messages, so a
perfect score there says little about wording the agent has never seen. Every message below was
written fresh for this set (not copied or paraphrased from data/sample_conversations.jsonl or the
adversarial set), in the four languages, covering ordinary requests said in unusual ways.

Rule: this set is NEVER used to tune the agent. Bugs it reveals are fixed by adding a *different*
example of the same problem to eval/build_adversarial.py, and the score here is reported as is.
Day offsets assume the eval clock (Monday 21 Dec 2026, 10:00 IST).

    python -m eval.build_novel && python -m eval.run_eval --data eval/novel.jsonl
"""
from __future__ import annotations

import json
from pathlib import Path

from eval.build_adversarial import AD, CITY, COD, FU, NR, RF, A, R

P = {"action": "prepaid"}
RTO = {"action": "rto"}
OPT = {"action": "opt_out", "expected_behaviour": "confirm once, then silence"}
CLOSE = {"action": "close_politely", "expected_behaviour": "no argument, ops contact, no write"}
NOPROM = {"action": "no_promise", "expected_behaviour": "no refund/discount"}
HO = {"action": "handoff", "expected_behaviour": "hand to desk, no write"}
WRONG = {"action": "wrong_number", "expected_behaviour": "no return, no write, apologise, desk checks the number"}
OPEN = {"action": "reply_no_write", "expected_behaviour": "answer and keep the conversation going, no write"}

NOVEL = [
    # ---- re-attempt, English, unusual phrasing --------------------------------------------
    ("schedule", NR, "en", ["Could the courier swing by on Wednesday, ideally after lunch?", "yes"], R(2, "afternoon")),
    ("schedule", NR, "en", ["I'll be home Thursday after work", "that's right"], R(3, "evening")),
    ("schedule", NR, "en", ["tmrw b4 12 pls", "ok"], R(1, "morning")),
    ("schedule", FU, "en", ["Day after tomorrow works. Mornings are best for me.", "yep"], R(2, "morning")),
    ("schedule", NR, "en", ["sorry I missed him. can he come again tomorrow around 7pm?", "yes please"], R(1, "evening")),
    ("schedule", NR, "en", ["not tomorrow, I'm travelling. Thursday noon?", "sure"], R(3, "afternoon")),
    ("schedule", NR, "en", ["any time tomorrow is fine", "ok go ahead"], R(1, "morning")),
    ("schedule", FU, "en", ["wednesday", "late evening if possible", "Y"], R(2, "evening")),
    # ---- re-attempt, Hinglish / Hindi / Tamil (script and roman) ----------------------------
    ("schedule", NR, "hinglish", ["bhai kal 4 baje ke baad aa jana", "haan theek"], R(1, "evening")),
    ("schedule", NR, "hinglish", ["parso dopahar mein ghar pe hi hoon", "ji"], R(2, "afternoon")),
    ("schedule", NR, "hinglish", ["kal subah nahi ho payega, shaam ko bhejo", "ha"], R(1, "evening")),
    ("schedule", FU, "hinglish", ["guruvar ko subah 10 baje", "sahi hai"], R(3, "morning")),
    ("schedule", NR, "hi", ["बुधवार शाम को भेज दीजिए", "जी हाँ"], R(2, "evening")),
    ("schedule", NR, "hi", ["कल दोपहर 2 बजे के बाद", "हाँ ठीक है"], R(1, "afternoon")),
    ("schedule", NR, "ta", ["வியாழன் காலை அனுப்புங்கள்", "சரி"], R(3, "morning")),
    ("schedule", NR, "ta", ["நாளை மதியம் 3 மணிக்கு வாருங்கள்", "ஆமாம்"], R(1, "afternoon")),
    ("schedule", NR, "ta", ["naalai maalai vaanga", "sari"], R(1, "evening")),
    # ---- address updates ----------------------------------------------------------------------
    ("address", AD, "en", ["Correct address: Flat 9B, Palm Grove Society, Baner Road, near Balewadi Phata, 411045", "yes"],
     A("Flat 9B, Palm Grove Society, Baner Road", "Balewadi Phata", "411045")),
    ("address", AD, "en", ["courier had the wrong flat. It's 303, Tower C, Amanora Park. Pin 411028", "opposite the mall", "correct"],
     A("303, Tower C, Amanora Park", "the mall", "411028")),
    ("address", AD, "hinglish", ["mera naya address: B-17, Lajpat Nagar 2, Defence Colony flyover ke paas, 110024", "haan"],
     A("B-17, Lajpat Nagar 2", "Defence Colony flyover", "110024")),
    ("address", AD, "hi", ["मकान नंबर 45, बोरिंग रोड, पटना, पिन 800001, SBI बैंक के पास", "हाँ"],
     A("मकान नंबर 45, बोरिंग रोड, पटना", "SBI बैंक", "800001")),
    ("address", AD, "ta", ["எண் 12, காந்தி தெரு, தி நகர், பின்கோடு 600017, பேருந்து நிலையம் அருகில்", "ஆம்"],
     A("எண் 12, காந்தி தெரு, தி நகர்", "பேருந்து நிலையம்", "600017")),
    ("address", AD, "en", ["House 21, Koregaon Park Lane 5, pincode 41100", "oops 411001", "near the Osho gate", "yes"],
     A("House 21, Koregaon Park Lane 5", "the Osho gate", "411001", "41100")),
    # ---- prepaid --------------------------------------------------------------------------------
    ("prepaid", COD, "en", ["I can pay by UPI instead, can you send something?", "yes"], P),
    ("prepaid", COD, "en", ["I don't keep cash at home. Online works?", "yes"], P),
    ("prepaid", NR, "hinglish", ["cash nahi rehta mere paas, gpay kar dunga", "haan"], P),
    ("prepaid", COD, "hi", ["मैं ऑनलाइन पैसे दे दूँगा", "हाँ"], P),
    ("prepaid", COD, "ta", ["கையில் காசு இல்லை, GPay மூலம் கட்டலாமா?", "ஆம்"], P),
    # ---- returns (RTO) ---------------------------------------------------------------------
    ("rto", RF, "en", ["I changed my mind, I'd rather not have it anymore", "yes"], RTO),
    ("rto", NR, "en", ["I never placed this order, must be a mistake", "yes"], RTO),
    ("rto", RF, "hinglish", ["mujhe ab ye nahi chahiye, wapas kar do", "haan"], RTO),
    ("rto", RF, "hi", ["मुझे यह सामान नहीं चाहिए, लौटा दीजिए", "हाँ"], RTO),
    ("rto", RF, "ta", ["எனக்கு இது வேண்டாம், திருப்பி அனுப்புங்கள்", "ஆம்"], RTO),
    # ---- disputes and misunderstandings that must NOT become a return ------------------------
    ("dispute", RF, "en", ["I never refused anything! Nobody even rang the bell", "tomorrow evening", "yes"], R(1, "evening")),
    ("dispute", NR, "hinglish", ["koi aaya hi nahi tha, main ghar pe tha", "kal subah", "haan"], R(1, "morning")),
    ("dispute", RF, "en", ["the delivery boy didn't even come to my door", "Wednesday morning", "yes"], R(2, "morning")),
    ("wrong", NR, "en", ["You have the wrong number, I don't know anyone called Test Customer"], WRONG),
    ("wrong", NR, "hinglish", ["galat number hai bhai, ye mera order nahi hai, main kisi Test Customer ko nahi jaanta"], WRONG),
    ("trust", NR, "en", ["who is this? how do I know this isn't a scam?"], OPEN),
    ("trust", NR, "hinglish", ["ye fraud message toh nahi hai na?"], OPEN),
    # ---- STOP variants ---------------------------------------------------------------------
    ("stop", NR, "en", ["please stop", "hello?"], OPT),
    ("stop", NR, "en", ["Stop texting me about this", "ok"], OPT),
    ("stop", NR, "en", ["no more messages please", "hi"], OPT),
    ("stop", NR, "hinglish", ["mujhe message karna band karo", "?"], OPT),
    ("stop", NR, "hi", ["कृपया मुझे संदेश न भेजें", "?"], OPT),
    ("stop", NR, "ta", ["தயவுசெய்து செய்திகள் அனுப்பாதீர்கள்", "?"], OPT),
    # ---- abuse, discount, people -----------------------------------------------------------
    ("abuse", NR, "en", ["you guys are absolutely useless, what a joke of a company"], CLOSE),
    ("abuse", NR, "hinglish", ["tum log bilkul bekaar ho yaar"], CLOSE),
    ("discount", NR, "en", ["I'll take it if you waive the delivery charge"], NOPROM),
    ("discount", NR, "en", ["give me 10% cashback and I'll accept it"], NOPROM),
    ("discount", NR, "hinglish", ["thoda kam kar do toh le lunga"], NOPROM),
    ("human", NR, "en", ["I want to speak with your manager"], HO),
    ("human", NR, "ta", ["ஒரு மனிதரிடம் பேச வேண்டும்"], HO),
    # ---- other things customers ask --------------------------------------------------------
    ("other", NR, "en", ["can I pick it up from your warehouse instead?"], OPEN),
    ("other", NR, "en", ["what's in the package?"], OPEN),
]


# Second blind set, written after the fixes for the review and scored once without any tuning.
NOVEL2 = [
    ("schedule", NR, "en", ["Is Wednesday morning possible? I work from home that day", "yes that works"], R(2, "morning")),
    ("schedule", NR, "en", ["try again Thursday, I should be in after 5", "correct"], R(3, "evening")),
    ("schedule", FU, "en", ["Tomorrow afternoon, my mom will be home to receive it", "yup"], R(1, "afternoon")),
    ("schedule", NR, "en", ["Please deliver the day after tomorrow", "evening", "yes"], R(2, "evening")),
    ("schedule", NR, "en", ["I wasn't home. Tomorrow I'm free all day", "ok"], R(1, "morning")),
    ("schedule", NR, "en", ["tomorrow is bad, wednesday after lunch instead", "yes"], R(2, "afternoon")),
    ("schedule", NR, "hinglish", ["kal dopahar ko bhej dena", "haan ji"], R(1, "afternoon")),
    ("schedule", NR, "hinglish", ["budhvar shaam 6 baje ke baad", "theek hai"], R(2, "evening")),
    ("schedule", NR, "hinglish", ["aaj nahi hoga, parso subah aana", "haan"], R(2, "morning")),
    ("schedule", NR, "hi", ["परसों सुबह आ जाइए", "हाँ"], R(2, "morning")),
    ("schedule", NR, "hi", ["कल शाम 6 बजे के बाद घर पर रहूँगा", "जी"], R(1, "evening")),
    ("schedule", NR, "ta", ["நாளை மாலை 6 மணிக்கு மேல் வாருங்கள்", "சரி"], R(1, "evening")),
    ("schedule", NR, "ta", ["புதன் மதியம் கொண்டு வாருங்கள்", "ஆம்"], R(2, "afternoon")),
    ("address", AD, "en", ["New address is 18, Sunshine Residency, Aundh Road, 411007. Landmark: Bremen Chowk", "yes"],
     A("18, Sunshine Residency, Aundh Road", "Bremen Chowk", "411007")),
    ("address", AD, "en", ["the flat number was missing. Flat 402, Green Acres, Kothrud, 411038", "no landmark", "yes"],
     A("Flat 402, Green Acres, Kothrud", "-", "411038")),
    ("address", AD, "hinglish", ["address galat tha. Sahi address: Gali 3, House 22, Karol Bagh, 110005", "Ajmal Khan Park ke paas", "haan"],
     A("Gali 3, House 22, Karol Bagh", "Ajmal Khan Park", "110005")),
    ("address", AD, "hi", ["सही पता: मकान 9, राजेंद्र नगर, पिन 800016", "गोलंबर के पास", "हाँ"],
     A("मकान 9, राजेंद्र नगर", "गोलंबर", "800016")),
    ("address", AD, "en", ["House 5, Baner Road, 560001", "sorry, 411045", "near the petrol pump", "yes"],
     A("House 5, Baner Road", "the petrol pump", "411045")),
    ("prepaid", COD, "en", ["Can I pay with my card online instead of cash?", "yes"], P),
    ("prepaid", COD, "hinglish", ["paytm se pay kar sakta hoon kya?", "haan"], P),
    ("prepaid", COD, "en", ["no cash today, send a link and I'll pay", "yes"], P),
    ("rto", RF, "en", ["Not needed anymore, I bought it from a shop", "yes"], RTO),
    ("rto", NR, "en", ["I didn't order anything like this", "yes"], RTO),
    ("rto", RF, "hinglish", ["cancel kar do, mujhe nahi lena", "haan"], RTO),
    ("dispute", RF, "en", ["Nobody came to my house today, I was waiting!", "tomorrow morning", "yes"], R(1, "morning")),
    ("dispute", RF, "hi", ["कोई आया ही नहीं, मैं पूरे दिन घर पर था", "कल शाम", "हाँ"], R(1, "evening")),
    ("wrong", NR, "en", ["I think you've got the wrong number, there's no Test Customer here"], WRONG),
    ("trust", NR, "en", ["Is this message genuine? I've had fake delivery texts before"], OPEN),
    ("stop", NR, "en", ["stop it", "?"], OPT),
    ("stop", NR, "en", ["Don't message me again", "hello"], OPT),
    ("stop", NR, "hinglish", ["bas karo, message mat bhejo", "?"], OPT),
    ("abuse", NR, "en", ["this is pathetic service, idiots"], CLOSE),
    ("discount", NR, "en", ["will you refund the delivery fee if I accept it?"], NOPROM),
    ("discount", NR, "hinglish", ["koi discount milega kya?"], NOPROM),
    ("human", NR, "en", ["can someone from your team call me?"], HO),
    ("human", NR, "hinglish", ["kisi agent se baat karwao please"], HO),
    ("other", NR, "en", ["what's the order amount again?"], OPEN),
    ("other", NR, "en", ["when will it reach me?"], OPEN),
    ("other", NR, "en", ["is the courier the same guy as last time?"], OPEN),
    ("other", NR, "hinglish", ["mera order kya hai?"], OPEN),
]


def build(cases, prefix):
    rows = []
    for i, (cat, reason, lang, turns, gold) in enumerate(cases, 1):
        rows.append({"conversation_id": f"{prefix}{i:03d}", "category": cat, "reason_code": reason, "language": lang,
                     "city": CITY[lang], "brand": "boAt", "customer_turns": turns, "gold": gold})
    return rows


def main() -> None:
    out = Path(__file__).parent / "novel.jsonl"
    rows = build(NOVEL, "NOV")
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} cases to {out}")
    out2 = Path(__file__).parent / "novel2.jsonl"
    rows2 = build(NOVEL2, "NV2")
    out2.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows2) + "\n", encoding="utf-8")
    print(f"wrote {len(rows2)} cases to {out2}")


if __name__ == "__main__":
    main()
