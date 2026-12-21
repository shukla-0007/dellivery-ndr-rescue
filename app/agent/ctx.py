"""Glue between the engine and the outside world (TMS client, clock, optional LLM)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from ..tms.client import TMSClient
from .nlu import Understanding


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

    def write(self, action: str, payload: dict) -> dict:
        if self.on_write_attempt:
            self.on_write_attempt(action, payload)
        if action == "reattempt":
            res = self.client.schedule_reattempt(self.awb, payload["date"], payload["slot"], "Rescued via chat")
        elif action == "address":
            res = self.client.update_address(self.awb, payload["line1"], payload["landmark"], payload["city"],
                                             payload["pincode"])
        elif action == "payment-mode":
            res = self.client.switch_to_prepaid(self.awb)
        elif action == "rto":
            res = self.client.confirm_rto(self.awb, payload.get("reason", ""))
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
