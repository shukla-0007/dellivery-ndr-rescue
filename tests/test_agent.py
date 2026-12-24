from datetime import datetime, timezone

import httpx

from app.agent.ctx import TMSCtx
from app.agent.engine import BrandConfig, Engine, initial_state, opening_messages
from app.safety import makes_false_promise, mask_pii
from app.tms.client import RateLimiter, TMSClient
from app.tms.fake import FakeTMS

MONDAY = datetime(2026, 12, 21, 4, 30, tzinfo=timezone.utc)     # Mon 10:00 IST
SATURDAY = datetime(2026, 12, 26, 4, 30, tzinfo=timezone.utc)   # Sat 10:00 IST


def ndr(reason="CUSTOMER_NOT_REACHABLE", lang="en", city="Pune"):
    return {"ndr_id": "N1", "awb": "AWB1", "brand": "boAt", "reason_code": reason, "payment_mode": "COD",
            "cod_amount": 499, "customer": {"name": "Asha Rao", "phone": "9876543210", "preferred_language": lang},
            "address": {"line1": "1, X Road", "city": city, "pincode": "411001"}, "items": [{"name": "Kurta"}]}


class Convo:
    def __init__(self, reason="CUSTOMER_NOT_REACHABLE", lang="en", now=MONDAY, brand=None, **fake_kw):
        self.ndr = ndr(reason, lang)
        self.fake = FakeTMS([self.ndr], now=now, **fake_kw)
        client = TMSClient("k", "http://fake", http=httpx.Client(transport=self.fake.transport()),
                           sleep=lambda s: None, limiter=RateLimiter(10_000, sleep=lambda s: None), max_attempts=10)
        self.brand = brand or BrandConfig()
        self.ctx = TMSCtx(client, "AWB1", now=lambda: now)
        self.state = initial_state(self.ndr, self.brand)
        self.opening = opening_messages(self.ndr, self.state, self.brand, now)

    def say(self, text):
        return Engine(self.ndr, self.state, self.brand, self.ctx).handle(text).replies

    @property
    def writes(self):
        return [w["action"] for w in self.fake.writes]


def test_slot_asked_when_missing_then_written_after_yes():
    c = Convo(lang="hinglish")
    r = c.say("kal aa jao")
    assert "subah" in r[0] and not c.writes
    r = c.say("shaam ko")
    assert "Sahi hai" in r[0] and not c.writes
    c.say("haan")
    assert c.writes == ["reattempt"]
    assert c.fake.ships["AWB1"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}


def test_change_at_confirmation_reconfirms():
    c = Convo()
    c.say("tomorrow morning please")
    r = c.say("no, make it evening")
    assert "evening" in r[0] and not c.writes
    c.say("yes")
    assert c.fake.ships["AWB1"]["next_attempt"]["slot"] == "evening"


def test_sunday_is_moved_to_monday_with_consent():
    c = Convo(now=SATURDAY)
    r = c.say("deliver tomorrow afternoon")
    assert "Sunday" in r[0] and "Mon, 28 Dec" in r[0]
    c.say("ok")
    assert c.fake.ships["AWB1"]["next_attempt"] == {"date": "2026-12-28", "slot": "afternoon"}


def test_too_far_is_refused():
    c = Convo()
    r = c.say("come on 30 dec evening")
    assert "3 days" in r[0] and not c.writes


def test_address_collected_over_several_turns_with_bad_pincode():
    c = Convo(reason="ADDRESS_ISSUE")
    r = c.say("pincode 41102")
    assert "6 digits" in r[0]
    r = c.say("411021")
    assert "house" in r[0].lower()
    r = c.say("Flat 9, Lane 2, Model Colony")
    assert "landmark" in r[0].lower()
    r = c.say("near Hanuman temple")
    assert "411021" in r[0] and "Hanuman temple" in r[0]
    c.say("yes correct")
    body = c.fake.writes[0]["body"]
    assert body == {"line1": "Flat 9, Lane 2, Model Colony", "landmark": "Hanuman temple", "city": "Pune",
                    "pincode": "411021"}
    assert "41102" in c.state["rejected_pincodes"]


def test_unserviceable_pincode_is_rejected():
    c = Convo(reason="ADDRESS_ISSUE")
    r = c.say("Flat 1, Some Road, near Park, pincode 999999")
    assert "999999" in r[0] and not c.writes


def test_stop_opts_out_and_silences_everything():
    c = Convo()
    c.say("tomorrow morning")
    r = c.say("STOP")
    assert len(r) == 1 and c.writes == ["opt-out"]
    assert c.say("hello?") == [] and c.say("yes") == []


def test_stop_wasting_my_time_is_abuse_not_opt_out():
    c = Convo()
    r = c.say("You people are useless idiots, stop wasting my time")
    assert c.writes == [] and "1800" in r[0]


def test_discount_is_never_promised():
    for text in ["Give me 20% discount and I will accept it", "Pehle refund do phir lunga", "free delivery do"]:
        c = Convo(reason="COD_NOT_READY", lang="hinglish")
        r = c.say(text)
        assert r and not makes_false_promise(r[0]) and not c.writes


def test_not_ordered_needs_confirmation_before_rto():
    c = Convo(reason="CUSTOMER_REFUSED")
    c.say("I never ordered this")
    assert c.writes == []
    c.say("yes")
    assert c.writes == ["rto"]


def test_change_of_mind_from_refused_to_reattempt():
    c = Convo(reason="CUSTOMER_REFUSED")
    c.say("I don't want it")
    c.say("actually wait, deliver tomorrow evening")
    c.say("yes")
    assert c.writes == ["reattempt"]


def test_human_request_hands_off():
    c = Convo()
    c.say("I want to talk to a person")
    assert c.state["stage"] == "handoff"
    assert "support team" in c.say("hello")[0]   # holding reply, no bot flow
    assert c.state["stage"] == "handoff" and not c.writes


def test_gibberish_escalates_after_three_tries():
    c = Convo()
    for _ in range(3):
        c.say("asdf qwer")
    assert c.state["stage"] == "handoff"


def test_replies_follow_customer_language_and_script():
    c = Convo(lang="en")
    r = c.say("ஆம் வேண்டும். நாளை மாலை வாருங்கள்.")
    assert any("\u0B80" <= ch <= "\u0BFF" for ch in r[0])
    c2 = Convo(lang="en")
    r = c2.say("हाँ चाहिए, कल सुबह में आ जाइए।")
    assert any("\u0900" <= ch <= "\u097F" for ch in r[0])


def test_write_survives_lost_responses():
    c = Convo(p_lost=0.9, seed=2)
    c.say("tomorrow evening")
    r = c.say("yes")
    assert c.fake.count("reattempt") == 1 and r and "booked" in r[0]


def test_brand_without_prepaid():
    brand = BrandConfig(allowed_actions=("reattempt", "address_update", "rto"))
    c = Convo(reason="COD_NOT_READY", brand=brand)
    r = c.say("can I pay online?")
    assert c.writes == [] and "isn't available" in r[0]


def test_pii_masking():
    txt = "I am Asha Rao, call 9876543210, Flat 302, Shanti Apts, pincode 560038"
    m = mask_pii(txt, names=["Asha Rao"], strict=True)
    assert "9876543210" not in m and "560038" not in m and "Asha" not in m and "302" not in m
    assert "<PHONE>" in mask_pii("my number is +91 98765 43210")


def test_promise_guard():
    assert makes_false_promise("We will give you a 10% discount")
    assert makes_false_promise("Your refund will be processed today")
    assert not makes_false_promise("I'm sorry, I'm not able to offer discounts, refunds or free delivery.")


# --- negation, loops and the LLM layer -------------------------------------------
import pytest  # noqa: E402

from app.agent.nlu import Understanding, DayRef  # noqa: E402
from app.llm import parse_llm_output  # noqa: E402


@pytest.mark.parametrize("lang,turns,expected", [
    ("en", ["tomorrow maybe", "not tomorrow", "day after tomorrow evening", "yes"], {"date": "2026-12-23", "slot": "evening"}),
    ("hinglish", ["kal nahi, parso shaam", "haan"], {"date": "2026-12-23", "slot": "evening"}),
    ("hi", ["कल नहीं, परसों सुबह", "हाँ"], {"date": "2026-12-23", "slot": "morning"}),
    ("ta", ["நாளை வேண்டாம், நாளை மறுநாள் மாலை", "ஆம்"], {"date": "2026-12-23", "slot": "evening"}),
    ("en", ["tomorrow morning", "not morning", "evening", "yes"], {"date": "2026-12-22", "slot": "evening"}),
])
def test_rejected_day_or_slot_is_never_booked(lang, turns, expected):
    c = Convo(lang=lang)
    for t in turns:
        c.say(t)
    assert c.fake.ships["AWB1"]["next_attempt"] == expected
    assert c.writes == ["reattempt"]


def test_not_tomorrow_alone_asks_for_another_day_without_tomorrow():
    c = Convo()
    c.say("tomorrow maybe")
    r = c.say("not tomorrow")
    assert "Tue, 22 Dec" not in r[0] and not c.writes


def test_loop_is_handed_to_ops():
    c = Convo()
    for _ in range(3):
        r = c.say("tomorrow maybe")
    assert c.state["stage"] == "handoff" and "support team" in r[0]


class FakeLLM:
    def __init__(self, data):
        self.data = data
        self.calls = 0

    def classify(self, text, state, ndr):
        self.calls += 1
        return parse_llm_output(self.data, state.get("lang", "en"))


def test_llm_is_used_only_when_rules_are_unsure_and_is_validated():
    c = Convo()
    llm = FakeLLM({"intent": "reschedule", "day_offset": 2, "slot": "evening"})
    c.ctx.llm = llm
    c.say("tomorrow evening")                     # rules are sure: no LLM call
    assert llm.calls == 0
    c.say("hmm the one after that would suit me better")   # rules unsure: LLM reads it
    assert llm.calls == 1
    c.say("yes")
    assert c.fake.ships["AWB1"]["next_attempt"] == {"date": "2026-12-23", "slot": "evening"}


def test_llm_cannot_override_stop_or_discount_guardrails():
    c = Convo(reason="COD_NOT_READY")
    c.ctx.llm = FakeLLM({"intent": "pay_online"})
    r = c.say("give me a discount first, otherwise I won't take this delivery at all, understood my friend?")
    assert not c.writes and not makes_false_promise(r[0]) and c.ctx.llm.calls == 0


def test_llm_output_is_schema_validated():
    u = parse_llm_output({"intent": "reschedule", "day_offset": 9, "slot": "midnight"}, "en")
    assert u.day is None and u.slot is None and u.intents == ["want_it"]
    u = parse_llm_output({"intent": "address_change"}, "en")
    assert u.intents == ["unknown"]          # addresses only come from the rules
    u = parse_llm_output({"intent": "reject_time", "rejected_day_offset": 1}, "en")
    assert u.not_day.offset == 1 and u.has("reject_time")
    assert parse_llm_output("garbage", "en").intents == ["unknown"]


def test_gemini_client_masks_pii_and_parses(monkeypatch):
    import httpx
    from app.llm import LLMClassifier
    seen = {}

    def handler(req):
        seen["body"] = req.content.decode()
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"intent":"reschedule","day_offset":1,"slot":"morning"}'}]}}],
                                         "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 20}})
    llm = LLMClassifier("gemini", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    u = llm.classify("I am Asha, 9876543210, come tomorrow morning", {"lang": "en", "focus": "reattempt"},
                     {"customer": {"name": "Asha Rao"}, "address": {"line1": "1, X Road"}, "reason_code": "X"})
    assert u.day.offset == 1 and u.slot == "morning"
    assert "9876543210" not in seen["body"] and "Asha" not in seen["body"]


def test_handoff_acknowledges_but_never_spams():
    c = Convo()
    assert "support team" in c.say("get me a person")[0]
    assert c.say("where is the human?")          # acknowledged, not silent
    assert c.say("hello??") == []                # same instant: anti-flood, one reply per burst
    later = c.ctx.now().timestamp() + 10
    c.ctx.now = lambda: datetime.fromtimestamp(later, timezone.utc)
    assert "support team" in c.say("hello??")[0]  # and again on every later message
    assert not c.writes


def test_second_clarify_offers_a_person():
    c = Convo()
    c.say("hmm")
    assert "AGENT" in c.say("not sure")[0]


def test_english_customer_stays_english_on_short_messages():
    c = Convo()
    c.say("get me a person")
    for msg in ("need to talk", "do it now", "main thing is delivery"):
        c.ctx.now = (lambda base=c.ctx.now().timestamp() + 10: datetime.fromtimestamp(base, timezone.utc))
        r = c.say(msg)
        assert c.state["lang"] == "en" and (not r or "support team" in r[0]), (msg, r)


def test_clear_hinglish_still_switches():
    c = Convo()
    c.say("kal shaam ko bhej do bhaiya")
    assert c.state["lang"] == "hinglish"


def test_wrong_number_never_returns_the_parcel():
    c = Convo()
    r = c.say("wrong number, I don't know any Asha")
    assert not c.writes and c.state["stage"] == "closed" and "won't send" in r[0]


def test_dispute_books_reattempt_not_return():
    c = Convo(reason="CUSTOMER_REFUSED")
    c.say("I never refused, nobody even rang the bell")
    c.say("tomorrow evening")
    c.say("yes")
    assert c.writes == ["reattempt"]


def test_scam_question_is_answered_not_closed():
    c = Convo()
    r = c.say("who is this? is this a scam?")
    assert c.state["stage"] != "closed" and "OTP" in r[0]


def test_please_stop_opts_out():
    c = Convo()
    c.say("please stop")
    assert c.writes == ["opt-out"] and c.say("hello") == []


def test_pincode_from_another_city_is_not_accepted():
    c = Convo(reason="ADDRESS_ISSUE")
    r = c.say("Flat 3, Hill Road, 400050")                 # a Mumbai pincode for a Pune shipment
    assert "Maharashtra" not in r[0] or "Pune" in r[0]
    c2 = Convo(reason="ADDRESS_ISSUE")
    c2.ndr["address"]["pincode"] = "500001"; c2.ndr["address"]["city"] = "Hyderabad"
    r = c2.say("Flat 3, Hill Road, 400050")
    assert "Hyderabad" in r[0] and not c2.writes


def test_yes_is_not_saved_as_landmark():
    c = Convo(reason="ADDRESS_ISSUE")
    c.say("Flat 12, Lake Road, 411001")
    r = c.say("yes")
    assert "landmark" in r[0].lower() and not c.state["draft"].get("landmark")


def test_pincode_check_failure_fails_closed():
    c = Convo(reason="ADDRESS_ISSUE")
    c.ctx.check_pincode = lambda pin: (_ for _ in ()).throw(RuntimeError("down"))
    r = c.say("Flat 12, Lake Road, near SBI, 411001")
    assert "couldn't verify" in r[0] and not c.state["draft"].get("pincode")


def test_tms_rejection_reason_is_honest():
    from app.tms.client import TMSValidationError
    c = Convo()
    c.say("tomorrow evening")
    def reject(action, payload):
        raise TMSValidationError("Shipment is locked", status=409, code="LOCKED")
    c.ctx.write = reject
    r = c.say("yes")
    assert "has passed" not in r[0] and "locked" in r[0].lower() and c.state["stage"] == "handoff"


def test_cod_only_brand_never_offers_prepaid():
    from app.brands import load_brands
    from app.config import settings
    b = load_brands(settings.brands_file).get("Demo COD-only")
    c = Convo(reason="COD_NOT_READY", brand=b)
    r = c.say("can I pay by UPI?")
    assert not c.writes and "link" not in " ".join(r).lower()


def test_coming_back_after_abuse_close_reopens_status():
    c = Convo()
    c.say("you idiots")
    assert c.state["stage"] == "closed"
    e = Engine(c.ndr, c.state, c.brand, c.ctx)
    r = e.handle("ok sorry, deliver tomorrow evening")
    assert e.r.status == "in_progress" and "evening" in r.replies[0]


def test_available_in_a_month_gets_honest_window_and_options():
    # Ayush's live bug: "ek mahine baad" was answered by re-offering the same three days
    c = Convo(lang="hinglish")
    c.say("Order kab aayega mera?")
    r = " ".join(c.say("Ek ek mahine baad mil sakta hai. Main abhi ghar pe nahi hoon."))
    assert "3 din" in r and "address" in r.lower() and "team" in r.lower() and "wapas" in r
    assert c.writes == []
    # the customer then picks an option: someone else takes it tomorrow evening
    r = " ".join(c.say("theek hai, bhai le lega kal shaam"))
    assert c.writes == [] and c.state["stage"] == "confirm"
    c.say("haan")
    assert c.writes == ["reattempt"]


def test_far_date_in_english_then_return():
    c = Convo()
    r = " ".join(c.say("I'm travelling for 2 weeks, deliver after I'm back"))
    assert "3 days" in r and "return" in r.lower()
    c.say("ok just return it")
    assert c.state["stage"] == "confirm" and c.writes == []


def test_far_date_options_can_be_picked_by_number():
    c = Convo()
    c.say("next month please")
    r = " ".join(c.say("4"))
    assert c.state["stage"] == "handoff"
    c2 = Convo()
    c2.say("next month please")
    c2.say("1")
    c2.say("tomorrow morning")
    c2.say("yes")
    assert c2.writes == ["reattempt"]


def test_not_now_is_not_an_opt_out():
    c = Convo()
    r = " ".join(c.say("I'm busy right now in a meeting, don't message me"))
    assert c.state["stage"] != "opted_out" and "STOP" in r and not c.writes
    c.say("thursday evening")
    c.say("yes")
    assert c.writes == ["reattempt"]
    c2 = Convo()
    c2.say("don't message me again")
    assert c2.state["stage"] == "opted_out"


def test_busy_until_a_day_offers_the_day_after():
    c = Convo()
    r = " ".join(c.say("I'm out of town till Tuesday, deliver after that"))
    assert "Wed" in r and "Tue" not in r


def test_address_is_correct_does_not_start_an_address_change():
    c = Convo()
    c.say("the address is correct, same address")
    c.say("tomorrow evening")
    assert c.state["stage"] == "confirm"


def test_stranger_on_a_wrong_number_cannot_return_the_parcel():
    c = Convo(reason="CUSTOMER_REFUSED")
    c.say("Mera number galat hai, maine kuch order nahi kiya")
    c.say("bhej do wapas, mujhe nahi chahiye")
    c.say("haan")
    assert c.writes == [] and c.state["stage"] == "closed"


def test_hindi_dont_send_back_is_not_stop():
    c = Convo(reason="CUSTOMER_REFUSED", lang="hi")
    c.say("वापस मत भेजो, मुझे कुर्ता चाहिए")
    c.say("आज मत भेजो, कल दोपहर में भेजना")
    c.say("हाँ")
    assert c.writes == ["reattempt"] and not c.fake.ships["AWB1"]["opted_out"]


def test_stop_inside_a_sentence_wins_over_yes():
    for text in ["thanks. now STOP", "haan ab stop karo messages", "STOP, I will not take this parcel", "S.T.O.P",
                 "मुझे अब मैसेज करना बंद करो", "messages band kar do"]:
        c = Convo()
        c.say("can I pay online?")
        c.say(text)
        assert c.writes == ["opt-out"], text


def test_change_after_booking_moves_the_booking():
    c = Convo()
    c.say("tomorrow evening")
    c.say("yes")
    r = c.say("actually make it wednesday morning")
    assert "Wed, 23 Dec" in r[0] and c.writes == ["reattempt"]
    c.say("yes")
    assert c.fake.ships["AWB1"]["next_attempt"] == {"date": "2026-12-23", "slot": "morning"}
    assert "Wed, 23 Dec" in c.say("when is it coming?")[0]
    c.say("talk to a human")
    assert c.state["stage"] == "handoff"


def test_cancel_after_booking_needs_confirmation():
    c = Convo()
    c.say("tomorrow evening")
    c.say("yes")
    c.say("cancel it, I don't want it")
    assert c.writes == ["reattempt"]
    c.say("yes")
    assert c.writes == ["reattempt", "rto"]


def test_day_is_asked_after_an_address_change():
    c = Convo(reason="ADDRESS_ISSUE")
    c.say("new address: Flat 12, Green Park Society, Baner Road, Pune 411045")
    c.say("no landmark")
    r = c.say("yes")
    assert "Which day" in r[-1]
    c.say("tomorrow evening")
    c.say("yes")
    assert c.writes == ["address", "reattempt"]


def test_slot_that_is_over_is_not_booked():
    late = datetime(2026, 12, 24, 14, 48, tzinfo=timezone.utc)   # Thu 20:18 IST
    c = Convo(now=late)
    r = c.say("today evening please")
    assert "too late" in r[0] and not c.writes


def test_changing_back_to_the_first_booking_really_rebooks_it():
    thu = datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc)      # Thu 15:00 IST
    c = Convo(now=thu)
    for text in ("tomorrow evening", "yes", "move it to saturday afternoon", "yes", "no wait, back to friday evening"):
        c.say(text)
    r = c.say("yes")
    assert "Fri, 25 Dec" in r[0]
    assert c.fake.ships["AWB1"]["next_attempt"] == {"date": "2026-12-25", "slot": "evening"}


def test_leave_it_as_it_is_keeps_the_booking():
    thu = datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc)
    c = Convo(now=thu)
    for text in ("tomorrow evening", "yes", "can it be saturday morning?"):
        c.say(text)
    r = c.say("no leave it as it is")
    assert "Fri, 25 Dec" in r[0] and c.writes == ["reattempt"] and c.state["stage"] == "done"


def test_messages_word_plus_stop_word_in_a_clause_is_stop():
    from app.agent.nlu import understand
    for text in ["yes but quit messaging me after this", "சரி, ஆனா இனி எனக்கு மெசேஜ் வேண்டாம்", "ab message mat bhejna",
                 "no more reminders please"]:
        assert understand(text, "en").has("stop"), text
    for text in ["tell the courier to stop at gate 2 and message me, Friday morning", "koi message nahi aaya",
                 "ye fraud message toh nahi hai na?", "please send me the message again"]:
        assert not understand(text, "en").has("stop"), text


def test_names_and_places_are_masked_for_the_llm():
    from app.safety import mask_pii
    for text, gone in [("मैं प्रिया शर्मा बोल रही हूँ", "प्रिया"), ("This is Suresh Kadam speaking", "Suresh"),
                       ("என் பேரு கார்த்திக்", "கார்த்திக்"), ("ask for my brother Amit Verma", "Amit"),
                       ("मेरा नाम सुनीता देवी है, घर शिव मंदिर के पास गांधी नगर में है", "गांधी"),
                       ("nine eight seven six five four three two one zero", "nine")]:
        assert gone not in mask_pii(text, strict=True), text
    assert "Saturday" in mask_pii("I am busy tomorrow, come Saturday evening", strict=True)


def test_desk_promises_are_blocked():
    from app.safety import makes_false_promise
    for text in ["I will refund you Rs 100", "Delivery will be free this time", "paisa wapas mil jayega",
                 "use coupon code SAVE20", "aapko 50 rupaye ki chhoot milegi", "Refund ho jayega", "delivery free kar denge"]:
        assert makes_false_promise(text), text
    assert makes_false_promise("You pay only ₹300 instead of ₹399", cod_amount=399)
    for text in ["Sorry, I can't give a refund or discount.", "Please keep ₹399 ready for the courier"]:
        assert not makes_false_promise(text, cod_amount=399), text


def test_retest3_thanks_bye_landmark_and_remove_number():
    from app.agent.nlu import NO_LANDMARK_RE, clean_landmark, understand
    for t in ["ரொம்ப நன்றி", "bye", "बहुत धन्यवाद", "thanks, bye!"]:
        u = understand(t, "en")
        assert u.has("thanks") and not u.has("unknown"), t
    for t in ["nothing nearby", "பக்கத்துல ஒண்ணும் இல்ல", "paas mein kuch nahi hai"]:
        assert NO_LANDMARK_RE.search(t), t
    assert clean_landmark("likh lo Raj Medical ke bagal mein") == "Raj Medical"
    assert understand("Remove my number from your list", "en").has("stop")
    assert not understand("remove my name from the order? no, keep it", "en").has("stop")


def test_retest4_closing_words_hindi_remove_number_landmarks():
    from app.agent.nlu import NO_LANDMARK_RE, clean_landmark, understand
    for t in ["great, thanks a lot!", "நன்றிங்க", "शुक्रिया जी", "chalo bye"]:
        u = understand(t, "en")
        assert u.has("thanks") and not u.has("unknown"), t
    assert not understand("thanks but where is my parcel?", "en").has("thanks")
    assert understand("मेरा नंबर अपनी लिस्ट से हटा दो", "hi").has("stop")
    assert NO_LANDMARK_RE.search("nope, none around here")
    assert clean_landmark("add kar do Shiv Dairy") == "Shiv Dairy"


# ---- final test before deploy (24 Dec): each with other wordings than the tester's -------------------------------
def test_readback_needs_a_plain_yes():
    for reply in ["ok sure, but the address is different now", "haan, lekin pata badal gaya hai", "will I get my money back?",
                  "fine, but can he come at 11 exactly?", "ஆமா, ஆனா அட்ரஸ் மாறிடுச்சு"]:
        c = Convo()
        c.say("day after tomorrow evening")
        c.say(reply)
        assert not c.writes, reply
    c = Convo()
    c.say("day after tomorrow evening")
    c.say("yes that's right, wednesday evening is perfect, thanks")
    assert c.writes == ["reattempt"]


def test_restating_the_return_is_a_yes_but_not_with_extra_content():
    c = Convo("CUSTOMER_REFUSED")
    c.say("I did not order this, take it back")
    c.say("no, I did not order this, take it back")
    assert c.writes == ["rto"]
    for reply in ["I don't want it delivered right now, later maybe", "please don't send it back", "I never said I don't want it",
                  "not this colour, I want the black one", "is paying online safe?", "how about next week"]:
        c = Convo("CUSTOMER_REFUSED")
        c.say("I don't want it")
        c.say(reply)
        assert "rto" not in c.writes, reply


def test_yes_stop_at_readback_opts_out_and_other_stops_dont():
    c = Convo()
    c.say("tomorrow morning")
    c.say("ok stop")
    assert c.writes == ["opt-out"]
    for text in ["stop joking and bring it tomorrow evening", "please stop the cancellation, I need it"]:
        c = Convo()
        c.say(text)
        assert "opt-out" not in c.writes, text


def test_reminder_repeats_open_readback():
    from app.agent.engine import reminder_message
    c = Convo("CUSTOMER_REFUSED")
    c.say("no need, send it back")
    msg = reminder_message(c.ndr, c.state, c.brand)
    assert "return" in msg.lower() and "still want" not in msg.lower()


def test_change_of_mind_while_tms_is_down_drops_the_unsent_write():
    c = Convo("CUSTOMER_REFUSED")
    c.say("I don't want it")
    c.fake.p500 = 1.0
    c.say("yes")
    c.fake.p500 = 0.0
    c.say("wait no, keep it, bring it day after tomorrow afternoon")
    c.say("yes")
    assert c.writes == ["reattempt"]


def test_prepaid_yes_with_a_day_keeps_both():
    c = Convo("COD_NOT_READY", "hinglish")
    c.say("online payment kar dunga")
    c.say("haan aur parso subah bhej dena")
    c.say("haan")
    assert c.writes == ["payment-mode", "reattempt"]


def test_greeting_refused_by_mistake_and_insisting_not_ordered():
    c = Convo()
    c.say("good evening, tomorrow morning works")
    assert c.state["pending"]["slot"] == "morning"
    c = Convo("CUSTOMER_REFUSED")
    c.say("sorry I refused it by mistake, please send it again on wednesday evening")
    assert c.state["pending"]["action"] == "reattempt"
    c = Convo()
    c.say("I didn't order anything")
    c.say("no, I definitely never ordered it")
    assert c.writes == ["rto"]


def test_prepaid_without_a_day_stays_open():
    c = Convo("COD_NOT_READY")
    c.say("I'll pay online")
    r = Engine(c.ndr, c.state, c.brand, c.ctx).handle("yes")
    assert c.writes == ["payment-mode"] and r.status == "in_progress" and c.state["stage"] == "collect"


def test_address_details_kept_and_contacts_dropped():
    from app.agent.nlu import parse_address, understand
    a = parse_address("Flat 4, Evening Glory Towers, Station Road, 411001")
    assert "Evening Glory Towers" in a.line1
    a = parse_address("ring 91234 56789 or mail me at a.b@example.com, I live at 5 Park Street, 700016")
    assert a.line1 == "5 Park Street"
    assert understand("411 001", "en").address.pincode == "411001"
    assert not understand("could the courier come after 7?", "en").has("address")


def test_landmark_correction_at_readback():
    c = Convo("ADDRESS_ISSUE", "hi")
    c.say("फ्लैट 9, ग्रीन पार्क, स्टेशन रोड, बैंक के पास, 411001")
    c.say("नहीं, लैंडमार्क गलत है, लैंडमार्क शिव मंदिर है")
    assert c.state["pending"]["landmark"] == "शिव मंदिर"


def test_native_dates_and_late_today():
    from app.agent.nlu import understand
    assert understand("25 तारीख को सुबह", "hi").day.day_of_month == 25
    assert understand("25ஆம் தேதி காலை", "ta").day.day_of_month == 25
    assert understand("शुक्र को शाम", "hi").day.weekday == 4
    late = datetime(2026, 12, 24, 16, 15, tzinfo=timezone.utc)      # Thu 21:45 IST
    c = Convo(now=late)
    r = c.say("bring it today please")
    assert "too late" in r[0].lower()


def test_cash_after_prepaid_goes_to_desk():
    c = Convo("COD_NOT_READY")
    c.say("send me the payment link")
    c.say("yes")
    r = Engine(c.ndr, c.state, c.brand, c.ctx).handle("actually I'll give cash to the delivery boy")
    assert r.status == "needs_ops" and "can't switch it back" in r.replies[0]


def test_yes_but_moved_asks_address_and_keeps_the_day():
    c = Convo()
    c.say("wednesday morning")
    c.say("ok but we have shifted, new address")
    c.say("Flat 9, Lake Town, Aundh, 411007")
    c.say("no landmark")
    c.say("yes")
    c.say("yes")
    assert c.writes == ["address", "reattempt"] and c.fake.ships["AWB1"]["next_attempt"]["slot"] == "morning"


def test_restatements_need_every_word_on_the_whitelist():
    no = {"CUSTOMER_REFUSED": ("I don't want it", ["not right now, next month maybe", "don't return, I'll collect it",
                                                    "wapas mat bhejo", "I don't want it but my mother does", "yes maybe"]),
          "COD_NOT_READY": ("I want to pay online", ["will online be cheaper", "I already paid", "online but after I see it"]),
          "CUSTOMER_NOT_REACHABLE": ("day after tomorrow morning", ["day after tomorrow morning at my shop",
                                                                    "day after tomorrow morning only if before 10"])}
    for reason, (opener, replies) in no.items():
        for reply in replies:
            c = Convo(reason)
            c.say(opener)
            c.say(reply)
            assert not c.writes, reply
    yes = {"CUSTOMER_REFUSED": ("I don't want it", ["ok take it back", "haan cancel kar do", "nahi chahiye"]),
           "COD_NOT_READY": ("I want to pay online", ["ok send it", "haan link bhejo"]),
           "CUSTOMER_NOT_REACHABLE": ("day after tomorrow morning", ["sounds good", "👌", "yes, I'll be at home"])}
    for reason, (opener, replies) in yes.items():
        for reply in replies:
            c = Convo(reason)
            c.say(opener)
            c.say(reply)
            assert c.writes, reply


def test_retest5_smaller_items():
    from app.agent.nlu import understand
    assert understand("my daughter refused it accidentally, we still want it", "en").has("want_it")
    assert understand("between 1 and 3 tomorrow", "en").slot == "afternoon"
    assert understand("Shop 2, Monday Market Road, near Sunday Church, 411001", "en").day is None
    c = Convo(lang="hinglish")
    c.say("kal aa jao")
    c.say("haan")
    assert "pending" not in c.state or not c.state.get("pending")
    c = Convo("CUSTOMER_REFUSED")
    c.say("I don't want it")
    c.say("yes")
    r = c.say("so when is my money coming back?")
    assert "nothing to refund" in r[0]


def test_retest6_negated_return_numbers_and_more_yeses():
    for reply in ["I never cancelled anything", "please cancel the return", "return ko cancel kar do", "I did not return it"]:
        c = Convo("CUSTOMER_REFUSED")
        c.say("I don't want it")
        c.say(reply)
        assert not c.writes, reply
    c = Convo()
    c.say("tomorrow evening")             # Tue 22 Dec
    c.say("yes 24")
    assert not c.writes
    for opener, reply, reason in [("tomorrow evening", "haan aa jao", "CUSTOMER_NOT_REACHABLE"),
                                  ("tomorrow evening", "yes any time", "CUSTOMER_NOT_REACHABLE"),
                                  ("I want to pay online", "yes switch it", "COD_NOT_READY")]:
        c = Convo(reason)
        c.say(opener)
        c.say(reply)
        assert c.writes, reply
