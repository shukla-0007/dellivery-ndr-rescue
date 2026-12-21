"""What the console and chat pages rely on: queue reasons, chat status, and STOP being final for the desk too."""
from tests.test_api import env, send, start  # noqa: F401  (env is a fixture)


def test_queue_shows_why_and_last_message(env):  # noqa: F811
    c, _ = env
    cid = start(c, "AWB0")["conversation_id"]
    send(c, cid, "I want to talk to a person")
    item = next(i for i in c.get("/api/ops/conversations?status=needs_ops").json()["items"] if i["id"] == cid)
    assert item["handoff_reason"] == "customer asked for a human" and item["handoff_at"]
    assert item["last_message"]["sender"] == "agent" and item["last_customer_text"] == "I want to talk to a person"
    detail = c.get(f"/api/ops/conversations/{cid}").json()
    assert detail["handoff_reason"] == item["handoff_reason"] and "reattempt" in detail["allowed_actions"]


def test_chat_poll_returns_status(env):  # noqa: F811
    c, _ = env
    cid = start(c, "AWB0")["conversation_id"]
    c.post(f"/api/ops/conversations/{cid}/takeover", json={"agent": "Asha"})
    assert c.get(f"/api/chat/{cid}/messages").json()["status"] == "human"
    assert c.get("/api/chat/nope/messages").status_code == 404


def test_desk_cannot_reach_a_customer_who_said_stop(env):  # noqa: F811
    c, _ = env
    cid = start(c, "AWB0")["conversation_id"]
    send(c, cid, "STOP")
    before = c.get(f"/api/ops/conversations/{cid}").json()
    assert before["status"] == "opted_out"
    for path, body in [("takeover", {"agent": "a"}), ("messages", {"agent": "a", "text": "hello"}),
                       ("resolve", {"agent": "a"}), ("action", {"agent": "a", "action": "prepaid"})]:
        assert c.post(f"/api/ops/conversations/{cid}/{path}", json=body).status_code == 409, path
    after = c.get(f"/api/ops/conversations/{cid}").json()
    assert after["status"] == "opted_out" and len(after["messages"]) == len(before["messages"])
