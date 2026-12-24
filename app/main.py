"""HTTP API: eval hooks, customer web chat, ops console, TMS webhook."""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import func

from . import orchestrator as orch
from . import voice
from .config import settings
from .db import Conversation, Message, TimelineEvent, init_db, session_scope
from .metrics import compute as compute_metrics
from .safety import install_log_masking
from .tms.client import TMSError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
install_log_masking()
log = logging.getLogger("app")

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    if settings.tms_api_key:
        orch.remember_key(settings.tms_api_key)
    if settings.scheduler_enabled or settings.poller_enabled:
        threading.Thread(target=_background_loop, daemon=True, name="background").start()
    if settings.tms_api_key and settings.public_base_url:
        threading.Thread(target=_register_webhook, daemon=True, name="webhook-register").start()
    yield


def _webhook_secret() -> str:
    import hashlib
    return hashlib.sha256(f"webhook|{settings.tms_api_key}".encode()).hexdigest()[:24]


def _register_webhook() -> None:
    """Fast path for new NDRs; the poller still runs because the TMS drops webhook events."""
    url = f"{settings.public_base_url.rstrip('/')}/api/webhooks/tms?token={_webhook_secret()}"
    try:
        orch.client_for(settings.tms_api_key).register_webhook(url)
        log.info("registered TMS webhook")
    except Exception as exc:  # noqa: BLE001
        log.warning("webhook registration failed: %s", str(exc)[:120])


app = FastAPI(title="Dellivery NDR Rescue", version="1.0", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)   # no public API explorer in production


def _background_loop() -> None:
    last_poll = 0.0
    while True:
        try:
            if settings.scheduler_enabled:
                orch.reminder_tick()
                orch.retry_tick()
            if settings.poller_enabled and settings.tms_api_key and time.time() - last_poll > settings.poll_interval_s:
                last_poll = time.time()
                n = orch.poll_once(settings.tms_api_key)
                if n:
                    log.info("poller started %d conversations", n)
        except Exception as exc:  # keep the loop alive
            log.warning("background loop error: %s", exc)
        time.sleep(15)


# ---------------------------------------------------------------------------
# Eval hooks (exact contract, enabled with EVAL_HOOKS_ENABLED=true)
# ---------------------------------------------------------------------------
class EvalStart(BaseModel):
    awb: str
    tms_api_key: str


class TextIn(BaseModel):
    text: str


def _eval_enabled() -> None:
    if not settings.eval_hooks_enabled:
        raise HTTPException(404, "Not Found")


@app.post("/api/eval/conversations", dependencies=[Depends(_eval_enabled)])
def eval_start(body: EvalStart):
    if not (body.awb or "").strip() or not (body.tms_api_key or "").strip():
        raise HTTPException(422, "awb and tms_api_key are required")   # an empty awb would match any NDR
    orch.remember_key(body.tms_api_key)
    from .tms.client import tms_budget
    with tms_budget(settings.turn_budget_s):
        try:
            ndr = orch.client_for(body.tms_api_key).get_ndr(body.awb.strip())
        except TMSError as exc:
            raise HTTPException(502, f"TMS error: {exc}")
        if not ndr:
            raise HTTPException(404, "No NDR for that AWB")
        conv, msgs = orch.start_conversation(ndr, body.tms_api_key, source="eval")
    return {"conversation_id": conv.id, "messages": [{"text": m} for m in msgs]}


@app.post("/api/eval/conversations/{conv_id}/messages", dependencies=[Depends(_eval_enabled)])
def eval_message(conv_id: str, body: TextIn):
    try:
        replies = orch.handle_customer_message(conv_id, body.text)
    except KeyError:
        raise HTTPException(404, "Unknown conversation")
    return {"messages": [{"text": r} for r in replies]}


# ---------------------------------------------------------------------------
# Customer web chat (WhatsApp-style)
# ---------------------------------------------------------------------------
def _messages(conv_id: str, after: int = 0) -> list[dict]:
    with session_scope() as s:
        rows = (s.query(Message).filter(Message.conversation_id == conv_id, Message.id > after)
                .order_by(Message.id).all())
        return [{"id": m.id, "sender": m.sender, "text": m.text, "at": m.created_at.isoformat()} for m in rows]


@app.get("/chat/{conv_id}", response_class=HTMLResponse)
def chat_page(conv_id: str):
    return FileResponse(STATIC / "chat.html")


@app.get("/api/chat/{conv_id}")
def chat_info(conv_id: str):
    with session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if not conv:
            raise HTTPException(404, "Unknown conversation")
        return {"brand": conv.brand, "status": conv.status, "language": conv.language,
                "messages": _messages(conv_id)}


@app.get("/api/chat/{conv_id}/messages")
def chat_messages(conv_id: str, after: int = 0):
    with session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if not conv:
            raise HTTPException(404, "Unknown conversation")
        status, language = conv.status, conv.language
    return {"status": status, "language": language, "messages": _messages(conv_id, after)}


@app.post("/api/chat/{conv_id}/messages")
def chat_send(conv_id: str, body: TextIn):
    try:
        orch.handle_customer_message(conv_id, body.text[:1000])
    except KeyError:
        raise HTTPException(404, "Unknown conversation")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Ops console API
# ---------------------------------------------------------------------------
def ops_auth(x_ops_token: str | None = Header(default=None), token: str | None = Query(default=None)) -> None:
    if settings.ops_token and settings.ops_token not in (x_ops_token, token):
        raise HTTPException(401, "Ops token required")


def _mask_phone(p: str | None) -> str:
    return ("******" + p[-4:]) if p and len(p) >= 4 else ""


def _conv_summary(c: Conversation) -> dict:
    cust = (c.ndr or {}).get("customer") or {}
    return {
        "id": c.id, "awb": c.awb, "brand": c.brand, "reason_code": c.reason_code, "language": c.language,
        "status": c.status, "stage": (c.state or {}).get("stage"), "outcome": c.outcome, "source": c.source,
        "customer": (cust.get("name") or "").split(" ")[0], "phone": _mask_phone(cust.get("phone")),
        "city": ((c.ndr or {}).get("address") or {}).get("city"), "handled_by": c.handled_by,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "last_customer_at": c.last_customer_at.isoformat() if c.last_customer_at else None,
        "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
    }


def _list_extras(s, convs: list[Conversation]) -> dict[str, dict]:
    """Last message, what the customer last said, and latest handoff reason per conversation, so the queue says why each one needs a person."""
    ids = [c.id for c in convs]
    extras: dict[str, dict] = {i: {"last_message": None, "last_customer_text": None, "handoff_reason": None, "handoff_at": None} for i in ids}
    if not ids:
        return extras
    newest = s.query(func.max(Message.id)).filter(Message.conversation_id.in_(ids)).group_by(Message.conversation_id)
    for m in s.query(Message).filter(Message.id.in_(newest)):
        extras[m.conversation_id]["last_message"] = {"sender": m.sender, "text": m.text[:140],
                                                     "at": m.created_at.isoformat()}
    said = (s.query(func.max(Message.id)).filter(Message.conversation_id.in_(ids), Message.sender == "customer")
            .group_by(Message.conversation_id))
    for m in s.query(Message).filter(Message.id.in_(said)):
        extras[m.conversation_id]["last_customer_text"] = m.text[:140]
    for e in (s.query(TimelineEvent).filter(TimelineEvent.conversation_id.in_(ids), TimelineEvent.type == "HANDOFF")
              .order_by(TimelineEvent.id)):
        x, reason = extras[e.conversation_id], (e.detail or {}).get("reason")
        x["handoff_at"] = e.at.isoformat()
        # the orchestrator adds a generic second event right after the specific one: keep the specific reason
        if reason != "agent handed to ops" or not x["handoff_reason"]:
            x["handoff_reason"] = reason
    return extras


def _refuse_if_opted_out(conv_id: str) -> None:
    """STOP is final: the desk can't take over, message or act on a conversation the customer opted out of."""
    with session_scope() as s:
        c = s.get(Conversation, conv_id)
        if not c:
            raise HTTPException(404, "Unknown conversation")
        if c.status == "opted_out" or (c.state or {}).get("stage") == "opted_out":
            raise HTTPException(409, "This customer said STOP, so nobody may message them again.")


@app.get("/api/ops/conversations", dependencies=[Depends(ops_auth)])
def ops_list(status: str | None = None, reason_code: str | None = None, brand: str | None = None,
             language: str | None = None, source: str | None = None, q: str | None = None,
             limit: int = 100, offset: int = 0):
    with session_scope() as s:
        query = s.query(Conversation)
        if status:
            query = query.filter(Conversation.status.in_(status.split(",")))
        if reason_code:
            query = query.filter(Conversation.reason_code == reason_code)
        if brand:
            query = query.filter(Conversation.brand == brand)
        if language:
            query = query.filter(Conversation.language == language)
        if source:
            query = query.filter(Conversation.source == source)
        if q:
            query = query.filter(Conversation.awb.ilike(f"%{q}%"))
        total = query.count()
        rows = query.order_by(Conversation.created_at.desc()).offset(offset).limit(min(limit, 500)).all()
        extras = _list_extras(s, rows)
        return {"total": total, "items": [{**_conv_summary(c), **extras[c.id]} for c in rows]}


@app.get("/api/ops/conversations/{conv_id}", dependencies=[Depends(ops_auth)])
def ops_detail(conv_id: str):
    with session_scope() as s:
        c = s.get(Conversation, conv_id)
        if not c:
            raise HTTPException(404, "Unknown conversation")
        ndr = dict(c.ndr or {})
        cust = dict(ndr.get("customer") or {})
        cust["phone"] = _mask_phone(cust.get("phone"))
        ndr["customer"] = cust
        events = (s.query(TimelineEvent).filter(TimelineEvent.awb == c.awb, TimelineEvent.tenant == c.tenant)
                  .order_by(TimelineEvent.id).all())
        return {**_conv_summary(c), **_list_extras(s, [c])[c.id], "ndr": ndr,
                "allowed_actions": list(orch.brands.get(c.brand).allowed_actions), "state": c.state, "messages": _messages(conv_id),
                "call_url": voice.call_url(c.id),
                "timeline": [{"at": e.at.isoformat(), "type": e.type, "detail": e.detail,
                              "conversation_id": e.conversation_id} for e in events]}


@app.get("/api/ops/shipments/{awb}/tms", dependencies=[Depends(ops_auth)])
def ops_tms_shipment(awb: str):
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY not configured")
    try:
        return orch.client_for(settings.tms_api_key).get_shipment(awb)
    except TMSError as exc:
        raise HTTPException(502, str(exc))


class AgentIn(BaseModel):
    agent: str = "ops"
    text: str | None = None
    note: str | None = None


@app.post("/api/ops/conversations/{conv_id}/takeover", dependencies=[Depends(ops_auth)])
def ops_takeover(conv_id: str, body: AgentIn):
    _refuse_if_opted_out(conv_id)
    orch.takeover(conv_id, body.agent)
    return {"ok": True}


@app.post("/api/ops/conversations/{conv_id}/release", dependencies=[Depends(ops_auth)])
def ops_release(conv_id: str):
    replies = orch.release(conv_id)
    return {"ok": True, "messages": [{"text": r} for r in replies]}


@app.post("/api/ops/conversations/{conv_id}/messages", dependencies=[Depends(ops_auth)])
def ops_send(conv_id: str, body: AgentIn):
    if not body.text:
        raise HTTPException(400, "text required")
    _refuse_if_opted_out(conv_id)
    try:
        orch.ops_message(conv_id, body.agent, body.text[:1000])
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.post("/api/ops/conversations/{conv_id}/action", dependencies=[Depends(ops_auth)])
def ops_action(conv_id: str, body: dict):
    _refuse_if_opted_out(conv_id)
    try:
        return orch.ops_action(conv_id, str(body.get("agent") or "ops"), body)
    except KeyError:
        raise HTTPException(404, "conversation not found")
    except orch.OpsActionError as exc:
        raise HTTPException(422, str(exc))
    except TMSError as exc:
        raise HTTPException(502, f"TMS error: {exc}")


@app.post("/api/ops/conversations/{conv_id}/retry-write", dependencies=[Depends(ops_auth)])
def ops_retry_write(conv_id: str):
    return orch.retry_write(conv_id)


@app.post("/api/ops/conversations/{conv_id}/resolve", dependencies=[Depends(ops_auth)])
def ops_resolve(conv_id: str, body: AgentIn):
    _refuse_if_opted_out(conv_id)
    orch.ops_resolve(conv_id, body.agent, body.note or "")
    return {"ok": True}


@app.get("/api/ops/metrics", dependencies=[Depends(ops_auth)])
def ops_metrics(brand: str | None = None, reason_code: str | None = None, language: str | None = None,
                source: str | None = None):
    return compute_metrics({"brand": brand, "reason_code": reason_code, "language": language, "source": source})


class DemoIn(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = "Demo Customer"
    awb: str | None = None


@app.post("/api/ops/demo", dependencies=[Depends(ops_auth)])
def ops_demo(body: DemoIn):
    """Creates a fresh sandbox NDR (or uses an AWB) and starts a conversation for it."""
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY not configured")
    client = orch.client_for(settings.tms_api_key)
    try:
        if body.awb:
            ndr = client.get_ndr(body.awb)
        else:
            created = client.create_sandbox_ndr(body.reason_code, body.language, body.customer_name)
            awb = created.get("awb") or (created.get("data") or {}).get("awb")
            ndr = created if created.get("customer") else client.get_ndr(awb)
    except TMSError as exc:
        raise HTTPException(502, str(exc))
    if not ndr:
        raise HTTPException(404, "NDR not found")
    # a freshly created sandbox NDR is a demo; an AWB the desk typed is a real customer (phone-wide opt-out)
    conv, _ = orch.start_conversation(ndr, settings.tms_api_key, source="manual" if body.awb else "demo")
    return {"conversation_id": conv.id, "chat_url": f"/chat/{conv.id}"}


@app.post("/api/ops/poll", dependencies=[Depends(ops_auth)])
def ops_poll(max_new: int = 20):
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY not configured")
    return {"started": orch.poll_once(settings.tms_api_key, max_new)}


@app.get("/api/ops/config", dependencies=[Depends(ops_auth)])
def ops_config():
    return {"brands": orch.brands.all(), "llm_provider": settings.llm_provider,
            "eval_hooks": settings.eval_hooks_enabled, "poller": settings.poller_enabled,
            "reminder_after_s": settings.reminder_after_s, "handoff_after_s": settings.handoff_after_s}


# ---------------------------------------------------------------------------
# TMS webhook (fast path; polling is the source of truth)
# ---------------------------------------------------------------------------
@app.post("/api/webhooks/tms")
async def tms_webhook(request: Request):
    if not settings.tms_api_key:
        return JSONResponse({"ok": False, "error": "no key"}, status_code=400)
    if request.query_params.get("token") != _webhook_secret():
        return JSONResponse({"ok": False, "error": "bad token"}, status_code=403)
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "body is not JSON"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False, "error": "body must be a JSON object"}, status_code=400)
    ok = await __import__("anyio").to_thread.run_sync(orch.ingest_webhook, settings.tms_api_key, payload)
    return {"ok": ok}


# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/ops")


@app.get("/ops", response_class=HTMLResponse, include_in_schema=False)
def ops_page():
    return FileResponse(STATIC / "ops.html")


# ---------------------------------------------------------------------------
# Voice (bonus): keypad call menu. Free in the browser; real calls through Twilio when configured.
# ---------------------------------------------------------------------------
class KeyIn(BaseModel):
    digit: str | None = None
    tries: int = 0


def _voice_guard(conv_id: str, t: str | None) -> None:
    if not t or t != voice.call_token(conv_id):
        raise HTTPException(403, "Bad call link")


@app.get("/voice/{conv_id}", response_class=HTMLResponse, include_in_schema=False)
def voice_page(conv_id: str):
    return FileResponse(STATIC / "voice.html")


@app.post("/api/voice/{conv_id}/turn")
def voice_turn(conv_id: str, body: KeyIn, t: str | None = Query(default=None)):
    _voice_guard(conv_id, t)
    try:
        turn = voice.start_turn(conv_id) if body.digit is None and not body.tries else \
            voice.key_turn(conv_id, body.digit, body.tries)
    except KeyError:
        raise HTTPException(404, "Unknown conversation")
    return turn.to_json()


@app.post("/api/voice/{conv_id}/twiml", include_in_schema=False)
async def voice_twiml(conv_id: str, request: Request, t: str | None = Query(default=None), tries: int = Query(default=0)):
    _voice_guard(conv_id, t)
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not voice.twilio_signature_ok(str(request.url), form, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(403, "Bad signature")
    digits = form.get("Digits")
    try:
        turn = voice.start_turn(conv_id) if not digits and not tries else voice.key_turn(conv_id, digits, tries)
    except KeyError:
        raise HTTPException(404, "Unknown conversation")
    action = f"{settings.public_base_url.rstrip('/')}/api/voice/{conv_id}/twiml?t={t}"
    return Response(voice.render_twiml(turn, action), media_type="application/xml")


@app.post("/api/voice/{conv_id}/status", include_in_schema=False)
async def voice_status(conv_id: str, request: Request, t: str | None = Query(default=None)):
    _voice_guard(conv_id, t)
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not voice.twilio_signature_ok(str(request.url), form, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(403, "Bad signature")
    voice._event(conv_id, "VOICE_CALL_STATUS", {"status": form.get("CallStatus"), "seconds": form.get("CallDuration")})
    return {"ok": True}


@app.post("/api/ops/conversations/{conv_id}/call", dependencies=[Depends(ops_auth)])
def ops_call(conv_id: str):
    with session_scope() as s:
        c = s.get(Conversation, conv_id)
        if not c:
            raise HTTPException(404, "Unknown conversation")
        if c.status == "opted_out" or (c.state or {}).get("stage") == "opted_out":
            raise HTTPException(409, "Customer said STOP: no calls")
        phone = ((c.ndr or {}).get("customer") or {}).get("phone")
    return voice.start_call(conv_id, phone, reason="desk asked for a call")


@app.get("/health")
def health():
    return {"ok": True, "eval_hooks": settings.eval_hooks_enabled, "llm": settings.llm_provider, "voice": settings.voice_enabled}
