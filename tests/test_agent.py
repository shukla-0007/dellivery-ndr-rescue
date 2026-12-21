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
    assert c.say("hello") == []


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
