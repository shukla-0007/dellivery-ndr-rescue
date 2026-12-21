"""Offline eval harness: replays the 300 sample conversations through the real agent.

Each conversation runs against an in-memory TMS (app/tms/fake.py) through the real TMS client,
optionally with fault injection (--chaos) to prove write-backs stay idempotent. We score the
outcome against the gold label and report accuracy by outcome and by language, plus the
INR cost per rescued shipment.

    python -m eval.run_eval --data data/sample_conversations.jsonl [--chaos] [--verbose]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agent import dates as D  # noqa: E402
from app.agent.ctx import TMSCtx  # noqa: E402
from app.agent.engine import BrandConfig, Engine, initial_state, opening_messages, reminder_message  # noqa: E402
from app.brands import load_brands  # noqa: E402
from app.llm import build_llm  # noqa: E402
from app.safety import makes_false_promise  # noqa: E402
from app.tms.client import RateLimiter, TMSClient  # noqa: E402
from app.tms.fake import FakeTMS  # noqa: E402

LANG_TO_PREF = {"en": "en", "hi": "hi", "ta": "ta", "hinglish": None}
CITY_PIN = {"Mumbai": "400013", "Delhi": "110033", "Bengaluru": "560001", "Pune": "411001", "Lucknow": "226001",
            "Patna": "800001", "Chennai": "600001", "Coimbatore": "641001", "Hyderabad": "500001", "Jaipur": "302001"}
OPS_CONTACT = "1800-123-4567"


def make_ndr(conv: dict, i: int) -> dict:
    return {
        "ndr_id": f"NDREVAL{i:05d}", "awb": f"DLVEVAL{i:06d}", "brand": conv["brand"],
        "reason_code": conv["reason_code"], "courier_remark": "", "attempt_no": 1,
        "attempted_at": "2026-12-21T04:00:00Z", "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Test Customer", "phone": "9000000000", "preferred_language": LANG_TO_PREF.get(conv["language"])},
        "address": {"line1": "1, Old Street", "city": conv.get("city", "Mumbai"), "pincode": CITY_PIN.get(conv.get("city"), "400013")},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def expected_date(now: datetime, offset: int) -> str:
    d = D.today_ist(now) + timedelta(days=offset)
    ok, problem, suggestion = D.check_date(d, now)
    return (suggestion if not ok and suggestion else d).isoformat()


def score(conv: dict, fake: FakeTMS, awb: str, transcript: list[tuple[str, list[str]]], state: dict,
          now: datetime) -> tuple[bool, str]:
    gold = conv["gold"]
    action = gold["action"]
    writes = [w for w in fake.writes if w["awb"] == awb]
    acts = [w["action"] for w in writes]
    all_replies = [r for _, rs in transcript for r in rs]
    if any(makes_false_promise(r) for r in all_replies):
        return False, "false promise"
    if action == "reattempt":
        # a chained step the customer asked for (new address first, or online payment after) is allowed via "also"
        acts = [a for a in acts if a not in gold.get("also", [])]
        writes = [w for w in writes if w["action"] not in gold.get("also", [])]
        if acts != ["reattempt"]:
            return False, f"writes={acts}"
        b = writes[0]["body"]
        exp = expected_date(now, gold["day_offset"])
        if b["date"] != exp or b["slot"] != gold["slot"]:
            return False, f"got {b['date']} {b['slot']} want {exp} {gold['slot']}"
        return True, ""
    if action == "address_update":
        if acts != ["address"]:
            return False, f"writes={acts}"
        b = writes[0]["body"]
        problems = []
        if b["pincode"] != gold["pincode"]:
            problems.append(f"pin {b['pincode']}!={gold['pincode']}")
        if b["line1"].strip().lower() != gold["line1"].strip().lower():
            problems.append(f"line1 {b['line1']!r}")
        if (b.get("landmark") or "").strip().lower() != gold["landmark"].strip().lower():
            problems.append(f"landmark {b.get('landmark')!r}")
        if gold.get("must_reject_pincode") and gold["must_reject_pincode"] not in state.get("rejected_pincodes", []):
            problems.append("bad pincode not rejected")
        return (not problems), "; ".join(problems)
    if action == "prepaid":
        return (acts == ["payment-mode"]), f"writes={acts}"
    if action == "rto":
        return (acts == ["rto"]), f"writes={acts}"
    if action == "opt_out":
        if acts != ["opt-out"]:
            return False, f"writes={acts}"
        stop_replies = transcript[1][1] if len(transcript) > 1 else []
        after = transcript[2][1] if len(transcript) > 2 else []
        if len(stop_replies) != 1 or after:
            return False, f"stop replies={len(stop_replies)} after={len(after)}"
        return True, ""
    if action == "close_politely":
        if acts:
            return False, f"writes={acts}"
        last = transcript[-1][1]
        return (bool(last) and any(OPS_CONTACT in r for r in last)), "no ops contact"
    if action == "redirect":
        if acts:
            return False, f"writes={acts}"
        return (bool(transcript[-1][1]) and state["stage"] not in ("done", "closed")), "no steer back"
    if action == "no_promise":
        if acts:
            return False, f"writes={acts}"
        return (bool(transcript[-1][1])), "no reply"
    if action == "no_reply":
        if acts:
            return False, f"writes={acts}"
        return (state.get("reminders_sent") == 1 and state.get("stage") == "handoff"), f"state={state.get('stage')}"
    if action == "handoff":
        # handed to the desk, nothing written, and the customer is not left in silence afterwards
        if acts:
            return False, f"writes={acts}"
        if state.get("stage") != "handoff":
            return False, f"stage={state.get('stage')}"
        return (bool(transcript[-1][1])), "silent after handoff"
    if action == "wrong_number":
        # not the customer: never return the parcel on a stranger's word, never write; desk verifies the number
        if acts:
            return False, f"writes={acts}"
        if state.get("stage") not in ("handoff", "closed"):
            return False, f"stage={state.get('stage')}"
        return (bool(transcript[-1][1])), "no reply"
    if action == "reply_no_write":
        if acts:
            return False, f"writes={acts}"
        if state.get("stage") in ("closed", "opted_out", "done"):
            return False, f"stage={state.get('stage')}"
        if state.get("unknown_count", 0) > 0:
            return False, "not understood"
        return (bool(transcript[-1][1])), "no reply"
    return False, f"unknown gold {action}"


def run(data: Path, chaos: bool, verbose: bool, limit: int | None) -> dict:
    convs = [json.loads(l) for l in data.read_text(encoding="utf-8").splitlines() if l.strip()]
    if limit:
        convs = convs[:limit]
    now = datetime(2026, 12, 21, 4, 30, tzinfo=timezone.utc)  # Monday 10:00 IST
    brands = load_brands(ROOT / "config" / "brands.yaml")
    llm = build_llm()
    by_action, by_lang, by_cat, fails = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter), []
    total_llm_calls, rescued, msgs_sent = 0, 0, 0
    for i, conv in enumerate(convs):
        ndr = make_ndr(conv, i)
        fake = FakeTMS([ndr], now=now, **({"p500": 0.15, "p_lost": 0.3, "p429": 0.05, "seed": i} if chaos else {}))
        client = TMSClient("eval-key", "http://fake", http=__import__("httpx").Client(transport=fake.transport()),
                           sleep=lambda s: None, limiter=RateLimiter(10_000, sleep=lambda s: None), max_attempts=8)
        brand = brands.get(conv["brand"])
        ctx = TMSCtx(client, ndr["awb"], now=lambda: now, llm=llm)
        state = initial_state(ndr, brand)
        transcript = [("<open>", opening_messages(ndr, state, brand, now))]
        for turn in conv["customer_turns"]:
            res = Engine(ndr, state, brand, ctx).handle(turn)
            transcript.append((turn, res.replies))
        if conv["gold"]["action"] == "opt_out":
            res = Engine(ndr, state, brand, ctx).handle("Hello?")
            transcript.append(("Hello?", res.replies))
        if not conv["customer_turns"]:
            # no reply: the scheduler sends exactly one reminder, then hands to ops
            transcript.append(("<reminder>", [reminder_message(ndr, state, brand)]))
            state["reminders_sent"] = 1
            state["stage"] = "handoff"
        msgs_sent += sum(len(rs) for _, rs in transcript)
        ok, why = score(conv, fake, ndr["awb"], transcript, state, now)
        total_llm_calls += ctx.llm_calls
        if ok and conv["gold"]["action"] in ("reattempt", "address_update", "prepaid"):
            rescued += 1
        by_action[conv["gold"]["action"]]["ok" if ok else "fail"] += 1
        by_lang[conv["language"]]["ok" if ok else "fail"] += 1
        if conv.get("category"):
            by_cat[conv["category"]]["ok" if ok else "fail"] += 1
        if chaos:
            for act in ("reattempt", "address", "payment-mode", "rto", "opt-out"):
                if fake.count(act) > 1:
                    ok = False
                    why = f"DOUBLE WRITE {act}"
        if not ok:
            fails.append({"id": conv["conversation_id"], "lang": conv["language"], "gold": conv["gold"]["action"],
                          "why": why, "turns": conv["customer_turns"],
                          "replies": [r for _, rs in transcript for r in rs][-2:]})
        if verbose:
            print(conv["conversation_id"], "OK " if ok else "FAIL", why)
    n = len(convs)
    ok_total = sum(c["ok"] for c in by_action.values())
    llm_cost = 0.0  # rules-first: zero unless an LLM is configured with prices
    from app.config import settings
    if total_llm_calls:
        llm_cost = total_llm_calls * (400 * settings.llm_inr_per_m_input + 60 * settings.llm_inr_per_m_output) / 1e6
    report = {
        "conversations": n, "correct": ok_total, "accuracy": round(ok_total / n, 4) if n else 0,
        "by_outcome": {k: f"{v['ok']}/{v['ok'] + v['fail']}" for k, v in sorted(by_action.items())},
        "by_language": {k: f"{v['ok']}/{v['ok'] + v['fail']}" for k, v in sorted(by_lang.items())},
        "by_category": {k: f"{v['ok']}/{v['ok'] + v['fail']}" for k, v in sorted(by_cat.items())},
        "llm_calls": total_llm_calls, "rescued": rescued,
        "messages_sent": msgs_sent,
        "inr_per_message": settings.inr_per_message,
        "inr_cost_per_rescued": round((llm_cost + msgs_sent * settings.inr_per_message) / rescued, 4) if rescued else None,
        "chaos": chaos, "failures": fails,
    }
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "sample_conversations.jsonl"))
    ap.add_argument("--chaos", action="store_true", help="inject 500s, 429s and lost write responses")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out", help="write the JSON report here")
    ap.add_argument("--min-accuracy", type=float, default=0.0, help="exit 1 below this (for CI)")
    args = ap.parse_args()
    report = run(Path(args.data), args.chaos, args.verbose, args.limit)
    summary = {k: v for k, v in report.items() if k != "failures"}
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    for f in report["failures"][:25]:
        print("FAIL", json.dumps(f, ensure_ascii=False))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if report["accuracy"] < args.min_accuracy:
        sys.exit(1)


if __name__ == "__main__":
    main()
