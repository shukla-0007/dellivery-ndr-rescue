"""An in-memory TMS that mimics the sandbox, with fault injection.

Used by the test-suite and the offline eval harness (as an httpx.MockTransport), so we can
prove behaviour under 500s, 429s and "lost responses" (the write succeeds but the client
sees a 500) without touching the shared sandbox.
"""
from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta, timezone

import httpx

IST = timezone(timedelta(hours=5, minutes=30))
SERVICEABLE_PREFIXES = {"400", "110", "560", "411", "226", "800", "600", "641", "500", "302"}


class FakeTMS:
    def __init__(self, ndrs: list[dict] | None = None, *, p500: float = 0.0, p_lost: float = 0.0,
                 p429: float = 0.0, seed: int = 7, now: datetime | None = None):
        self.rng = random.Random(seed)
        self.p500, self.p_lost, self.p429 = p500, p_lost, p429
        self.now = now
        self.ndrs: dict[str, dict] = {}
        self.ships: dict[str, dict] = {}
        self.idem: dict[str, tuple[int, dict]] = {}
        self.writes: list[dict] = []          # every write that was *applied*
        self.requests: list[tuple[str, str]] = []
        for n in ndrs or []:
            self.add_ndr(n)

    # -- seeding -------------------------------------------------------------
    def add_ndr(self, ndr: dict) -> None:
        ndr = json.loads(json.dumps(ndr))
        ndr.setdefault("status", "open")
        self.ndrs[ndr["awb"]] = ndr
        self.ships[ndr["awb"]] = {
            "awb": ndr["awb"], "brand": ndr.get("brand"), "status": "NDR",
            "payment_mode": ndr.get("payment_mode", "COD"), "cod_amount": ndr.get("cod_amount"),
            "address": dict(ndr.get("address") or {}), "next_attempt": None, "opted_out": False,
            "timeline": [{"at": ndr.get("attempted_at"), "event": "DELIVERY_FAILED", "detail": ndr.get("reason_code")}],
        }

    def _today(self):
        return (self.now or datetime.now(timezone.utc)).astimezone(IST).date()

    # -- helpers -----------------------------------------------------------------
    @staticmethod
    def _json(status: int, body: dict, headers: dict | None = None) -> httpx.Response:
        return httpx.Response(status, json=body, headers=headers or {})

    def _err(self, status: int, code: str, msg: str) -> httpx.Response:
        return self._json(status, {"error": {"code": code, "message": msg}})

    def _event(self, awb: str, event: str, detail: str) -> None:
        self.ships[awb]["timeline"].append({"at": datetime.now(timezone.utc).isoformat(), "event": event, "detail": detail})

    def count(self, action: str, awb: str | None = None) -> int:
        return sum(1 for w in self.writes if w["action"] == action and (awb is None or w["awb"] == awb))

    # -- transport ---------------------------------------------------------------------
    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if not request.headers.get("Authorization", "").startswith("Bearer "):
            return self._err(401, "UNAUTHORIZED", "Missing or invalid API key")
        if self.p429 and self.rng.random() < self.p429:
            return self._json(429, {"error": {"code": "RATE_LIMITED", "message": "slow down"}}, {"Retry-After": "0"})
        if request.method == "GET":
            if self.p500 and self.rng.random() < self.p500:
                return self._err(500, "INTERNAL", "flaky")
            return self._get(request)
        if request.method == "POST":
            return self._post(request)
        return self._err(405, "METHOD", "not allowed")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def _get(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        q = request.url.params
        if path == "/v1/ndr":
            if q.get("awb"):
                items = [self.ndrs[q["awb"]]] if q["awb"] in self.ndrs else []
                return self._json(200, {"data": items, "page": 1, "per_page": 1, "total": len(items), "next_page": None})
            status = q.get("status", "open")
            page, per = int(q.get("page", 1)), min(50, int(q.get("per_page", 50)))
            items = [n for n in self.ndrs.values() if n.get("status") == status]
            chunk = items[(page - 1) * per: page * per]
            nxt = page + 1 if page * per < len(items) else None
            return self._json(200, {"data": chunk, "page": page, "per_page": per, "total": len(items), "next_page": nxt})
        m = re.fullmatch(r"/v1/shipments/([^/]+)", path)
        if m:
            ship = self.ships.get(m.group(1))
            return self._json(200, ship) if ship else self._err(404, "NOT_FOUND", "no such shipment")
        m = re.fullmatch(r"/v1/pincodes/([^/]+)", path)
        if m:
            pin = m.group(1)
            valid = bool(re.fullmatch(r"[1-9]\d{5}", pin))
            return self._json(200, {"pincode": pin, "valid": valid,
                                    "serviceable": valid and pin[:3] in SERVICEABLE_PREFIXES})
        return self._err(404, "NOT_FOUND", path)

    def _post(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content or b"{}")
        key = request.headers.get("Idempotency-Key")
        if key and key in self.idem:
            status, resp = self.idem[key]
            return self._json(status, resp)
        if self.p500 and self.rng.random() < self.p500:
            return self._err(500, "INTERNAL", "flaky")  # not applied
        m = re.fullmatch(r"/v1/shipments/([^/]+)/([a-z-]+)", path)
        if not m or m.group(1) not in self.ships:
            return self._err(404, "NOT_FOUND", path)
        awb, action = m.group(1), m.group(2)
        ship = self.ships[awb]
        status, resp = self._apply(awb, action, body, ship)
        if key and status < 300:
            self.idem[key] = (status, resp)
        if status < 300 and self.p_lost and self.rng.random() < self.p_lost:
            return self._err(500, "INTERNAL", "lost response")  # applied, but the client never hears
        return self._json(status, resp)

    def _apply(self, awb: str, action: str, body: dict, ship: dict) -> tuple[int, dict]:
        if action == "reattempt":
            try:
                d = datetime.strptime(body.get("date", ""), "%Y-%m-%d").date()
            except ValueError:
                return 422, {"error": {"code": "BAD_DATE", "message": "date must be YYYY-MM-DD"}}
            t = self._today()
            if not (t <= d <= t + timedelta(days=3)) or d.weekday() == 6:
                return 422, {"error": {"code": "BAD_DATE", "message": f"date must be between {t} and {t + timedelta(days=3)}"}}
            if body.get("slot") not in ("morning", "afternoon", "evening"):
                return 422, {"error": {"code": "BAD_SLOT", "message": "slot must be morning|afternoon|evening"}}
            ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            ship["status"] = "REATTEMPT_SCHEDULED"
            self._event(awb, "REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}")
        elif action == "address":
            pin = str(body.get("pincode", ""))
            if not re.fullmatch(r"\d{6}", pin):
                return 422, {"error": {"code": "BAD_PINCODE", "message": "pincode must be 6 digits"}}
            if pin[:3] not in SERVICEABLE_PREFIXES:
                return 422, {"error": {"code": "UNSERVICEABLE", "message": "pincode not serviceable"}}
            ship["address"] = {"line1": body.get("line1"), "landmark": body.get("landmark"),
                               "city": body.get("city"), "pincode": pin}
            ship["status"] = "ADDRESS_UPDATED"
            self._event(awb, "ADDRESS_UPDATED", pin)
        elif action == "payment-mode":
            if body.get("mode") != "prepaid":
                return 422, {"error": {"code": "BAD_MODE", "message": "mode must be prepaid"}}
            ship["payment_mode"] = "PREPAID"
            ship["payment_link"] = f"https://pay.example/{awb}"
            self._event(awb, "PAYMENT_MODE_CHANGED", "prepaid")
        elif action == "rto":
            ship["status"] = "RTO_CONFIRMED"
            self._event(awb, "RTO_CONFIRMED", body.get("reason", ""))
        elif action == "opt-out":
            ship["opted_out"] = True
            self._event(awb, "OPTED_OUT", "")
        else:
            return 404, {"error": {"code": "NOT_FOUND", "message": action}}
        self.writes.append({"awb": awb, "action": action, "body": body})
        out = {k: ship.get(k) for k in ("awb", "status", "next_attempt", "address", "payment_mode", "opted_out")}
        out["payment_link"] = ship.get("payment_link")
        return 200, out
