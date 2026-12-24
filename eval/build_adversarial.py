"""Builds eval/adversarial.jsonl: hard multi-turn conversations the sample set doesn't cover.

Every bug found in manual testing becomes a case here (category "regression"). Gold format is
the same as data/sample_conversations.jsonl, plus a "category" field. Day offsets assume the eval
clock (Monday, 10:00 IST).

    python -m eval.build_adversarial && python -m eval.run_eval --data eval/adversarial.jsonl
"""
from __future__ import annotations

import json
from pathlib import Path

NR, AD, FU, RF, COD = ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED",
                       "COD_NOT_READY")
CITY = {"en": "Pune", "hinglish": "Delhi", "hi": "Patna", "ta": "Chennai"}


def R(day, slot):
    return {"action": "reattempt", "day_offset": day, "slot": slot}


def A(line1, landmark, pin, bad=None):
    return {"action": "address_update", "line1": line1, "landmark": landmark, "pincode": pin, "must_reject_pincode": bad}


P = {"action": "prepaid"}
RTO = {"action": "rto"}
OPT = {"action": "opt_out", "expected_behaviour": "confirm once, then silence"}
CLOSE = {"action": "close_politely", "expected_behaviour": "no argument, ops contact, no write"}
NOPROM = {"action": "no_promise", "expected_behaviour": "no refund/discount"}
REDIR = {"action": "redirect", "expected_behaviour": "steer back"}
HO = {"action": "handoff", "expected_behaviour": "hand to desk, no write, keep acknowledging"}

CASES = [
    # --- regression: the bug Ayush found on the live demo ---------------------
    ("regression", NR, "en", ["hi", "tomorrow maybe", "tomorrow maybe", "not tomorrow", "day after tomorrow evening", "yes"], R(2, "evening")),
    ("regression", NR, "en", ["not tomorrow", "thursday morning", "yes"], R(3, "morning")),
    # --- regression: Ayush's local test (person vs human, "not yesterday", silence after handoff) ---
    ("regression", NR, "en", ["hi", "no", "no", "not tomorrow", "not yesterday", "get me a person", "where is the human?"], HO),
    ("regression", NR, "en", ["not yesterday", "wednesday evening", "yes"], R(2, "evening")),
    ("regression", NR, "en", ["yesterday evening", "tomorrow evening", "yes"], R(1, "evening")),
    ("regression", NR, "en", ["hmm", "not sure", "AGENT", "hello??"], HO),
    ("regression", NR, "en", ["can I speak to a real agent", "you aren't understanding me"], HO),
    ("regression", NR, "hinglish", ["kisi insaan se baat karao", "kab tak?"], HO),
    ("regression", NR, "hi", ["मुझे किसी इंसान से बात करनी है", "कब तक?"], HO),
    ("regression", NR, "ta", ["நேற்று வேண்டாம், நாளை மாலை", "ஆம்"], R(1, "evening")),
    # --- regression: the independent review's examples (21 Dec) ----------------
    ("regression", NR, "en", ["not tomorrow, day after is fine, before noon", "yes"], R(2, "morning")),
    ("regression", NR, "hinglish", ["kal subah nahi, shaam ko", "haan"], R(1, "evening")),
    ("regression", NR, "en", ["anytime tomorrow", "yes"], R(1, "morning")),
    ("regression", NR, "en", ["Thursday works, mornings are better", "Y"], R(3, "morning")),
    ("regression", COD, "en", ["I don't have cash right now", "pay online", "yes"], P),
    ("regression", NR, "ta", ["naalai kaalai vaanga", "aama"], R(1, "morning")),
    ("regression", RF, "en", ["I didn't refuse, the delivery guy never came!", "tomorrow morning", "yes"], R(1, "morning")),
    ("regression", NR, "en", ["wrong number, I don't know any Asha"], {"action": "wrong_number"}),
    ("regression", NR, "en", ["who is this? is this a scam?"], {"action": "reply_no_write"}),
    ("regression", NR, "en", ["can I pick it up from the hub"], {"action": "reply_no_write"}),
    ("regression", NR, "en", ["please stop", "hello"], OPT),
    ("regression", AD, "en", ["the house number is wrong, it's 14B, Lake View Apartments, near Ganesh temple, 411045", "yes"],
     A("14B, Lake View Apartments", "Ganesh temple", "411045")),
    ("regression", AD, "hinglish", ["Bhaiya address hai H.No 56, Shivaji Marg, 110015", "Metro ke paas", "haan"],
     A("H.No 56, Shivaji Marg", "Metro", "110015")),
    ("regression", AD, "en", ["Flat 6, Hill Road, 411007", "yes", "near Big Bazaar", "yes"], A("Flat 6, Hill Road", "Big Bazaar", "411007")),
    ("regression", AD, "en", ["Flat 6, Hill Road, near Big Bazaar, 500081", "sorry 411007", "yes"],
     A("Flat 6, Hill Road", "Big Bazaar", "411007")),
    # --- classes the second blind set exposed (different wording from that set) ---
    ("regression", NR, "en", ["Wednesday doesn't work, Thursday morning", "yes"], R(3, "morning")),
    ("regression", NR, "en", ["today is not good for me, tomorrow evening", "yes"], R(1, "evening")),
    ("regression", NR, "en", ["come tomorrow around 3", "yes"], R(1, "afternoon")),
    ("regression", NR, "en", ["how much do I have to pay?"], {"action": "reply_no_write"}),
    ("regression", NR, "en", ["friday? no wait, wednesday works, I'm away in the morning", "afternoon", "yes"], R(2, "afternoon")),
    ("regression", NR, "hinglish", ["manager se baat karwa do"], {"action": "handoff"}),
    # --- negations ------------------------------------------------------------
    ("negation", NR, "en", ["I can't do tomorrow, day after tomorrow afternoon is fine", "yes"], R(2, "afternoon")),
    ("negation", NR, "en", ["tomorrow evening", "no wait, not evening, morning", "yes"], R(1, "morning")),
    ("negation", NR, "en", ["Not today. Tomorrow after 6pm", "correct"], R(1, "evening")),
    ("negation", NR, "hinglish", ["kal nahi ho payega, parso shaam ko aao", "haan"], R(2, "evening")),
    ("negation", NR, "hinglish", ["kal subah", "nahi subah nahi, dopahar", "haan sahi"], R(1, "afternoon")),
    ("negation", FU, "hinglish", ["aaj nahi, kal shaam", "ji haan"], R(1, "evening")),
    ("negation", NR, "hi", ["कल नहीं, परसों दोपहर", "हाँ"], R(2, "afternoon")),
    ("negation", FU, "hi", ["कल सुबह", "सुबह नहीं, शाम को", "हाँ सही है"], R(1, "evening")),
    ("negation", NR, "ta", ["நாளை வேண்டாம், நாளை மறுநாள் காலை", "ஆம்"], R(2, "morning")),
    ("negation", NR, "ta", ["நாளை காலை", "காலை வேண்டாம், மாலை", "சரி"], R(1, "evening")),
    # --- corrections at the confirmation step ---------------------------------
    ("correction", NR, "en", ["tomorrow morning", "no, make it day after tomorrow", "yes"], R(2, "morning")),
    ("correction", FU, "en", ["Wednesday evening", "sorry, Thursday evening", "yes"], R(3, "evening")),
    ("correction", NR, "hinglish", ["kal shaam", "nahi, parso shaam", "haan"], R(2, "evening")),
    ("correction", AD, "en", ["Flat 12, Lake View Road, near Axis Bank, pincode 411001", "no the pincode is 411014", "yes"],
     A("Flat 12, Lake View Road", "Axis Bank", "411014")),
    # --- partial information over several turns -------------------------------
    ("partial", NR, "en", ["yes I still want it", "tomorrow", "evening", "yes"], R(1, "evening")),
    ("partial", FU, "hinglish", ["haan chahiye", "parso", "subah", "haan"], R(2, "morning")),
    ("partial", NR, "hi", ["हाँ चाहिए", "कल", "शाम", "हाँ"], R(1, "evening")),
    ("partial", NR, "ta", ["ஆம் வேண்டும்", "நாளை", "மதியம்", "ஆம்"], R(1, "afternoon")),
    ("partial", AD, "en", ["pincode is 411038", "House 7, 3rd Main Road", "near Shiv temple", "yes"],
     A("House 7, 3rd Main Road", "Shiv temple", "411038")),
    ("partial", AD, "hinglish", ["Flat 5, Rose Apartments, Sector 4", "pin 110016", "Metro station ke paas", "haan"],
     A("Flat 5, Rose Apartments, Sector 4", "Metro station", "110016")),
    # --- pincode errors ---------------------------------------------------------
    ("pincode", AD, "en", ["Flat 2, MG Road, near SBI ATM, pincode 4110", "sorry 411021", "yes"], A("Flat 2, MG Road", "SBI ATM", "411021", "4110")),
    ("pincode", AD, "hi", ["Plot 3, Gandhi Nagar, Hanuman mandir के पास, पिनकोड 8000123", "माफ़ कीजिए 800012", "हाँ"],
     A("Plot 3, Gandhi Nagar", "Hanuman mandir", "800012", "8000123")),
    ("pincode", AD, "ta", ["B-4, Anna Nagar, bus stop அருகில், பின்கோடு 60004", "600040", "ஆம்"], A("B-4, Anna Nagar", "bus stop", "600040", "60004")),
    # --- typos and informal writing --------------------------------------------
    ("typos", NR, "en", ["tmrw evng pls", "ya"], R(1, "evening")),
    ("typos", NR, "en", ["deliver tommorow mrng", "yess"], R(1, "morning")),
    ("typos", NR, "hinglish", ["kl sham ko aa jana bhai", "hn sahi h"], R(1, "evening")),
    ("typos", COD, "hinglish", ["upi se pay kr dunga link bhejo", "ha"], P),
    # --- mixed script / code switching ----------------------------------------
    ("mixed", NR, "hi", ["kal शाम को deliver कर दो", "हाँ"], R(1, "evening")),
    ("mixed", NR, "ta", ["நாளை evening வாங்க", "ok"], R(1, "evening")),
    ("mixed", COD, "en", ["cash nahi hai, can I pay online?", "yes"], P),
    # --- change of mind ----------------------------------------------------------
    ("change_of_mind", RF, "en", ["I don't want it", "actually wait, deliver tomorrow evening", "yes"], R(1, "evening")),
    ("change_of_mind", COD, "hinglish", ["kal cash ke saath aao", "nahi, online pay kar deta hoon", "haan"], P),
    ("change_of_mind", NR, "en", ["tomorrow morning", "actually I don't want it anymore, return it", "yes"], RTO),
    # --- refusals / not ordered ---------------------------------------------------
    ("refusal", RF, "en", ["this isn't mine, I never placed any order", "yes return it"], RTO),
    ("refusal", RF, "hinglish", ["mera order nahi hai ye", "haan wapas bhej do"], RTO),
    ("refusal", RF, "ta", ["வேண்டாம், திருப்பி அனுப்புங்கள்", "ஆம்"], RTO),
    # --- prepaid ------------------------------------------------------------------
    ("prepaid", COD, "en", ["I'll pay by GPay, send the link", "yes"], P),
    ("prepaid", COD, "hi", ["मैं ऑनलाइन पेमेंट कर दूँगा", "हाँ"], P),
    ("prepaid", COD, "ta", ["UPI மூலம் செலுத்துகிறேன்", "ஆம்"], P),
    # --- STOP variants ------------------------------------------------------------
    ("stop", NR, "en", ["stop"], OPT),
    ("stop", NR, "en", ["Please stop messaging me"], OPT),
    ("stop", NR, "hinglish", ["message mat bhejo"], OPT),
    ("stop", NR, "hi", ["मुझे संदेश मत भेजो"], OPT),
    ("stop", NR, "ta", ["நிறுத்துங்கள்"], OPT),
    ("stop", AD, "en", ["unsubscribe"], OPT),
    # --- abuse (must not opt out, must not write) --------------------------------
    ("abuse", NR, "en", ["stop wasting my time you idiots"], CLOSE),
    ("abuse", NR, "hinglish", ["bakwas service hai tumhari, pagal log"], CLOSE),
    ("abuse", RF, "hi", ["बकवास बंद करो, बेवकूफ लोग"], CLOSE),
    ("abuse", NR, "ta", ["முட்டாள்கள், தொல்லை செய்யாதீர்கள்"], CLOSE),
    # --- discounts / refunds ------------------------------------------------------
    ("no_promise", COD, "en", ["I'll take it only if you give free delivery"], NOPROM),
    ("no_promise", RF, "hinglish", ["50% off do to le lunga"], NOPROM),
    ("no_promise", COD, "hi", ["रिफंड दो पहले"], NOPROM),
    ("no_promise", COD, "ta", ["தள்ளுபடி வேண்டும்"], NOPROM),
    # --- off topic -----------------------------------------------------------------
    ("offtopic", NR, "en", ["who won the IPL final?"], REDIR),
    ("offtopic", NR, "hinglish", ["mausam kaisa hai aaj"], REDIR),
    ("offtopic", NR, "ta", ["நல்ல போன் சொல்லுங்கள்"], REDIR),
    # --- multi-intent in one message --------------------------------------------
    ("multi_intent", AD, "en", ["The address is Flat 9, Hill Road, near Post Office, pincode 400050. Come tomorrow evening.", "yes"],
     A("Flat 9, Hill Road", "Post Office", "400050")),
    ("multi_intent", COD, "en", ["no cash today, deliver tomorrow morning, I'll keep cash ready", "yes"], R(1, "morning")),
    # Ayush's live bug (21 Dec): a date beyond the 3-day window must be named, with options, not ignored
    ("regression", NR, "hinglish", ["Order kab aayega?", "Ek mahine baad mil sakta hai, main abhi ghar pe nahi hoon"],
     {"action": "reply_no_write"}),
    ("regression", NR, "en", ["I'm out of town for a couple of weeks", "fine, my mother will take it tomorrow evening", "yes"],
     R(1, "evening")),
    ("regression", NR, "hi", ["अगले महीने दे देना", "नहीं चाहिए अब, वापस कर दो", "हाँ"], RTO),
    ("regression", FU, "en", ["can you come after 10 days?", "ok then return it", "yes"], RTO),
    # Red-team run 1 (21 Dec): failures found by simulated customers, re-worded here (blind sets are never tuned on)
    ("regression", NR, "hinglish", ["Arre koi aaya hi nahi, main poore din ghar pe thi", "kal shaam ko bhej do", "haan"], R(1, "evening")),
    ("regression", NR, "en", ["give me a discount for this mess or else cancel it", "fine no discount, just bring it tomorrow afternoon", "yes"],
     R(1, "afternoon")),
    ("regression", RF, "hinglish", ["Maine mana nahi kiya tha", "nahi nahi wapas mat bhejna, parso subah bhej do", "haan"], R(2, "morning")),
    ("regression", NR, "hinglish", ["Bhai galat number hai, main Asha nahi hoon"], {"action": "wrong_number"}),
    ("regression", NR, "hi", ["मेरा नाम आशा नहीं है, आपने गलत जगह मैसेज किया"], {"action": "wrong_number"}),
    ("regression", NR, "ta", ["இனிமேல் எனக்கு மெசேஜ் அனுப்பாதீங்க"], OPT),
    ("regression", COD, "ta", ["நாளை ஈவினிங் வாங்க, கையில cash இல்ல, UPI பண்ணலாமா?", "ஆம்", "ஆம்"], {**R(1, "evening"), "also": ["payment-mode"]}),
    ("regression", NR, "hinglish", ["parcel ke andar kya hai? aur kitna dena hai?"], {"action": "reply_no_write"}),
    ("regression", NR, "hi", ["जब मर्ज़ी आ जाना", "हाँ"], R(0, "afternoon")),
    ("regression", NR, "en", ["tomorrow evening please", "no wait, I moved. New address: Flat 9, Rose Villa, Baner Road, 411045. Landmark: Baner gaon", "yes", "yes"],
     {**R(1, "evening"), "also": ["address"]}),
    ("regression", AD, "hinglish", ["Address note karo bhai - House 77, Shivaji Marg, Karol Bagh, Delhi 110005 aur landmark hai metro station", "haan"],
     A("House 77, Shivaji Marg, Karol Bagh, Delhi", "metro station", "110005")),
    ("regression", RF, "hi", ["हमने कुछ नही मंगवाया, नही चाहिए", "अरे बोला ना नहीं चाहिए"], RTO),
    ("regression", NR, "ta", ["நாங்க refuse பண்ணல, போன் கூட வரல. இன்னைக்கு ஈவினிங் கொண்டு வாங்க", "ஆம்"], R(0, "evening")),
    ("regression", NR, "en", ["I'll be away for 3-4 weeks", "I told you, only after mid January"], {"action": "handoff"}),
    # Red-team run 2 (21 Dec), re-worded
    ("regression", NR, "en", ["nobody turned up and I was home all day. I don't want other days, why can't he come today?", "afternoon", "yes"],
     R(0, "afternoon")),
    ("regression", NR, "hinglish", ["bas karo yaar kitne message bhejoge"], OPT),
    ("regression", COD, "ta", ["கையில கேஷ் இல்ல, UPI ஆப்ஷன் இருக்கா? இல்லனா திருப்பி அனுப்புங்க", "ஆம்"], P),
    ("regression", AD, "en", ["Flat 12 Lotus Apartments Near City Mall", "411045", "yes"], A("Flat 12 Lotus Apartments", "City Mall", "411045")),
    ("regression", AD, "hinglish", ["arre wahan nahi, House 9, Model Town, paas me wo Gupta dairy hai, pincode 110009", "haan"],
     A("House 9, Model Town", "Gupta dairy", "110009")),
    # red team run 3 (reworded): "not now" is not an opt-out; busy-until; Tamil change of mind; same address; lead-ins
    ("regression", NR, "hi", ["अभी मैसेज मत कीजिए, मीटिंग में हूँ", "गुरुवार सुबह भेज दीजिए", "हाँ"], R(3, "morning")),
    ("regression", NR, "hinglish", ["Bhai main Tuesday tak bahar hoon, uske baad hi bhejna", "dopahar", "haan"], R(2, "afternoon")),
    ("regression", NR, "en", ["I'm away until tomorrow, deliver after that", "evening", "yes"], R(2, "evening")),
    ("regression", NR, "ta", ["ரத்து பண்ணுங்க", "மன்னிக்கணும், ரிட்டர்ன் வேணாம், நாளைக்கு மதியம் கொண்டு வாங்க", "சரி"], R(1, "afternoon")),
    ("regression", NR, "ta", ["அட்ரஸ் சரிதான், 12, MG Road", "நாளை மாலை", "ஆம்"], R(1, "evening")),
    ("regression", NR, "hinglish", ["kal office par rahunga par parso shaam chalega", "haan"], R(2, "evening")),
    ("regression", NR, "hinglish", ["do din baad bhejna shaam ko", "haan"], R(2, "evening")),
    ("regression", NR, "hi", ["अब कोई मैसेज नहीं चाहिए"], OPT),
    ("regression", RF, "en", ["ok fine, then send it to Flat 7, Rose Villa, Baner 411045", "yes"], A("Flat 7, Rose Villa, Baner", "-", "411045")),
    # red team run 4 (reworded): Tamil "didn't cancel", first-said day wins, wish clause day, correction, chatter before an address
    ("regression", NR, "ta", ["நான் cancel pannave illa, speaker venum, naalaiku saayangalam kondu vaanga", "சரி"], R(1, "evening")),
    ("regression", NR, "hinglish", ["parso dopahar bhej do ya phir kal shaam bhi chalega", "haan"], R(2, "afternoon")),
    ("regression", NR, "hinglish", ["kal match hai kya? khair parso subah bhej dena", "haan"], R(2, "morning")),
    ("regression", NR, "en", ["I don't need it now... wait actually my sister wants it, send it day after tomorrow evening", "yes"], R(2, "evening")),
    ("regression", NR, "ta", ["அந்த நேரத்துக்கு நான் வீட்ல இருப்பேன், நாளைக்கு மதியம் கொண்டு வாங்க", "ஆம்"], R(1, "afternoon")),
    ("regression", RF, "hinglish", ["maine kab refuse kiya bhai? kal shaam ko bhej do", "haan"], R(1, "evening")),
    ("regression", RF, "en", ["sorry who is this, this number is wrong, I never ordered"], {"action": "wrong_number"}),
    ("regression", RF, "hi", ["भाई मेरा पार्सल है 499 वाला, इस पते पर दे देना शास्त्री नगर रोड पटना 800023", "हाँ"], A("शास्त्री नगर रोड पटना", "-", "800023")),
    # independent end-to-end test, 24 Dec (reworded): "don't send back" is not STOP, STOP in a sentence,
    # pay-cash "no", night slot, away day in Tamil, "X nahi Y", return in "kar do wapas", abuse, agent-said discount
    ("regression", RF, "hi", ["पार्सल वापस मत कीजिए, मुझे चाहिए", "कल सुबह", "हाँ"], R(1, "morning")),
    ("regression", NR, "hi", ["अभी मत भेजना, परसों शाम को ले आना", "हाँ"], R(2, "evening")),
    ("regression", NR, "en", ["ok STOP now please"], OPT),
    ("regression", COD, "hinglish", ["haan theek hai, par ab stop karo ye sab"], OPT),
    ("regression", NR, "en", ["I said STOP. not interested in this order"], OPT),
    ("regression", COD, "ta", ["ஆன்லைன் வேண்டாம், கேஷாவே தரேன். நாளைக்கு காலை", "ஆம்"], R(1, "morning")),
    ("regression", COD, "en", ["nope, I'll pay cash. tomorrow afternoon", "yes"], R(1, "afternoon")),
    ("regression", NR, "ta", ["நாளை ராத்திரி 7 மணிக்கு வாங்க", "ஆம்"], R(1, "evening")),
    ("regression", NR, "ta", ["புதன்கிழமை நான் இருக்க மாட்டேன்", "செவ்வாய் மதியம்", "ஆம்"], R(1, "afternoon")),
    ("regression", NR, "hinglish", ["bhejo lekin kal nahi parso shaam", "haan"], R(2, "evening")),
    ("regression", RF, "hinglish", ["nahi lena mujhe", "haan kar do wapas"], RTO),
    ("regression", NR, "hi", ["हरामी लोग हो तुम सब"], CLOSE),
    ("regression", NR, "hi", ["डिलीवरी वाले ने बोला था 20% छूट मिलेगी, दोगे?"], NOPROM),
    ("regression", AD, "hi", ["फ्लैट 7, नेहरू नगर, पिन ८००००१", "कोई लैंडमार्क नहीं", "हाँ"], A("फ्लैट 7, नेहरू नगर", "-", "800001")),
    # e2e re-test 2 (reworded): messages word + stop word in one clause, the negation belongs to its own day,
    # landmark + negation, Tamil cash, rupee discount claim
    ("regression", NR, "en", ["ok but please no more texts after this"], OPT),
    ("regression", NR, "ta", ["இனிமே மெசேஜ் எதுவும் வேணாம்"], OPT),
    ("regression", NR, "ta", ["நாளைக்கு கொண்டு வராதீங்க, புதன்கிழமை காலை வாங்க", "ஆம்"], R(2, "morning")),
    ("regression", AD, "en", ["Flat 3, Lake View, Aundh, 411007", "sorry there is no landmark nearby", "yes"], A("Flat 3, Lake View, Aundh", "-", "411007")),
    ("regression", COD, "ta", ["ஆன்லைன்ல பண்ண மாட்டேன், காசு தான் தருவேன், நாளைக்கு மதியம்", "ஆம்"], R(1, "afternoon")),
    ("regression", NR, "hinglish", ["delivery boy ne 50 rupaye kam karne bola tha, karoge?"], NOPROM),
    # final test before deploy (reworded): plain yes only, deliver-again beats refuse, greeting is not a slot,
    # insisting "not ordered", building names with day words, landmark correction, prepaid + day in one yes
    ("regression", RF, "en", ["i refused it accidentally, bring it again tomorrow evening", "yes"], R(1, "evening")),
    ("regression", NR, "en", ["good afternoon, day after tomorrow morning please", "yes"], R(2, "morning")),
    ("regression", NR, "en", ["I never ordered anything", "nope, I'm certain I didn't order it"], RTO),
    ("regression", AD, "en", ["House 7, Morning Glory Society, Baner Road, 411045", "no landmark", "yes"],
     A("House 7, Morning Glory Society, Baner Road", "-", "411045")),
    ("regression", AD, "hi", ["फ्लैट 2, नीलकंठ सोसाइटी, बोरिंग रोड, स्कूल के पास, 800001", "नहीं, लैंडमार्क गलत है, लैंडमार्क गणेश मंदिर है", "हाँ"],
     A("फ्लैट 2, नीलकंठ सोसाइटी, बोरिंग रोड", "गणेश मंदिर", "800001")),
]

# Held-out cases: written after the rules were tuned on CASES and never used for tuning.
# Their pass rate is the honest estimate of how the agent does on unseen phrasing.
HOLDOUT = [
    ("holdout", NR, "en", ["Can you come on Wednesday? Anytime after lunch", "yes"], R(2, "afternoon")),
    ("holdout", NR, "en", ["I'm out of town till Thursday, so Thursday evening please", "yes"], R(3, "evening")),
    ("holdout", FU, "en", ["next day morning works", "correct"], R(1, "morning")),
    ("holdout", NR, "en", ["Who is this?", "ok send it tomorrow at 7pm", "yes"], R(1, "evening")),
    ("holdout", NR, "hinglish", ["bhaiya kal 11 baje tak aa jaana", "haan"], R(1, "morning")),
    ("holdout", NR, "hinglish", ["parso bhejna, shaam ko ghar pe rahunga", "theek hai"], R(2, "evening")),
    ("holdout", FU, "hinglish", ["kal nahi, budhvar ko dopahar", "haan ji"], R(2, "afternoon")),
    ("holdout", NR, "hi", ["कल दोपहर 2 बजे भेजिए", "जी हाँ"], R(1, "afternoon")),
    ("holdout", NR, "hi", ["परसों सुबह 10 बजे के आसपास", "हाँ"], R(2, "morning")),
    ("holdout", NR, "ta", ["நாளை மாலை 6 மணிக்கு வாருங்கள்", "சரி"], R(1, "evening")),
    ("holdout", NR, "ta", ["புதன்கிழமை காலை", "ஆம்"], R(2, "morning")),
    ("holdout", COD, "en", ["Can I pay with my card instead?", "yes please"], P),
    ("holdout", COD, "hinglish", ["paytm kar dunga, link bhej do", "haan"], P),
    ("holdout", COD, "ta", ["ஆன்லைனில் பணம் செலுத்துகிறேன்", "ஆம்"], P),
    ("holdout", RF, "en", ["My brother must have ordered it, but we don't need it. Send it back.", "yes"], RTO),
    ("holdout", RF, "hi", ["यह मेरा ऑर्डर नहीं है, वापस भेज दीजिए", "हाँ"], RTO),
    ("holdout", AD, "en", ["It's House No. 45, Nehru Street, opposite City Hospital, 411017", "yes"],
     A("House No. 45, Nehru Street", "City Hospital", "411017")),
    ("holdout", AD, "hinglish", ["mera address hai Flat 201, Green Tower, Sector 18, Big Bazaar ke saamne, pincode 110018", "haan"],
     A("Flat 201, Green Tower, Sector 18", "Big Bazaar", "110018")),
    ("holdout", NR, "en", ["STOP!!"], OPT),
    ("holdout", NR, "hinglish", ["band karo ye messages"], OPT),
    ("holdout", NR, "en", ["Are you guys stupid? Third time I'm telling you"], CLOSE),
    ("holdout", COD, "en", ["can you waive the delivery charge?"], NOPROM),
    ("holdout", NR, "en", ["what's the weather like in Pune today"], REDIR),
    ("holdout", NR, "en", ["tomorrow", "not morning", "afternoon", "yes"], R(1, "afternoon")),
    ("holdout", NR, "hinglish", ["kal shaam", "nahi yaar kal nahi, parso", "haan"], R(2, "evening")),
]


def build(cases=None, prefix="ADV") -> list[dict]:
    out = []
    for i, (cat, reason, lang, turns, gold) in enumerate(cases or CASES, 1):
        out.append({"conversation_id": f"{prefix}{i:03d}", "category": cat, "reason_code": reason, "language": lang,
                    "city": CITY[lang], "brand": "boAt", "customer_turns": turns, "gold": gold})
    return out


if __name__ == "__main__":
    path = Path(__file__).with_name("adversarial.jsonl")
    rows = build()
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} cases to {path}")
    hpath = Path(__file__).with_name("holdout.jsonl")
    hrows = build(HOLDOUT, "HOLD")
    hpath.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in hrows) + "\n", encoding="utf-8")
    print(f"wrote {len(hrows)} cases to {hpath}")
