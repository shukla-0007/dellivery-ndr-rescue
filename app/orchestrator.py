"""Agent orchestrator: NDR in, conversation out, outcome written back, timeline kept.

All conversation mutations go through here so that the eval hooks, the customer web chat,
the poller, the webhook and the ops console share one code path.
"""
from __future__ import annotations

import copy
import hashlib
import logging
import threading
from datetime import datetime, timedelta, timezone

from .agent.ctx import TMSCtx
from .agent.engine import Engine, focus_question, initial_state, opening_messages, reminder_message
from .agent.nlu import understand
from .agent.templates import t
from .brands import load_brands
from .config import settings
from .db import Conversation, Message, OptOut, SeenNdr, TimelineEvent, WriteLedger, session_scope, utcnow
from .llm import build_llm
from .safety import makes_false_promise
from .tms.client import TMSClient, make_idempotency_key, tms_budget

log = logging.getLogger("orchestrator")

brands = load_brands(settings.brands_file)
llm = build_llm()
_clients: dict[str, TMSClient] = {}
_clients_lock = threading.Lock()
_conv_locks: dict[str, threading.Lock] = {}
_conv_locks_lock = threading.Lock()

TERMINAL = {"resolved", "opted_out", "closed_abuse"}


def tenant_of(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()[:12]


def phone_hash(tenant: str, phone: str | None) -> str | None:
    if not phone:
        return None
    return hashlib.sha256(f"{tenant}|{phone}".encode()).hexdigest()[:16]


def client_for(api_key: str) -> TMSClient:
    with _clients_lock:
        c = _clients.get(api_key)
        if c is None:
            c = _clients[api_key] = TMSClient(api_key, settings.tms_base_url, rate_per_minute=settings.tms_rate_per_minute,
                                              timeout=settings.tms_timeout_s, max_attempts=settings.tms_max_attempts)
        return c


class _NoKeyClient:
    """Stands in for the TMS client when we have no key for the tenant: every call fails closed."""
    api_key = "no-key"

    def __getattr__(self, name):
        def fail(*a, **kw):
            from .tms.client import TMSUnavailable
            raise TMSUnavailable("no TMS key for this tenant")
        return fail


_conv_awb: dict[str, str] = {}


def _lock(conv_id: str) -> threading.RLock:
    """One lock per shipment, not per chat: two chats on the same AWB (a demo and an eval chat, a retry and a
    message) take turns, so they can't both say "Done" with different outcomes."""
    key = _conv_awb.get(conv_id)
    if key is None:
        with session_scope() as s:
            conv = s.get(Conversation, conv_id)
            key = f"{conv.tenant}:{conv.awb}" if conv is not None else conv_id
        _conv_awb[conv_id] = key
    with _conv_locks_lock:
        return _conv_locks.setdefault(key, threading.RLock())


# ---------------------------------------------------------------------------
# Timeline and ledger
# ---------------------------------------------------------------------------
def add_event(s, conv: Conversation | None, awb: str, type_: str, detail: dict | None = None, tenant: str | None = None):
    s.add(TimelineEvent(tenant=tenant or (conv.tenant if conv else None), awb=awb,
                        conversation_id=conv.id if conv else None, type=type_, detail=detail or {}))


class LedgerCtx(TMSCtx):
    """TMSCtx that records every write in the ledger and the timeline, and never repeats a
    write the ledger already marks as done (protects against our own restarts and retries)."""

    def __init__(self, client: TMSClient, conv: Conversation, session, **kw):
        super().__init__(client, conv.awb, llm=llm, **kw)
        self.conv = conv
        self.s = session

    def write(self, action: str, payload: dict) -> dict:
        key = make_idempotency_key(self.client.api_key, self.awb, action, payload)
        row = self.s.query(WriteLedger).filter_by(idempotency_key=key).one_or_none()
        latest = (self.s.query(WriteLedger).filter_by(tenant=self.conv.tenant, awb=self.awb, action=action, status="ok")
                  .order_by(WriteLedger.id.desc()).first())
        if row and row.status == "ok" and latest and latest.id != row.id:
            # A, then B, now A again: A's old entry is not what the TMS holds now; write it again under a new key
            salt = f"g{latest.id}"
            payload = {**payload, "_salt": salt}
            key = make_idempotency_key(self.client.api_key, self.awb, action, {k: v for k, v in payload.items()
                                                                                if k != "_salt"} | {"_g": salt})
            row = self.s.query(WriteLedger).filter_by(idempotency_key=key).one_or_none()
        if row and row.status == "ok":
            add_event(self.s, self.conv, self.awb, "TMS_WRITE_DEDUPED", {"action": action, "key": key})
            return dict(row.response or {})
        if not row:
            row = WriteLedger(tenant=self.conv.tenant, awb=self.awb, action=action, payload=payload, idempotency_key=key)
            self.s.add(row)
        row.attempts = (row.attempts or 0) + 1
        row.updated_at = utcnow()
        add_event(self.s, self.conv, self.awb, "TMS_WRITE_REQUESTED", {"action": action, "payload": payload, "key": key})
        self.s.commit()     # never hold the database write lock while we wait on the TMS
        try:
            body = super().write(action, payload)
        except Exception as exc:
            row.status = "failed"
            row.response = {"error": str(exc)[:300], "code": getattr(exc, "code", None)}
            add_event(self.s, self.conv, self.awb, "TMS_WRITE_FAILED", {"action": action, "error": str(exc)[:300]})
            self.s.commit()
            raise
        row.status = "ok"
        row.response = {k: v for k, v in body.items() if not k.startswith("_")}
        add_event(self.s, self.conv, self.awb, "TMS_WRITE_OK",
                  {"action": action, "attempts": body.get("_attempts"), "recovered_by_readback": body.get("_recovered")})
        self.s.commit()
        return body


# ---------------------------------------------------------------------------
# Conversation lifecycle
# ---------------------------------------------------------------------------
def _store_messages(s, conv: Conversation, sender: str, texts: list[str]) -> None:
    now = utcnow()
    for txt in texts:
        s.add(Message(conversation_id=conv.id, sender=sender, text=txt, created_at=now))
    if texts and sender in ("agent", "ops"):
        conv.last_agent_at = now
        conv.agent_messages = (conv.agent_messages or 0) + len(texts)
        if not conv.first_contact_at:
            conv.first_contact_at = now
        add_event(s, conv, conv.awb, "MESSAGE_SENT", {"by": sender, "count": len(texts)})


def is_opted_out(s, tenant: str, ph: str | None, awb: str | None = None) -> bool:
    """Production: an opt-out covers the phone number (every future order). With awb given (the eval
    hooks), it covers that shipment only: the sandbox gives every test NDR the same phone number, so a
    per-phone rule would silence every later test after one STOP. The TMS's per-shipment flag applies too."""
    if not ph:
        return False
    if awb:
        return bool(s.query(OptOut).filter_by(tenant=tenant, phone_hash=ph, awb=awb).first()
                    or s.query(Conversation).filter_by(tenant=tenant, awb=awb, status="opted_out").first())
    return bool(s.query(OptOut).filter_by(tenant=tenant, phone_hash=ph).first())


def _shipment_or_none(api_key: str, awb: str) -> dict | None:
    """Best-effort read of the shipment before the first message (opt-out and RTO live in the TMS)."""
    try:
        return client_for(api_key).get_shipment(awb, max_attempts=3)
    except Exception as exc:  # noqa: BLE001 - local opt-out list still applies
        log.warning("shipment read before opening failed: %s", str(exc)[:120])
        return None


def start_conversation(ndr: dict, api_key: str, source: str = "poller") -> tuple[Conversation, list[str]]:
    tenant = tenant_of(api_key)
    brand = brands.get(ndr.get("brand"))
    ph = phone_hash(tenant, (ndr.get("customer") or {}).get("phone"))
    with session_scope() as s:
        if source != "eval":
            existing = (s.query(Conversation).filter_by(tenant=tenant, awb=ndr["awb"])
                        .filter(Conversation.status.notin_(TERMINAL)).first())
            if existing:
                return existing, []
        if ndr.get("ndr_id") and not s.query(SeenNdr).filter_by(tenant=tenant, ndr_id=ndr["ndr_id"]).first():
            s.add(SeenNdr(tenant=tenant, ndr_id=ndr["ndr_id"]))   # a demo or eval chat counts: the poller won't open it again
        state = initial_state(ndr, brand)
        conv = Conversation(tenant=tenant, awb=ndr["awb"], ndr_id=ndr.get("ndr_id"), brand=ndr.get("brand"),
                            reason_code=ndr.get("reason_code"), language=state["lang"], status="new", source=source,
                            ndr=ndr, state=state, phone_hash=ph)
        s.add(conv)
        s.flush()
        add_event(s, conv, conv.awb, "NDR_RECEIVED", {"reason": ndr.get("reason_code"), "attempt_no": ndr.get("attempt_no"),
                                                       "source": source})
        ship = _shipment_or_none(api_key, ndr["awb"])
        # eval hooks and desk demo chats use sandbox NDRs, which all share one phone number: scope to the shipment
        scope_awb = ndr["awb"] if source in ("eval", "demo") else None
        if ship and ship.get("opted_out") and ph and not is_opted_out(s, tenant, ph):
            s.add(OptOut(tenant=tenant, phone_hash=ph, awb=ndr["awb"]))   # the TMS remembers even if our DB was reset
            ndr = {**ndr, "opted_out": True}
        if ship and str(ship.get("status") or "").upper().startswith("RTO"):
            conv.status = "resolved"
            conv.state = {**state, "stage": "done", "outcome": {"action": "rto", "existing": True}}
            add_event(s, conv, conv.awb, "SKIPPED_ALREADY_RTO", {})
            return conv, []
        if is_opted_out(s, tenant, ph, scope_awb) or (ndr.get("opted_out") is True):
            conv.status = "opted_out"
            conv.state = {**state, "stage": "opted_out"}
            add_event(s, conv, conv.awb, "SKIPPED_OPTED_OUT", {})
            return conv, []
        msgs = opening_messages(ndr, state, brand, datetime.now(timezone.utc))
        _store_messages(s, conv, "agent", msgs)
        conv.status = "in_progress"
        return conv, msgs


def handle_customer_message(conv_id: str, text: str, api_key: str | None = None) -> list[str]:
    # NUL bytes break Postgres; a wall of digits would stall the parser: keep what a person could type
    text = (text or "").replace("\x00", " ").strip()[:1000]
    if not text:
        return []
    arrived = utcnow()            # taken before the lock: a double tap arrives before the first reply exists
    with tms_budget(settings.turn_budget_s):
        return _handle_customer_message(conv_id, text, api_key, arrived)


def _handle_customer_message(conv_id: str, text: str, api_key: str | None = None, arrived: datetime | None = None) -> list[str]:
    with _lock(conv_id):
        with session_scope() as s:
            conv = s.get(Conversation, conv_id)
            if conv is None:
                raise KeyError(conv_id)
            now = utcnow()
            prev = (s.query(Message).filter_by(conversation_id=conv.id, sender="customer")
                    .order_by(Message.id.desc()).first())
            dup = False
            if prev is not None and prev.text == text and arrived is not None:
                # a repeat is a duplicate only if it arrived before we had answered the first one (a double tap or a
                # resend while we were busy); "yes" then "yes" to two different questions are two real answers
                reply = (s.query(Message).filter(Message.conversation_id == conv.id, Message.sender != "customer",
                                                 Message.id > prev.id).order_by(Message.id).first())
                dup = reply is None or _aware(reply.created_at) > _aware(arrived)
            if dup:
                # the same message delivered twice (a double tap, a webhook retry): answered once, never twice
                add_event(s, conv, conv.awb, "DUPLICATE_MESSAGE_IGNORED", {"chars": len(text)})
                return []
            s.add(Message(conversation_id=conv.id, sender="customer", text=text, created_at=now))
            conv.last_customer_at = now
            add_event(s, conv, conv.awb, "MESSAGE_RECEIVED", {"chars": len(text)})
            s.commit()     # keep the message even if the TMS is slow, and free the write lock for other chats
            if conv.status == "human":
                # an ops agent has taken over, but STOP is the customer's right whoever is talking: opt out now
                if not understand(text, conv.language or "en").has("stop"):
                    return []
                key = api_key or _key_for(conv)
                if key:
                    add_event(s, conv, conv.awb, "STOP_DURING_TAKEOVER", {"agent": conv.handled_by})
                    return _run_engine(s, conv, key, text)
                if conv.phone_hash and not s.query(OptOut).filter_by(tenant=conv.tenant, phone_hash=conv.phone_hash).first():
                    s.add(OptOut(tenant=conv.tenant, phone_hash=conv.phone_hash, awb=conv.awb))
                conv.status = "opted_out"
                conv.state = {**(conv.state or {}), "stage": "opted_out", "optout_pending": True}
                return []
            key = api_key or _key_for(conv)
            if not key:
                # e.g. the app restarted and this tenant's key was only in memory. Keep answering: a STOP is still
                # honoured locally (and sent once the key is known again), and any write goes to the desk.
                add_event(s, conv, conv.awb, "ERROR", {"error": "no TMS key for tenant"})
                return _run_engine(s, conv, None, text)
            return _run_engine(s, conv, key, text)


def _apply_result(s, conv: Conversation, state: dict, result, sender: str = "agent", store: bool = True) -> list[str]:
    for etype, detail in result.events:
        if etype not in ("NLU",):
            add_event(s, conv, conv.awb, etype, detail)
    conv.state = state
    conv.language = state.get("lang", conv.language)
    if result.status:
        _set_status(s, conv, result.status, state)
    if state.get("outcome") and state["outcome"] != conv.outcome:
        conv.outcome = state["outcome"]
        add_event(s, conv, conv.awb, "OUTCOME_CAPTURED", {"action": state["outcome"].get("action"), "by": sender})
    if result.status == "opted_out" and conv.phone_hash:
        if not s.query(OptOut).filter_by(tenant=conv.tenant, phone_hash=conv.phone_hash).first():
            s.add(OptOut(tenant=conv.tenant, phone_hash=conv.phone_hash, awb=conv.awb))
        _close_other_chats(s, conv)
    if store:
        _store_messages(s, conv, "agent", result.replies)
    return result.replies


def _close_other_chats(s, conv: Conversation) -> None:
    """STOP is final: the customer's other open chats (same phone; same shipment for eval and demo chats, whose
    sandbox phone is shared) are closed silently, so no reminder or call goes out from them."""
    q = s.query(Conversation).filter(Conversation.tenant == conv.tenant, Conversation.id != conv.id,
                                     Conversation.status.notin_(list(TERMINAL)))
    q = q.filter(Conversation.awb == conv.awb) if conv.source in ("eval", "demo") else \
        q.filter(Conversation.phone_hash == conv.phone_hash)
    for other in q.all():
        st = dict(other.state or {})
        st["stage"] = "opted_out"
        other.state = st
        other.status = "opted_out"
        add_event(s, other, other.awb, "CLOSED_OPTED_OUT", {"reason": "STOP in another chat"})


def _run_engine(s, conv: Conversation, key: str, text: str) -> list[str]:
    """One agent turn on `text`: engine, events, status, outcome, opt-out list, stored replies."""
    brand = brands.get(conv.brand)
    state = copy.deepcopy(conv.state or {})
    ctx = LedgerCtx(client_for(key) if key else _NoKeyClient(), conv, s)
    result = Engine(conv.ndr, state, brand, ctx).handle(text)
    state["llm_calls"] = state.get("llm_calls", 0) + ctx.llm_calls
    return _apply_result(s, conv, state, result)


def _execute_outcome(s, conv: Conversation, key: str, pending: dict, sender: str,
                     quiet_if_pending: bool = False) -> tuple[list[str], str | None]:
    """Write an outcome through the same guarded path the agent uses (preflight, ledger, honest errors)."""
    brand = brands.get(conv.brand)
    state = copy.deepcopy(conv.state or {})
    state["pending"] = pending
    ctx = LedgerCtx(client_for(key), conv, s)
    result = Engine(conv.ndr, state, brand, ctx)._execute(pending)
    store = not (quiet_if_pending and result.status == "write_pending")
    return _apply_result(s, conv, state, result, sender, store=store), result.status


# ---------------------------------------------------------------------------
# Desk actions: the ops team can finish a conversation themselves
# ---------------------------------------------------------------------------
class OpsActionError(ValueError):
    pass


def ops_action(conv_id: str, agent: str, body: dict) -> dict:
    """Book a re-attempt, update the address, switch to prepaid or confirm RTO from the console."""
    from .agent import dates as D
    from .agent.pincodes import same_region
    action = body.get("action")
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if conv is None:
            raise KeyError(conv_id)
        if conv.status == "opted_out":
            raise OpsActionError("customer opted out")
        key = _key_for(conv)
        if not key:
            raise OpsActionError("no TMS key for this tenant")
        if action == "reattempt":
            try:
                d = datetime.fromisoformat(str(body.get("date"))).date()
            except ValueError:
                raise OpsActionError("date must be YYYY-MM-DD")
            ok, problem, _ = D.check_date(d, utcnow())
            if not ok:
                raise OpsActionError(f"date not allowed ({problem})")
            if body.get("slot") not in D.SLOTS:
                raise OpsActionError("slot must be morning, afternoon or evening")
            if not D.slot_open(d, body["slot"], utcnow()):
                raise OpsActionError("that slot is too late for today")
            pending = {"action": "reattempt", "date": d.isoformat(), "slot": body["slot"]}
        elif action == "address":
            line1, pin = (body.get("line1") or "").strip(), (body.get("pincode") or "").strip()
            if len(line1) < 3 or not (pin.isdigit() and len(pin) == 6):
                raise OpsActionError("line1 and a 6-digit pincode are required")
            if not same_region(pin, str((conv.ndr.get("address") or {}).get("pincode") or "")):
                raise OpsActionError("pincode is in a different region from the shipment's city")
            chk = client_for(key).check_pincode(pin)
            if not (chk.get("valid") and chk.get("serviceable")):
                raise OpsActionError("pincode is not serviceable")
            pending = {"action": "address_update", "line1": line1, "landmark": (body.get("landmark") or "-").strip() or "-",
                       "pincode": pin, "city": (conv.ndr.get("address") or {}).get("city", "")}
        elif action == "prepaid":
            pending = {"action": "prepaid"}
        elif action == "rto":
            pending = {"action": "rto", "reason": (body.get("reason") or "Return confirmed by the desk")[:200]}
        else:
            raise OpsActionError("action must be reattempt, address, prepaid or rto")
        if action == "reattempt":
            # two desk users at once, or the customer booked meanwhile: compare with the booking this desk user was
            # shown; if the TMS holds something else, say what, and let a second press move that one
            ship = client_for(key).get_shipment(conv.awb)
            nxt = ship.get("next_attempt") or {}
            st = dict(conv.state or {})
            out = conv.outcome or {}
            if "replaces" in body:
                # the console sends the booking it had on screen (null = none shown); a refusal stores what the TMS
                # held, so a second press by the same user can move it
                r = body.get("replaces") or None
                shown = {"date": r.get("date"), "slot": r.get("slot")} if isinstance(r, dict) else None
                shown = shown or st.get("tms_seen_booking")
            else:
                shown = st.get("tms_seen_booking") or (
                    {"date": out.get("date"), "slot": out.get("slot")} if out.get("action") == "reattempt" else None)
            on_file = {"date": nxt.get("date"), "slot": nxt.get("slot")}
            if str(ship.get("status") or "").upper() == "REATTEMPT_SCHEDULED" and nxt and \
                    (on_file["date"], on_file["slot"]) != (pending["date"], pending["slot"]):
                if shown != on_file:
                    conv.state = {**st, "tms_seen_booking": on_file}
                    s.commit()          # keep what we showed, so the second press goes through
                    raise OpsActionError(f"the TMS now has a re-attempt on {on_file['date']} ({on_file['slot']}). "
                                         "Press again to move it to the new slot.")
                st["replace_booking"] = on_file
            st.pop("tms_seen_booking", None)
            conv.state = st
        add_event(s, conv, conv.awb, "OPS_ACTION", {"agent": agent, "action": action})
        replies, status = _execute_outcome(s, conv, key, pending, sender=f"ops:{agent}")
        if conv.status == "human" or status in ("resolved",):
            conv.handled_by = agent if status != "resolved" else conv.handled_by
        return {"status": conv.status, "messages": replies}


def retry_write(conv_id: str) -> dict:
    """Retry a write that failed because the TMS was down (same idempotency key, so never doubled)."""
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        out = dict((conv.state or {}).get("outcome") or {})
        if conv.status != "write_pending" or out.get("write") != "pending":
            return {"status": conv.status, "messages": []}
        key = _key_for(conv)
        if not key:
            return {"status": conv.status, "messages": []}
        pending = {k: v for k, v in out.items() if k != "write"}
        state = dict(conv.state or {})
        state["write_retries"] = state.get("write_retries", 0) + 1
        state["last_write_retry"] = utcnow().timestamp()
        conv.state = state
        replies, status = _execute_outcome(s, conv, key, pending, sender="retry", quiet_if_pending=True)
        if status == "write_pending":
            # still down: we don't repeat "our system is slow" to the customer on every retry
            st = dict(conv.state or {})
            st["write_retries"] = state["write_retries"]
            st["last_write_retry"] = state["last_write_retry"]
            conv.state = st
            if st["write_retries"] >= 6:
                _set_status(s, conv, "needs_ops", st)
                add_event(s, conv, conv.awb, "WRITE_RETRY_GAVE_UP", {"retries": st["write_retries"]})
            return {"status": conv.status, "messages": []}
        return {"status": conv.status, "messages": replies}


def retry_optout(conv_id: str) -> bool:
    """A STOP we could not send to the TMS (it was down). Locally the customer is already silenced."""
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        state = dict(conv.state or {})
        if not state.get("optout_pending"):
            return True
        key = _key_for(conv)
        if not key:
            return False
        state["optout_retries"] = state.get("optout_retries", 0) + 1
        state["last_write_retry"] = utcnow().timestamp()
        try:
            LedgerCtx(client_for(key), conv, s).write("opt-out", {})
        except Exception as exc:  # noqa: BLE001
            conv.state = state
            if state["optout_retries"] == 6:
                add_event(s, conv, conv.awb, "OPT_OUT_RETRY_GAVE_UP", {"error": str(exc)[:200]})
            return False
        state.pop("optout_pending", None)
        conv.state = state
        add_event(s, conv, conv.awb, "TMS_OPT_OUT", {"retried": state["optout_retries"]})
        return True


def retry_tick(min_gap_s: int = 120) -> int:
    now = utcnow().timestamp()
    with session_scope() as s:
        ids = [c.id for c in s.query(Conversation).filter_by(status="write_pending").all()
               if now - (c.state or {}).get("last_write_retry", 0) >= min_gap_s]
        stops = [c.id for c in s.query(Conversation).filter_by(status="opted_out").all()
                 if (c.state or {}).get("optout_pending") and (c.state or {}).get("optout_retries", 0) < 30
                 and now - (c.state or {}).get("last_write_retry", 0) >= min_gap_s]
    done = 0
    for cid in stops:
        try:
            done += bool(retry_optout(cid))
        except Exception as exc:  # noqa: BLE001
            log.warning("opt-out retry failed: %s", str(exc)[:120])
    for cid in ids:
        try:
            if retry_write(cid)["status"] != "write_pending":
                done += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("write retry failed: %s", str(exc)[:120])
    return done


def _set_status(s, conv: Conversation, status: str, state: dict) -> None:
    if status == conv.status:
        return
    add_event(s, conv, conv.awb, "STATUS", {"from": conv.status, "to": status})
    conv.status = status
    if status in ("resolved", "opted_out", "closed_abuse") and not conv.resolved_at:
        conv.resolved_at = utcnow()
    if status == "needs_ops":
        add_event(s, conv, conv.awb, "HANDOFF", {"reason": "agent handed to ops"})


# Keys are kept in memory only; eval conversations carry their own key.
_tenant_keys: dict[str, str] = {}


def remember_key(api_key: str) -> None:
    _tenant_keys[tenant_of(api_key)] = api_key


def _key_for(conv: Conversation) -> str | None:
    if conv.tenant in _tenant_keys:
        return _tenant_keys[conv.tenant]
    if settings.tms_api_key and tenant_of(settings.tms_api_key) == conv.tenant:
        return settings.tms_api_key
    return None


# ---------------------------------------------------------------------------
# Ops actions
# ---------------------------------------------------------------------------
def takeover(conv_id: str, agent: str) -> None:
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        conv.handled_by = agent
        add_event(s, conv, conv.awb, "HUMAN_TAKEOVER", {"agent": agent, "previous": conv.status})
        conv.state = {**(conv.state or {}), "status_before_takeover": conv.status}
        conv.status = "human"


FINAL_STAGES = ("done", "opted_out", "closed")


def release(conv_id: str) -> list[str]:
    """Ops hands the conversation back to the agent.

    The agent restarts cleanly: a fresh state (only the language, the reminder count, pincodes
    already rejected and any outcome already written carry over), so nothing half-collected
    before or during the takeover is replayed. It then looks only at what the customer asked
    since the last reply from us. If there is a real query, it answers that; otherwise it says
    it is back and asks the one open question. Finished conversations are never restarted."""
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        old = dict(conv.state or {})
        prev = old.pop("status_before_takeover", "in_progress")
        add_event(s, conv, conv.awb, "HUMAN_RELEASED", {"agent": conv.handled_by})
        conv.handled_by = None
        if conv.status == "opted_out" or old.get("stage") == "opted_out":
            conv.state = {**old, "stage": "opted_out"}
            conv.status = "opted_out"           # a STOP during the takeover stands, whatever the desk's screen shows
            return []
        if old.get("stage") in FINAL_STAGES:
            conv.state = old
            conv.status = prev if prev not in ("needs_ops", "human") else "resolved"
            return []
        brand = brands.get(conv.brand)
        fresh = initial_state(conv.ndr, brand)
        fresh.update(stage="collect", lang=old.get("lang", fresh["lang"]),
                     reminders_sent=old.get("reminders_sent", 0),
                     rejected_pincodes=old.get("rejected_pincodes", []), outcome=old.get("outcome"))
        conv.state = fresh
        conv.status = "in_progress"
        add_event(s, conv, conv.awb, "AGENT_RESTARTED", {"carried": ["lang", "reminders_sent", "rejected_pincodes"]})
        # the customer's messages since our last reply (agent or ops), newest last
        msgs = s.query(Message).filter_by(conversation_id=conv.id).order_by(Message.id).all()
        pending = []
        for m in reversed(msgs):
            if m.sender != "customer":
                break
            pending.insert(0, m.text)
        latest = pending[-1] if pending else ""
        key = _key_for(conv)
        if latest and key:
            u = understand(latest, fresh["lang"])
            if not (set(u.intents) <= {"human", "greeting", "unknown"}):
                return _run_engine(s, conv, key, latest)
        reply = t("back_to_agent", fresh["lang"], question=focus_question(fresh, conv.ndr, brand))
        _store_messages(s, conv, "agent", [reply])
        return [reply]


def ops_message(conv_id: str, agent: str, text: str) -> None:
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        if conv.status == "opted_out":
            raise PermissionError("customer opted out")
        if makes_false_promise(text, cod_amount=(conv.ndr or {}).get("cod_amount")):
            add_event(s, conv, conv.awb, "SAFETY_BLOCK", {"by": agent, "reason": "promise"})
            raise PermissionError("blocked: the reply promises a refund, discount, cashback or free delivery")
        _store_messages(s, conv, "ops", [text])
        add_event(s, conv, conv.awb, "OPS_MESSAGE", {"agent": agent})


def ops_resolve(conv_id: str, agent: str, note: str = "") -> None:
    with _lock(conv_id), session_scope() as s:
        conv = s.get(Conversation, conv_id)
        _set_status(s, conv, "resolved", conv.state or {})
        conv.outcome = conv.outcome or {"action": "resolved_by_ops", "note": note}
        add_event(s, conv, conv.awb, "RESOLVED_BY_OPS", {"agent": agent, "note": note[:200]})


# ---------------------------------------------------------------------------
# Background work: reminders and polling
# ---------------------------------------------------------------------------
def reminder_tick(now: datetime | None = None) -> int:
    now = now or utcnow()
    sent = 0
    remind_before = now - timedelta(seconds=settings.reminder_after_s)
    handoff_before = now - timedelta(seconds=settings.handoff_after_s)
    calls: list[tuple[str, str | None]] = []
    with session_scope() as s:
        convs = s.query(Conversation).filter(Conversation.status.in_(["in_progress", "new"])).all()
        for conv in convs:
            last_agent = _aware(conv.last_agent_at)
            last_cust = _aware(conv.last_customer_at)
            waiting = last_agent and (not last_cust or last_cust < last_agent)
            if not waiting:
                continue
            state = dict(conv.state or {})
            if state.get("stage") in ("opted_out", "closed", "done", "handoff"):
                continue
            if is_opted_out(s, conv.tenant, conv.phone_hash, conv.awb if conv.source in ("eval", "demo") else None):
                # the customer said STOP in another chat (same shipment, or another order on the same phone):
                # close this one too, with no reminder and no call
                state["stage"] = "opted_out"
                conv.state = state
                conv.status = "opted_out"
                add_event(s, conv, conv.awb, "CLOSED_OPTED_OUT", {"reason": "STOP in another chat"})
                continue
            if conv.reminder_sent_at and (not last_cust or last_cust >= _aware(conv.reminder_sent_at)) and \
                    last_cust and last_agent < handoff_before:
                # answered the reminder, then went quiet again: the desk follows up (no second reminder)
                state["stage"] = "handoff"
                conv.state = state
                conv.status = "needs_ops"
                add_event(s, conv, conv.awb, "HANDOFF", {"reason": "no reply after answering the reminder"})
                continue
            if not conv.reminder_sent_at and last_agent < remind_before:
                msg = reminder_message(conv.ndr, state, brands.get(conv.brand))
                state["reminders_sent"] = 1
                conv.state = state
                conv.reminder_sent_at = now
                _store_messages(s, conv, "agent", [msg])
                add_event(s, conv, conv.awb, "REMINDER_SENT", {})
                sent += 1
            elif conv.reminder_sent_at and _aware(conv.reminder_sent_at) < handoff_before and \
                    (not last_cust or last_cust < _aware(conv.reminder_sent_at)) and \
                    settings.voice_enabled and not state.get("call_started_at"):
                # bonus: one keypad call before the desk takes it (never for STOP customers: filtered above)
                state["call_started_at"] = now.isoformat()
                conv.state = state
                calls.append((conv.id, ((conv.ndr or {}).get("customer") or {}).get("phone")))
            elif conv.reminder_sent_at and _aware(conv.reminder_sent_at) < handoff_before and \
                    (not last_cust or last_cust < _aware(conv.reminder_sent_at)) and \
                    (not state.get("call_started_at") or datetime.fromisoformat(state["call_started_at"]) < handoff_before):
                state["stage"] = "handoff"
                conv.state = state
                conv.status = "needs_ops"
                add_event(s, conv, conv.awb, "HANDOFF", {"reason": "no reply after one reminder"})
    for conv_id, phone in calls:                 # outside the DB session: a call is a network request
        from .voice import start_call
        start_call(conv_id, phone)
    return sent


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_sweep_cursor: dict[str, int] = {}


def poll_once(api_key: str, max_new: int | None = None, sweep_pages: int = 3) -> int:
    """Reads the NDR feed and starts a conversation for each NDR we have not seen.

    The feed is not sorted by time and new NDRs are appended at the end, so each cycle reads the first
    page (for the total), the last two pages (where new NDRs land), and the next few pages of a rolling
    sweep, so that every page is read every few cycles. Newest attempts are contacted first. A cycle costs
    at most 1 + 2 + sweep_pages requests against the 30/min limit."""
    tenant = tenant_of(api_key)
    remember_key(api_key)
    client = client_for(api_key)
    limit = max_new or settings.poll_max_new_per_cycle
    cutoff = utcnow() - timedelta(hours=settings.poll_max_age_h)
    per = 50
    first = client.list_ndrs("open", 1, per)
    total = int(first.get("total") or len(first.get("data") or []))
    last = max(1, -(-total // per))
    pages = {1: first}
    wanted = [p for p in (last, last - 1) if p > 1]
    middle = list(range(2, max(2, last - 1)))
    if middle:
        cur = _sweep_cursor.get(tenant, 0) % len(middle)
        wanted += [middle[(cur + i) % len(middle)] for i in range(min(sweep_pages, len(middle)))]
        _sweep_cursor[tenant] = cur + sweep_pages
    for p in dict.fromkeys(wanted):
        try:
            pages[p] = client.list_ndrs("open", p, per)
        except Exception as exc:  # noqa: BLE001 - the next cycle reads it again
            log.warning("ndr page %s failed: %s", p, str(exc)[:120])
    items = [n for d in pages.values() for n in (d.get("data") or [])]
    items = [n for n in items if not ((_parse_ts(n.get("attempted_at")) or utcnow()) < cutoff)]
    items.sort(key=lambda n: _parse_ts(n.get("attempted_at")) or utcnow(), reverse=True)
    started = 0
    for ndr in items:
        with session_scope() as s:
            if s.query(SeenNdr).filter_by(tenant=tenant, ndr_id=ndr["ndr_id"]).first():
                continue
            s.add(SeenNdr(tenant=tenant, ndr_id=ndr["ndr_id"]))
        start_conversation(ndr, api_key, source="poller")
        started += 1
        if started >= limit:
            break
    return started


def _parse_ts(v) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def ingest_webhook(api_key: str, payload: dict) -> bool:
    ndr = payload.get("data") or payload.get("ndr") or payload
    if not isinstance(ndr, dict) or not ndr.get("awb"):
        return False
    tenant = tenant_of(api_key)
    with session_scope() as s:
        if ndr.get("ndr_id") and s.query(SeenNdr).filter_by(tenant=tenant, ndr_id=ndr["ndr_id"]).first():
            return False
        if ndr.get("ndr_id"):
            s.add(SeenNdr(tenant=tenant, ndr_id=ndr["ndr_id"]))
    if not ndr.get("customer"):
        fetched = client_for(api_key).get_ndr(ndr["awb"])
        if not fetched:
            return False
        ndr = fetched
    start_conversation(ndr, api_key, source="webhook")
    return True
