from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db, orchestrator
from app.config import settings
from app.tms.client import RateLimiter, TMSClient
from app.tms.fake import FakeTMS


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db.reset_engine(f"sqlite:///{tmp_path}/t.db")
    ndrs = [{"ndr_id": f"N{i}", "awb": f"AWB{i}", "brand": "Plum", "reason_code": r, "payment_mode": "COD",
             "cod_amount": 499, "customer": {"name": "Ravi K", "phone": f"98765432{i:02d}", "preferred_language": None},
             "address": {"line1": "1, X Road", "city": "Delhi", "pincode": "110033"}, "items": [{"name": "Kurta"}]}
            for i, r in enumerate(["CUSTOMER_NOT_REACHABLE", "COD_NOT_READY", "ADDRESS_ISSUE", "CUSTOMER_NOT_REACHABLE"])]
    fake = FakeTMS(ndrs, p500=0.2, p_lost=0.4, seed=5)
    tms = TMSClient("test-key", "http://fake", http=httpx.Client(transport=fake.transport()), sleep=lambda s: None,
                    limiter=RateLimiter(10_000, sleep=lambda s: None), max_attempts=10)
    monkeypatch.setattr(orchestrator, "client_for", lambda key: tms)
    monkeypatch.setattr(settings, "eval_hooks_enabled", True)
    monkeypatch.setattr(settings, "scheduler_enabled", False)
    from app.main import app
    with TestClient(app) as c:
        yield c, fake


def start(c, awb):
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "test-key"})
    assert r.status_code == 200, r.text
    return r.json()


def send(c, cid, text):
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return [m["text"] for m in r.json()["messages"]]


def test_eval_contract_and_writeback(env):
    c, fake = env
    d = start(c, "AWB0")
    assert set(d) == {"conversation_id", "messages"} and d["messages"][0]["text"]
    send(c, d["conversation_id"], "Haan chahiye. kal shaam mein aa jao bhaiya")
    replies = send(c, d["conversation_id"], "Haan sahi hai")
    assert replies and fake.count("reattempt", "AWB0") == 1
    # a duplicate confirmation must not re-book
    send(c, d["conversation_id"], "Haan sahi hai")
    assert fake.count("reattempt", "AWB0") == 1


def test_eval_hooks_disabled_by_flag(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(settings, "eval_hooks_enabled", False)
    assert c.post("/api/eval/conversations", json={"awb": "AWB0", "tms_api_key": "k"}).status_code == 404


def test_opt_out_blocks_future_conversations(env):
    c, fake = env
    d = start(c, "AWB3")
    assert len(send(c, d["conversation_id"], "STOP")) == 1
    assert send(c, d["conversation_id"], "hi") == []
    d2 = start(c, "AWB3")
    assert d2["messages"] == []


def test_ops_console_takeover_metrics_timeline(env):
    c, fake = env
    d = start(c, "AWB1")
    cid = d["conversation_id"]
    send(c, cid, "Send me a UPI link, I will pay now")
    send(c, cid, "Yes, correct")
    lst = c.get("/api/ops/conversations?status=resolved").json()
    assert any(i["id"] == cid for i in lst["items"])
    det = c.get(f"/api/ops/conversations/{cid}").json()
    types = [e["type"] for e in det["timeline"]]
    assert "NDR_RECEIVED" in types and "TMS_WRITE_OK" in types and "OUTCOME_CAPTURED" in types
    assert "98765" not in str(det["ndr"]["customer"]["phone"])
    m = c.get("/api/ops/metrics").json()
    assert m["rescued"] >= 1 and m["contacted"] >= 1

    d = start(c, "AWB2")
    cid2 = d["conversation_id"]
    assert c.post(f"/api/ops/conversations/{cid2}/takeover", json={"agent": "fatima"}).status_code == 200
    assert send(c, cid2, "hello?") == []          # bot stays quiet while a human owns it
    assert c.post(f"/api/ops/conversations/{cid2}/messages", json={"agent": "fatima", "text": "Hi, Fatima here"}).status_code == 200
    assert c.post(f"/api/ops/conversations/{cid2}/release", json={}).status_code == 200
    assert send(c, cid2, "Flat 4, Park Street, near SBI ATM, pincode 110016")


def test_one_reminder_then_handoff(env, monkeypatch):
    c, _ = env
    d = start(c, "AWB0")
    cid = d["conversation_id"]
    now = db.utcnow()
    assert orchestrator.reminder_tick(now + timedelta(seconds=settings.reminder_after_s + 5)) == 1
    assert orchestrator.reminder_tick(now + timedelta(seconds=settings.reminder_after_s + 10)) == 0
    orchestrator.reminder_tick(now + timedelta(seconds=settings.reminder_after_s + settings.handoff_after_s + 20))
    det = c.get(f"/api/ops/conversations/{cid}").json()
    assert det["status"] == "needs_ops"
    assert sum(1 for m in det["messages"] if m["sender"] == "agent") == 2


def test_handback_restarts_clean_and_answers_latest_query(env):
    c, fake = env
    cid = start(c, "AWB0")["conversation_id"]
    send(c, cid, "tomorrow morning")                     # half-collected draft before takeover
    c.post(f"/api/ops/conversations/{cid}/takeover", json={"agent": "fatima"})
    c.post(f"/api/ops/conversations/{cid}/messages", json={"agent": "fatima", "text": "Hi, checking for you"})
    send(c, cid, "hello?")
    send(c, cid, "actually deliver on thursday evening")  # the customer's real query
    r = c.post(f"/api/ops/conversations/{cid}/release").json()
    reply = r["messages"][0]["text"].lower()
    assert ("thu" in reply or "guru" in reply) and ("evening" in reply or "shaam" in reply)
    assert "morning" not in reply and "subah" not in reply   # old draft not replayed
    assert not fake.writes or all(w["action"] != "reattempt" for w in fake.writes)  # still asks to confirm


def test_handback_without_query_says_it_is_back(env):
    c, fake = env
    cid = start(c, "AWB3")["conversation_id"]
    send(c, cid, "get me a person")
    c.post(f"/api/ops/conversations/{cid}/takeover", json={"agent": "fatima"})
    send(c, cid, "where is the human?")
    r = c.post(f"/api/ops/conversations/{cid}/release").json()
    assert len(r["messages"]) == 1 and r["messages"][0]["text"]
    assert c.get(f"/api/ops/conversations/{cid}").json()["status"] == "in_progress"
