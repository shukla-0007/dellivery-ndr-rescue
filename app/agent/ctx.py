"""Glue between the engine and the outside world (TMS client, clock, optional LLM)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from ..tms.client import TMSClient
from .nlu import Understanding


class AlreadyActioned(Exception):
    """The shipment already carries an outcome (booked, returning, opted out); writing again would
    double-book the courier or contradict the TMS."""

    def __init__(self, kind: str, detail: dict | None = None):
        super().__init__(kind)
        self.kind = kind
        self.detail = detail or {}


GUARDED = ("reattempt", "rto", "address", "payment-mode")


class TMSCtx:
    def __init__(self, client: TMSClient, awb: str, *, now: Callable[[], datetime] | None = None,
                 llm=None, on_write: Callable[[str, dict, dict], None] | None = None,
                 on_write_attempt: Callable[[str, dict], None] | None = None):
        self.client = client
        self.awb = awb
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.llm = llm
        self.on_write = on_write
        self.on_write_attempt = on_write_attempt
        self.llm_calls = 0

    def now(self) -> datetime:
        return self._now()

    def check_pincode(self, pincode: str) -> dict:
        return self.client.check_pincode(pincode)

    def preflight(self, action: str, payload: dict) -> dict | None:
        """Read the shipment before any outcome write. Returns a body when the exact same outcome is
        already there (nothing to do), raises AlreadyActioned when a different one is."""
        if action not in GUARDED:
            return None
        ship = self.client.get_shipment(self.awb)   # TMSUnavailable propagates: fail closed
        status = str(ship.get("status") or "").upper()
        if ship.get("opted_out"):
            raise AlreadyActioned("opted_out")
        if status.startswith("RTO"):
            if action == "rto":
                return {**ship, "_already": True}
            raise AlreadyActioned("rto")
        if action == "payment-mode" and str(ship.get("payment_mode") or "").lower().startswith("prepaid"):
            return {**ship, "_already": True}
        nxt = ship.get("next_attempt") or {}
        if action == "reattempt" and status == "REATTEMPT_SCHEDULED" and nxt:
            if nxt.get("date") == payload["date"] and nxt.get("slot") == payload["slot"]:
                return {**ship, "_already": True}
            rep = payload.get("replaces") or {}
            if rep.get("date") == nxt.get("date") and rep.get("slot") == nxt.get("slot"):
                return None        # the customer is moving the booking we made, and it is still the one on file
            raise AlreadyActioned("reattempt", {"date": nxt.get("date"), "slot": nxt.get("slot")})
        return None

    def write(self, action: str, payload: dict) -> dict:
        same = self.preflight(action, payload)
        if same is not None:
            return {**same, "_recovered": False, "_attempts": 0, "_idempotency_key": None}
        if self.on_write_attempt:
            self.on_write_attempt(action, payload)
        salt = payload.get("_salt")
        if action == "reattempt":
            res = self.client.schedule_reattempt(self.awb, payload["date"], payload["slot"], "Rescued via chat", salt=salt)
        elif action == "address":
            res = self.client.update_address(self.awb, payload["line1"], payload["landmark"], payload["city"],
                                             payload["pincode"], salt=salt)
        elif action == "payment-mode":
            res = self.client.switch_to_prepaid(self.awb, salt=salt)
        elif action == "rto":
            res = self.client.confirm_rto(self.awb, payload.get("reason", ""), salt=salt)
        elif action == "opt-out":
            res = self.client.opt_out(self.awb)
        else:
            raise ValueError(action)
        body = dict(res.body or {})
        body["_recovered"] = res.recovered_by_readback
        body["_attempts"] = res.attempts
        body["_idempotency_key"] = res.idempotency_key
        if self.on_write:
            self.on_write(action, payload, body)
        return body

    def llm_classify(self, text: str, state: dict, ndr: dict) -> Understanding | None:
        if not self.llm:
            return None
        self.llm_calls += 1
        return self.llm.classify(text, state, ndr)
