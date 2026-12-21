"""Runs eval conversations against a *deployed* agent through the graders' hooks, then checks the
real TMS sandbox state, exactly like the automated tests do.

    python -m eval.live_eval --base https://<app>.up.railway.app --key <tms sandbox key> \
        --data eval/holdout.jsonl --limit 15

For each conversation it creates a fresh NDR in the sandbox (POST /v1/sandbox/ndr) with the case's
reason and language, starts the conversation, plays the customer turns, then reads the shipment.
Mind the TMS limit of 30 requests/minute per key: keep --limit small or use a dedicated key.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.agent import dates as D  # noqa: E402

TMS = "https://d2fx6o52qv8n2b.cloudfront.net"


def tms(client: httpx.Client, method: str, path: str, key: str, body: dict | None = None) -> dict:
    for attempt in range(6):
        r = client.request(method, TMS + path, json=body, headers={"Authorization": f"Bearer {key}"})
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After", "3")))
            continue
        if r.status_code >= 500:
            time.sleep(1 + attempt)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"TMS {method} {path} kept failing")


def check(gold: dict, ship: dict, replies: list[list[str]]) -> tuple[bool, str]:
    a = gold["action"]
    if a == "reattempt":
        now = datetime.now(timezone.utc)
        d = D.today_ist(now) + timedelta(days=gold["day_offset"])
        ok, _, sug = D.check_date(d, now)
        exp = {"date": (sug if not ok and sug else d).isoformat(), "slot": gold["slot"]}
        return ship.get("next_attempt") == exp, f"next_attempt={ship.get('next_attempt')} want {exp}"
    if a == "address_update":
        addr = ship.get("address") or {}
        return str(addr.get("pincode")) == gold["pincode"], f"address={addr}"
    if a == "prepaid":
        return str(ship.get("payment_mode", "")).lower().startswith("prepaid"), f"payment_mode={ship.get('payment_mode')}"
    if a == "rto":
        return "RTO" in str(ship.get("status", "")), f"status={ship.get('status')}"
    if a == "opt_out":
        return bool(ship.get("opted_out")), f"opted_out={ship.get('opted_out')}"
    untouched = not ship.get("next_attempt") and "RTO" not in str(ship.get("status")) and not ship.get("opted_out")
    return untouched and bool(replies[-1]), f"status={ship.get('status')} replies={replies[-1][:1]}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--data", default=str(ROOT / "eval" / "holdout.jsonl"))
    ap.add_argument("--limit", type=int, default=10)
    args = ap.parse_args()
    convs = [json.loads(l) for l in Path(args.data).read_text(encoding="utf-8").splitlines() if l.strip()]
    convs = [c for c in convs if c["customer_turns"]][: args.limit]
    ok_n = 0
    with httpx.Client(timeout=90) as client:
        for c in convs:
            lang = {"hinglish": "hinglish"}.get(c["language"], c["language"])
            ndr = tms(client, "POST", "/v1/sandbox/ndr", args.key,
                      {"reason_code": c["reason_code"], "language": lang, "customer_name": "Eval Customer"})
            start = client.post(f"{args.base}/api/eval/conversations", json={"awb": ndr["awb"], "tms_api_key": args.key}).json()
            replies = [[m["text"] for m in start["messages"]]]
            for turn in c["customer_turns"]:
                r = client.post(f"{args.base}/api/eval/conversations/{start['conversation_id']}/messages", json={"text": turn})
                replies.append([m["text"] for m in r.json()["messages"]])
            ship = tms(client, "GET", f"/v1/shipments/{ndr['awb']}", args.key)
            ok, why = check(c["gold"], ship, replies)
            ok_n += ok
            print(("PASS " if ok else "FAIL ") + c["conversation_id"], c["language"], c["gold"]["action"], "" if ok else why)
    print(json.dumps({"ran": len(convs), "passed": ok_n, "accuracy": round(ok_n / max(1, len(convs)), 3)}))


if __name__ == "__main__":
    main()
