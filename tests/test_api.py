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
    assert c.get(f"/api/ops/conversations/{cid}").json()["status"] == "in_progress"   # paid online, still needs a day
    send(c, cid, "tomorrow evening")
    send(c, cid, "yes")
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
    from app.agent import dates as D
    day = D.allowed_dates()[-1]                            # a day that is open whatever the clock says
    send(c, cid, f"actually deliver on {day.strftime('%A').lower()} evening")  # the customer's real query
    r = c.post(f"/api/ops/conversations/{cid}/release").json()
    reply = r["messages"][0]["text"].lower()
    assert day.strftime("%a").lower() in reply and ("evening" in reply or "shaam" in reply)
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


def test_second_conversation_cannot_double_book(env):
    c, fake = env
    a = start(c, "AWB0")["conversation_id"]
    send(c, a, "kal shaam")
    send(c, a, "haan")
    b = start(c, "AWB0")["conversation_id"]              # hooks always start a fresh conversation
    send(c, b, "parso subah")
    r = send(c, b, "haan")
    assert fake.count("reattempt", "AWB0") == 1          # the second, different date was not written
    assert r and ("pehle se" in r[0] or "already" in r[0])


def test_ops_can_write_outcome_and_promises_are_blocked(env):
    c, fake = env
    cid = start(c, "AWB2")["conversation_id"]
    c.post(f"/api/ops/conversations/{cid}/takeover", json={"agent": "fatima"})
    bad = c.post(f"/api/ops/conversations/{cid}/messages", json={"agent": "fatima", "text": "We will waive the delivery charge for you"})
    assert bad.status_code == 409
    r = c.post(f"/api/ops/conversations/{cid}/action", json={"agent": "fatima", "action": "address", "line1": "H 4, Model Town",
                                                         "landmark": "park", "pincode": "400001"})
    assert r.status_code == 422                          # Mumbai pincode for a Delhi shipment
    r = c.post(f"/api/ops/conversations/{cid}/action", json={"agent": "fatima", "action": "address", "line1": "H 4, Model Town",
                                                         "landmark": "park", "pincode": "110009"})
    assert r.status_code == 200, r.text
    assert fake.count("address", "AWB2") == 1 and r.json()["status"] in ("resolved", "in_progress")


def test_failed_write_is_retried_later(env, monkeypatch):
    c, fake = env
    cid = start(c, "AWB1")["conversation_id"]
    send(c, cid, "send me a UPI link")
    fake.p500, fake.p_lost = 1.0, 0.0                    # the TMS goes down
    r = send(c, cid, "yes")
    assert c.get(f"/api/ops/conversations/{cid}").json()["status"] == "write_pending"
    fake.p500 = 0.0                                      # back up
    out = c.post(f"/api/ops/conversations/{cid}/retry-write").json()
    assert out["status"] in ("resolved", "in_progress") and fake.count("payment-mode", "AWB1") == 1


def test_metrics_include_first_contact_and_rto_rate(env):
    c, fake = env
    cid = start(c, "AWB3")["conversation_id"]
    send(c, cid, "I don't want it, return it")
    send(c, cid, "yes")
    m = c.get("/api/ops/metrics").json()
    for k in ("median_time_to_first_contact_s", "contacted_within_30m_pct", "rto_rate", "reattempts_booked"):
        assert k in m
    assert m["rto_rate"] > 0


def test_webhook_needs_token(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(settings, "tms_api_key", "test-key")
    assert c.post("/api/webhooks/tms", json={"awb": "AWB0"}).status_code == 403


def test_stop_during_desk_takeover_still_opts_out(env):
    c, fake = env
    cid = start(c, "AWB3")["conversation_id"]
    assert c.post(f"/api/ops/conversations/{cid}/takeover", json={"agent": "fatima"}).status_code == 200
    c.post(f"/api/chat/{cid}/messages", json={"text": "STOP"})
    detail = c.get(f"/api/ops/conversations/{cid}").json()
    status = detail.get("status") or detail.get("conversation", {}).get("status")
    assert status == "opted_out"
    assert fake.count("opt-out") >= 1


def test_stop_while_tms_down_is_sent_later(env):
    c, fake = env
    cid = start(c, "AWB0")["conversation_id"]
    fake.p500, fake.p_lost = 1.0, 0.0                    # the TMS is down when the customer says STOP
    send(c, cid, "STOP")
    assert fake.ships["AWB0"]["opted_out"] is not True
    fake.p500 = 0.0
    orchestrator.retry_tick(min_gap_s=0)
    assert fake.ships["AWB0"]["opted_out"] is True and fake.count("opt-out", "AWB0") == 1
    orchestrator.retry_tick(min_gap_s=0)
    assert fake.count("opt-out", "AWB0") == 1           # sent once, not again


def test_poller_finds_new_ndrs_on_the_last_page(env, monkeypatch):
    from datetime import datetime, timezone
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    now = datetime.now(timezone.utc).isoformat()
    for i in range(10, 140):                              # 130 more NDRs: three pages, new ones appended at the end
        awb = f"AWB{i}"
        n = {"ndr_id": f"N{i}", "awb": awb, "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "status": "open",
             "payment_mode": "COD", "cod_amount": 1, "attempted_at": now,
             "customer": {"name": "A", "phone": f"9{i:09d}"}, "address": {"line1": "1", "city": "Delhi", "pincode": "110033"}}
        fake.ndrs[awb] = n
        fake.ships[awb] = {"awb": awb, "status": "NDR", "next_attempt": None, "opted_out": False, "payment_mode": "COD"}
    monkeypatch.setattr(settings, "poll_max_new_per_cycle", 500)
    seen = sum(orchestrator.poll_once("test-key") for _ in range(3))
    assert seen >= 130
    fake.ndrs["AWB999"] = {**fake.ndrs["AWB139"], "ndr_id": "N999", "awb": "AWB999"}
    fake.ships["AWB999"] = {**fake.ships["AWB139"], "awb": "AWB999"}
    assert orchestrator.poll_once("test-key") == 1          # the newest one, on the last page, in one cycle


def test_address_a_then_b_then_a_is_written_again(env):
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    cid = start(c, "AWB2")["conversation_id"]
    a = "new address: Flat 5, Rose Villa, Model Town, Delhi 110009"
    b = "no wait, new address: House 9, Gali 3, Shakti Nagar, Delhi 110007"
    for text in (a, "no landmark", "yes", b, "no landmark", "yes", a, "no landmark", "yes"):
        send(c, cid, text)
    assert fake.ships["AWB2"]["address"]["pincode"] == "110009"
    assert fake.count("address", "AWB2") == 3


def test_stop_still_works_when_the_tenant_key_is_unknown(env, monkeypatch):
    c, fake = env
    cid = start(c, "AWB3")["conversation_id"]
    monkeypatch.setattr(orchestrator, "_tenant_keys", {})
    monkeypatch.setattr(settings, "tms_api_key", "")
    r = send(c, cid, "STOP")
    assert r and c.get(f"/api/ops/conversations/{cid}").json()["status"] == "opted_out"


def test_desk_can_move_an_existing_booking(env):
    from app.agent import dates as D
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    days = D.allowed_dates()
    cid = start(c, "AWB0")["conversation_id"]
    c.post(f"/api/ops/conversations/{cid}/action", json={"agent": "a", "action": "reattempt", "date": days[-1].isoformat(), "slot": "evening"})
    r = c.post(f"/api/ops/conversations/{cid}/action", json={"agent": "a", "action": "reattempt", "date": days[-1].isoformat(), "slot": "morning"})
    assert r.status_code == 200, r.text
    assert fake.ships["AWB0"]["next_attempt"] == {"date": days[-1].isoformat(), "slot": "morning"}
    fake.ships["AWB0"]["next_attempt"] = {"date": days[-1].isoformat(), "slot": "afternoon"}   # someone else moved it
    r = c.post(f"/api/ops/conversations/{cid}/action", json={"agent": "a", "action": "reattempt", "date": days[-1].isoformat(), "slot": "evening"})
    assert r.status_code == 422 and "afternoon" in r.text
    r = c.post(f"/api/ops/conversations/{cid}/action", json={"agent": "a", "action": "reattempt", "date": days[-1].isoformat(), "slot": "evening"})
    assert r.status_code == 200 and fake.ships["AWB0"]["next_attempt"]["slot"] == "evening"


def test_two_desk_users_cannot_overwrite_each_other(env):
    from app.agent import dates as D
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    d = D.allowed_dates()[-1].isoformat()
    cid = start(c, "AWB0")["conversation_id"]
    url = f"/api/ops/conversations/{cid}/action"
    r = c.post(url, json={"agent": "a", "action": "reattempt", "replaces": None, "date": d, "slot": "evening"})
    assert r.status_code == 200, r.text
    r = c.post(url, json={"agent": "b", "action": "reattempt", "replaces": None, "date": d, "slot": "morning"})   # b saw no booking
    assert r.status_code == 422 and "evening" in r.text
    assert fake.ships["AWB0"]["next_attempt"]["slot"] == "evening"
    r = c.post(url, json={"agent": "b", "action": "reattempt", "replaces": {"date": d, "slot": "evening"}, "date": d, "slot": "morning"})
    assert r.status_code == 200 and fake.ships["AWB0"]["next_attempt"]["slot"] == "morning"


def test_stop_closes_the_other_open_chat_on_the_same_shipment(env):
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    a = start(c, "AWB3")["conversation_id"]
    b = start(c, "AWB3")["conversation_id"]          # eval chats can share an AWB
    send(c, a, "please stop messaging me")
    now = db.utcnow()
    assert orchestrator.reminder_tick(now + timedelta(seconds=settings.reminder_after_s + 5)) == 0
    assert c.get(f"/api/ops/conversations/{b}").json()["status"] == "opted_out"


def test_answered_the_reminder_then_silent_goes_to_desk(env):
    c, fake = env
    cid = start(c, "AWB0")["conversation_id"]
    now = db.utcnow()
    orchestrator.reminder_tick(now + timedelta(seconds=settings.reminder_after_s + 5))
    with db.session_scope() as s:                     # the customer answers after the reminder; we reply
        conv = s.get(db.Conversation, cid)
        conv.last_customer_at = now + timedelta(seconds=settings.reminder_after_s + 10)
        conv.last_agent_at = now + timedelta(seconds=settings.reminder_after_s + 11)
    orchestrator.reminder_tick(now + timedelta(seconds=settings.reminder_after_s + settings.handoff_after_s + 60))
    assert c.get(f"/api/ops/conversations/{cid}").json()["status"] == "needs_ops"


def test_hook_text_is_capped_and_nul_is_dropped(env):
    c, fake = env
    cid = start(c, "AWB0")["conversation_id"]
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "7" * 25000})
    assert r.status_code == 200
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": "tomorrow\x00 evening\nplease"})
    assert r.status_code == 200
    det = c.get(f"/api/ops/conversations/{cid}").json()
    assert max(len(m["text"]) for m in det["messages"] if m["sender"] == "customer") <= 1000


def test_awb_with_symbols_does_not_open_another_shipment(env):
    c, fake = env
    r = c.post("/api/eval/conversations", json={"awb": "#", "tms_api_key": "test-key"})
    assert r.status_code in (404, 502)


def test_eval_chat_marks_the_ndr_as_seen(env):
    c, fake = env
    start(c, "AWB1")
    with db.session_scope() as s:
        assert s.query(db.SeenNdr).filter_by(ndr_id="N1").first()



def test_the_same_message_twice_at_once_is_answered_once(env):
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    cid = start(c, "AWB0")["conversation_id"]
    arrived = db.utcnow()                           # both taps arrive before the first reply is stored
    send(c, cid, "I never ordered this. Cancel it.")
    assert orchestrator._handle_customer_message(cid, "I never ordered this. Cancel it.", None, arrived) == []
    assert fake.count("rto", "AWB0") == 0


def test_yes_then_yes_to_two_questions_are_both_answered(env):
    c, fake = env
    fake.p500 = fake.p_lost = 0.0
    cid = start(c, "AWB2")["conversation_id"]
    send(c, cid, "H 4, Model Town, near park, 110009, come day after tomorrow evening")
    send(c, cid, "yes")
    r = send(c, cid, "yes")
    assert r and fake.count("reattempt", "AWB2") == 1
