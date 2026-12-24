"""Voice bonus: the keypad call drives the same agent, guardrails and TMS writes as chat."""
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db, orchestrator, voice
from app.config import settings
from app.db import Conversation, session_scope, utcnow
from app.tms.client import RateLimiter, TMSClient
from app.tms.fake import FakeTMS


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db.reset_engine(f"sqlite:///{tmp_path}/v.db")
    ndrs = [{"ndr_id": f"N{i}", "awb": f"AWB{i}", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "payment_mode": "COD",
             "cod_amount": 499, "customer": {"name": "Ravi K", "phone": f"98765432{i:02d}", "preferred_language": lang},
             "address": {"line1": "1, X Road", "city": "Delhi", "pincode": "110033"}, "items": [{"name": "Kurta"}]}
            for i, lang in enumerate(["en", "hi", "ta", "en"])]
    fake = FakeTMS(ndrs, seed=3)
    tms = TMSClient("test-key", "http://fake", http=httpx.Client(transport=fake.transport()), sleep=lambda s: None,
                    limiter=RateLimiter(10_000, sleep=lambda s: None), max_attempts=10)
    monkeypatch.setattr(orchestrator, "client_for", lambda key: tms)
    monkeypatch.setattr(settings, "eval_hooks_enabled", True)
    monkeypatch.setattr(settings, "scheduler_enabled", False)
    from app.main import app
    with TestClient(app) as c:
        yield c, fake


def start(c, awb):
    return c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "test-key"}).json()["conversation_id"]


def press(c, cid, digit, token=None):
    r = c.post(f"/api/voice/{cid}/turn?t={token or voice.call_token(cid)}", json={"digit": digit})
    assert r.status_code == 200, r.text
    return r.json()


def test_keypad_call_books_a_reattempt_only_after_confirm(env):
    c, fake = env
    cid = start(c, "AWB0")
    first = press(c, cid, None)
    assert first["gather"] and "press 1" in " ".join(first["say"]).lower()
    assert [o["key"] for o in first["options"]][:2] == ["1", "2"] and "8" in [o["key"] for o in first["options"]]
    day = press(c, cid, "1")                       # deliver again -> day menu
    assert "press 1" in day["say"][-1].lower()
    slot = press(c, cid, "2")                      # second day -> time menu
    assert "press 3" in slot["say"][-1].lower() and slot["options"][2]["key"] == "3"
    conf = press(c, cid, "3")                      # evening -> read back + confirm menu
    assert "confirm: press 1" in conf["say"][-1].lower() and fake.count("reattempt", "AWB0") == 0
    assert not any("?" in s or "(Yes/No)" in s for s in conf["say"])
    done = press(c, cid, "1")
    assert not done["gather"] and fake.count("reattempt", "AWB0") == 1
    assert press(c, cid, "1")["gather"] is False and fake.count("reattempt", "AWB0") == 1   # no double booking


def test_press_8_opts_out_and_the_call_never_speaks_again(env):
    c, fake = env
    cid = start(c, "AWB1")
    assert press(c, cid, None)["lang"] == "hi"
    out = press(c, cid, "8")
    assert not out["gather"] and fake.count("opt-out") >= 1
    again = press(c, cid, None)
    assert again["say"] == [] and again["gather"] is False
    assert c.post(f"/api/ops/conversations/{cid}/call").status_code == 409


def test_bad_token_and_unknown_key(env):
    c, _ = env
    cid = start(c, "AWB2")
    assert c.post(f"/api/voice/{cid}/turn?t=nope", json={"digit": None}).status_code == 403
    press(c, cid, None)
    r = press(c, cid, "7")
    assert r["gather"] and r["tries"] == 1
    assert "மன்னிக்கவும்" in r["say"][0]          # Tamil customer hears Tamil


def test_call_goes_out_after_unanswered_reminder_then_desk(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(settings, "voice_enabled", True)
    cid = start(c, "AWB3")
    t0 = utcnow()
    orchestrator.reminder_tick(t0 + timedelta(seconds=settings.reminder_after_s + 5))
    orchestrator.reminder_tick(t0 + timedelta(seconds=settings.reminder_after_s + settings.handoff_after_s + 10))
    with session_scope() as s:
        conv = s.get(Conversation, cid)
        assert conv.state.get("call_started_at") and conv.status != "needs_ops"
    orchestrator.reminder_tick(t0 + timedelta(seconds=settings.reminder_after_s + 3 * settings.handoff_after_s))
    with session_scope() as s:
        assert s.get(Conversation, cid).status == "needs_ops"
    events = [e["type"] for e in c.get(f"/api/ops/conversations/{cid}").json()["timeline"]]
    assert "VOICE_CALL_STARTED" in events


def test_twiml_is_valid_and_keypad_only(env):
    c, _ = env
    cid = start(c, "AWB0")
    r = c.post(f"/api/voice/{cid}/twiml?t={voice.call_token(cid)}", data={})
    assert r.status_code == 200 and r.text.startswith("<?xml") and 'input="dtmf"' in r.text and "<Say" in r.text


def test_call_stays_in_the_customers_language(env):
    c, _ = env
    cid = start(c, "AWB1")
    press(c, cid, None)
    r = press(c, cid, "1")
    assert all("Choose a day" not in s for s in r["say"]) and "दिन चुनिए" in r["say"][-1]


def test_far_date_menu_names_every_option(env):
    c, _ = env
    cid = start(c, "AWB0")
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "next month please"})
    r = press(c, cid, None)                        # the call starts while the far-date choice is open
    menu = r["say"][-1]
    assert "press 1" in menu and "press 2" in menu and len(r["options"]) >= 3
    assert all(o["label"] for o in r["options"])


def test_call_on_a_finished_chat_says_why(env):
    c, _ = env
    cid = start(c, "AWB0")
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "tomorrow evening"})
    c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "yes"})
    r = press(c, cid, None)
    assert not r["gather"] and "already booked" in " ".join(r["say"])
    cid2 = start(c, "AWB2")
    c.post(f"/api/eval/conversations/{cid2}/messages", json={"text": "I want to talk to a person"})
    r2 = press(c, cid2, None)
    assert not r2["gather"] and "Our team is already handling" in " ".join(r2["say"])


def test_change_at_read_back_asks_for_another_day_and_desk_takeover_is_said(env):
    c, fake = env
    cid = start(c, "AWB0")
    press(c, cid, None)
    press(c, cid, "1")
    press(c, cid, "2")                             # second day
    rb = press(c, cid, "3")                        # evening -> read-back
    assert "press 1" in " ".join(rb["say"]).lower()
    again = press(c, cid, "2")                     # change -> a different day, not the same read-back
    assert again["gather"] and not fake.count("reattempt", "AWB0")
    assert "choose a day" in " ".join(again["say"]).lower() and len(again["options"]) >= 2
    c.post(f"/api/ops/conversations/{cid}/takeover", json={"agent": "fatima"})
    out = press(c, cid, "1")
    assert not out["gather"] and len(out["say"]) >= 2 and not fake.count("reattempt", "AWB0")


def test_call_at_a_readback_says_what_pressing_1_confirms():
    from app.voice import _open_readback, spoken
    st = {"stage": "confirm", "pending": {"action": "rto"},
          "confirm_text": "Understood. We will cancel the delivery and return your Kurta to boAt. Is that correct? (Yes/No)"}
    said = _open_readback(st)
    assert said and "return your Kurta" in said[0] and "?" not in said[0]
    assert "https" not in spoken("Done. Payment link: https://pay.example/X Thank you!", menu_follows=False)
