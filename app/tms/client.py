"""Resilient client for the Dellivery TMS API.

What it guarantees:
* Rate limiting: a sliding-window limiter per API key (default 28/min, under the 30/min cap),
  shared by every caller in the process, plus honouring Retry-After on 429.
* Retries with exponential backoff and jitter on 5xx, timeouts and connection errors.
* Pagination: iter_ndrs() walks every page until next_page is null.
* Idempotent writes: every write carries a deterministic Idempotency-Key derived from
  (tenant, awb, action, payload), the same key on every retry, so the TMS dedupes. When a
  write's outcome is ambiguous (5xx, timeout, lost response), the client reads the shipment
  back before retrying and stops as soon as the TMS shows the change already applied.
  So a lost response never turns into a second reschedule.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import contextlib
import contextvars
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Iterator

import httpx
from urllib.parse import quote

log = logging.getLogger("tms")


class TMSError(Exception):
    def __init__(self, message: str, status: int | None = None, code: str | None = None,
                 body: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.body = body


class TMSValidationError(TMSError):
    """The TMS rejected the request (4xx other than 429). Not retried."""


class TMSUnavailable(TMSError):
    """Retries exhausted."""


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------
class RateLimiter:
    """Sliding-window limiter: at most `limit` calls in any `window` seconds."""

    def __init__(self, limit: int, window: float = 60.0, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.limit = max(1, limit)
        self.window = window
        self.clock = clock
        self.sleep = sleep
        self.calls: deque[float] = deque()
        self.blocked_until = 0.0
        self.lock = threading.Lock()

    def acquire(self) -> float:
        """Blocks until a call is allowed. Returns seconds waited."""
        waited = 0.0
        while True:
            with self.lock:
                now = self.clock()
                while self.calls and now - self.calls[0] >= self.window:
                    self.calls.popleft()
                wait = 0.0
                if now < self.blocked_until:
                    wait = self.blocked_until - now
                elif len(self.calls) >= self.limit:
                    wait = self.window - (now - self.calls[0]) + 0.01
                if wait <= 0:
                    self.calls.append(now)
                    return waited
            self.sleep(wait)
            waited += wait

    def block_for(self, seconds: float) -> None:
        with self.lock:
            self.blocked_until = max(self.blocked_until, self.clock() + seconds)


_limiters: dict[str, RateLimiter] = {}
_limiters_lock = threading.Lock()


def limiter_for(api_key: str, limit: int) -> RateLimiter:
    with _limiters_lock:
        lim = _limiters.get(api_key)
        if lim is None:
            lim = _limiters[api_key] = RateLimiter(limit)
        return lim


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------
def make_idempotency_key(api_key: str, awb: str, action: str, payload: dict) -> str:
    tenant = hashlib.sha256(api_key.encode()).hexdigest()[:8]
    canon = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(f"{tenant}|{awb}|{action}|{canon}".encode()).hexdigest()[:32]
    return f"ndr-{action}-{digest}"


@dataclass
class WriteResult:
    action: str
    awb: str
    idempotency_key: str
    attempts: int
    recovered_by_readback: bool
    body: dict


def _verify(action: str, payload: dict, shipment: dict) -> bool:
    """Does the shipment already reflect this write?"""
    if not shipment:
        return False
    if action == "reattempt":
        na = shipment.get("next_attempt") or {}
        return na.get("date") == payload.get("date") and na.get("slot") == payload.get("slot")
    if action == "address":
        addr = shipment.get("address") or {}
        same = (str(addr.get("pincode")) == str(payload.get("pincode"))
                and (addr.get("line1") or "").strip().lower() == (payload.get("line1") or "").strip().lower())
        lm = (payload.get("landmark") or "").strip().lower()
        if "landmark" in addr:
            return same and (addr.get("landmark") or "").strip().lower() == lm
        # the shipment doesn't show the landmark: a read-back can't prove a landmark was saved, so keep
        # retrying with the same key (the TMS dedupes it) instead of calling it done
        return same and lm in ("", "-")
    if action == "payment-mode":
        return str(shipment.get("payment_mode", "")).lower().startswith("prepaid")
    if action == "rto":
        return "RTO" in str(shipment.get("status", "")).upper()
    if action == "opt-out":
        return bool(shipment.get("opted_out"))
    return False


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar("tms_deadline", default=None)


@contextlib.contextmanager
def tms_budget(seconds: float):
    """All TMS calls inside share one time budget (one hook call must answer in about 20 s, even if the TMS hangs).
    When it runs out, no new request is sent: the caller gets TMSUnavailable, so a write is held, never guessed."""
    tok = _DEADLINE.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _DEADLINE.reset(tok)


class TMSClient:
    def __init__(self, api_key: str, base_url: str, *, rate_per_minute: int = 28, timeout: float = 10.0,
                 max_attempts: int = 6, http: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep, limiter: RateLimiter | None = None,
                 on_call: Callable[[dict], None] | None = None):
        if not api_key:
            raise ValueError("TMS api key is required")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.max_attempts = max_attempts
        self.sleep = sleep
        self.http = http or httpx.Client(timeout=timeout)
        self.limiter = limiter or limiter_for(api_key, rate_per_minute)
        self.on_call = on_call
        self._pincode_cache: dict[str, dict] = {}

    # -- low level ----------------------------------------------------------
    def _headers(self, idem_key: str | None) -> dict:
        h = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        if idem_key:
            h["Idempotency-Key"] = idem_key
        return h

    def _backoff(self, attempt: int) -> float:
        return min(4.0, 0.4 * (2 ** attempt)) * (0.5 + random.random() / 2)

    def _send(self, method: str, path: str, body: dict | None, idem_key: str | None) -> httpx.Response:
        deadline = _DEADLINE.get()
        kw = {}
        if deadline is not None:
            left = deadline - time.monotonic()
            if left < 1.0:
                raise TMSUnavailable(f"{method} {path}: out of time for this request")
            kw["timeout"] = min(left, 8.0)
        self.limiter.acquire()
        t0 = time.monotonic()
        resp = self.http.request(method, self.base_url + path, json=body, headers=self._headers(idem_key), **kw)
        if self.on_call:
            try:
                self.on_call({"method": method, "path": path, "status": resp.status_code,
                              "ms": int((time.monotonic() - t0) * 1000)})
            except Exception:  # pragma: no cover
                pass
        return resp

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float:
        try:
            return max(0.5, float(resp.headers.get("Retry-After", "2")))
        except ValueError:
            return 2.0

    @staticmethod
    def _error(resp: httpx.Response) -> TMSError:
        try:
            body = resp.json()
        except Exception:
            body = {"raw": resp.text[:300]}
        err = (body or {}).get("error", {}) if isinstance(body, dict) else {}
        cls = TMSValidationError if 400 <= resp.status_code < 500 else TMSError
        return cls(err.get("message") or f"HTTP {resp.status_code}", status=resp.status_code,
                   code=err.get("code"), body=body)

    def _get(self, path: str, max_attempts: int | None = None) -> dict:
        attempts = max_attempts or self.max_attempts
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                resp = self._send("GET", path, None, None)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = exc
                log.warning("TMS GET %s transport error (%s), attempt %d", path, type(exc).__name__, attempt + 1)
                self.sleep(self._backoff(attempt))
                continue
            if resp.status_code == 429:
                ra = self._retry_after(resp)
                self.limiter.block_for(ra)
                last = self._error(resp)
                continue
            if resp.status_code >= 500:
                last = self._error(resp)
                log.warning("TMS GET %s -> %d, attempt %d", path, resp.status_code, attempt + 1)
                self.sleep(self._backoff(attempt))
                continue
            if resp.status_code >= 400:
                raise self._error(resp)
            return resp.json()
        raise TMSUnavailable(f"GET {path} failed after {attempts} attempts: {last}")

    # -- reads ----------------------------------------------------------------
    def list_ndrs(self, status: str = "open", page: int = 1, per_page: int = 50) -> dict:
        return self._get(f"/v1/ndr?status={status}&page={page}&per_page={per_page}")

    def iter_ndrs(self, status: str = "open", per_page: int = 50, max_pages: int | None = None) -> Iterator[dict]:
        page: int | None = 1
        seen = 0
        while page:
            data = self.list_ndrs(status, page, per_page)
            for item in data.get("data", []):
                yield item
            seen += 1
            if max_pages and seen >= max_pages:
                return
            page = data.get("next_page")

    def get_ndr(self, awb: str) -> dict | None:
        data = self._get(f"/v1/ndr?awb={quote(awb, safe='')}")
        items = [i for i in (data.get("data") or []) if str(i.get("awb")) == awb]   # "#" or "&" must not match another
        return items[0] if items else None

    def get_shipment(self, awb: str, max_attempts: int | None = None) -> dict:
        return self._get(f"/v1/shipments/{quote(awb, safe='')}", max_attempts)

    def check_pincode(self, pincode: str) -> dict:
        if pincode in self._pincode_cache:
            return self._pincode_cache[pincode]
        res = self._get(f"/v1/pincodes/{pincode}")
        self._pincode_cache[pincode] = res
        return res

    # -- writes ---------------------------------------------------------------
    def _write(self, awb: str, action: str, payload: dict, salt: str | None = None) -> WriteResult:
        # salt: set when the same outcome is written again after a different one (address A, B, then A again),
        # so the TMS doesn't replay the first response from its idempotency cache instead of applying it
        key = make_idempotency_key(self.api_key, awb, action, {**payload, "_g": salt} if salt else payload)
        path = f"/v1/shipments/{quote(awb, safe='')}/{action}"
        last: Exception | None = None
        ambiguous = False
        for attempt in range(self.max_attempts):
            if ambiguous:
                # The previous attempt may have succeeded. Look before retrying.
                try:
                    ship = self.get_shipment(awb, max_attempts=2)
                    if _verify(action, payload, ship):
                        log.info("TMS %s %s confirmed by read-back after ambiguous failure", action, awb)
                        return WriteResult(action, awb, key, attempt, True, ship)
                except TMSError as exc:
                    log.warning("read-back for %s %s failed: %s", action, awb, exc)
            try:
                resp = self._send("POST", path, payload, key)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = exc
                ambiguous = True
                log.warning("TMS POST %s transport error (%s), attempt %d", path, type(exc).__name__, attempt + 1)
                self.sleep(self._backoff(attempt))
                continue
            if resp.status_code == 429:
                self.limiter.block_for(self._retry_after(resp))
                last = self._error(resp)
                continue  # 429 means the write was not processed
            if resp.status_code >= 500:
                last = self._error(resp)
                ambiguous = True
                log.warning("TMS POST %s -> %d, attempt %d", path, resp.status_code, attempt + 1)
                self.sleep(self._backoff(attempt))
                continue
            if resp.status_code == 409:
                # Conflict: often "already applied". Check before giving up.
                ship = self.get_shipment(awb, max_attempts=2)
                if _verify(action, payload, ship):
                    return WriteResult(action, awb, key, attempt + 1, True, ship)
                raise self._error(resp)
            if resp.status_code >= 400:
                raise self._error(resp)
            try:
                body = resp.json()
            except Exception:
                body = {}
            return WriteResult(action, awb, key, attempt + 1, False, body)
        # Final read-back before declaring failure
        if ambiguous:
            try:
                ship = self.get_shipment(awb, max_attempts=2)
                if _verify(action, payload, ship):
                    return WriteResult(action, awb, key, self.max_attempts, True, ship)
            except TMSError:
                pass
        raise TMSUnavailable(f"POST {path} failed after {self.max_attempts} attempts: {last}")

    def schedule_reattempt(self, awb: str, date: str, slot: str, note: str = "", salt: str | None = None) -> WriteResult:
        payload = {"date": date, "slot": slot}
        if note:
            payload["note"] = note
        return self._write(awb, "reattempt", payload, salt)

    def update_address(self, awb: str, line1: str, landmark: str, city: str, pincode: str,
                       salt: str | None = None) -> WriteResult:
        return self._write(awb, "address", {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}, salt)

    def switch_to_prepaid(self, awb: str, salt: str | None = None) -> WriteResult:
        return self._write(awb, "payment-mode", {"mode": "prepaid"}, salt)

    def confirm_rto(self, awb: str, reason: str, salt: str | None = None) -> WriteResult:
        return self._write(awb, "rto", {"reason": reason}, salt)

    def opt_out(self, awb: str) -> WriteResult:
        return self._write(awb, "opt-out", {})

    # -- sandbox / misc ---------------------------------------------------------
    def register_webhook(self, url: str) -> dict:
        resp = self._send("POST", "/v1/webhooks", {"url": url}, None)
        if resp.status_code >= 400:
            raise self._error(resp)
        return resp.json()

    def create_sandbox_ndr(self, reason_code: str, language: str, customer_name: str) -> dict:
        resp = self._send("POST", "/v1/sandbox/ndr",
                          {"reason_code": reason_code, "language": language, "customer_name": customer_name}, None)
        if resp.status_code >= 400:
            raise self._error(resp)
        return resp.json()
