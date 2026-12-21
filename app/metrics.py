"""Ops metrics: contacted, resolved, rescued %, RTO rate, time to first contact and to resolve, cost per rescue.

Times are measured from the failed delivery attempt (the NDR's attempted_at), because the client's targets
("reach every customer within 30 minutes", "median time to resolve under 2 hours") start there.
Cost = WhatsApp messages we sent x INR_PER_MESSAGE (default 0.115, Meta's India utility/service rate
from Oct 2026, before GST) + LLM tokens at LLM_INR_PER_M_* (0 on the free tier)."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median

from .config import settings
from .db import Conversation, session_scope

RESCUE_ACTIONS = {"reattempt", "address_update", "prepaid"}


def _utc(x) -> datetime | None:
    if x is None:
        return None
    if isinstance(x, str):
        try:
            x = datetime.fromisoformat(x.replace("Z", "+00:00"))
        except ValueError:
            return None
    return x if x.tzinfo else x.replace(tzinfo=timezone.utc)


def _secs(a, b) -> float | None:
    a, b = _utc(a), _utc(b)
    return (b - a).total_seconds() if a and b else None


def compute(filters: dict | None = None) -> dict:
    with session_scope() as s:
        q = s.query(Conversation)
        for k in ("brand", "reason_code", "language", "source"):
            if filters and filters.get(k):
                q = q.filter(getattr(Conversation, k) == filters[k])
        convs = q.all()
        total = len(convs)
        contacted = [c for c in convs if (c.agent_messages or 0) > 0]
        replied = [c for c in contacted if c.last_customer_at]
        resolved = [c for c in convs if c.status == "resolved"]
        rescued = [c for c in resolved if (c.outcome or {}).get("action") in RESCUE_ACTIONS and not (c.outcome or {}).get("existing")]
        rto = [c for c in resolved if (c.outcome or {}).get("action") == "rto" and not (c.outcome or {}).get("existing")]
        by_status: dict[str, int] = {}
        by_outcome: dict[str, int] = {}
        for c in convs:
            by_status[c.status] = by_status.get(c.status, 0) + 1
            a = (c.outcome or {}).get("action")
            if a:
                by_outcome[a] = by_outcome.get(a, 0) + 1
        ttr, ttfc = [], []
        for c in convs:
            failed_at = (c.ndr or {}).get("attempted_at") or c.created_at
            if c.first_contact_at:
                v = _secs(failed_at, c.first_contact_at)
                if v is not None and v >= 0:
                    ttfc.append(v)
            if c in resolved and c.resolved_at:
                v = _secs(failed_at, c.resolved_at)
                if v is not None and v >= 0:
                    ttr.append(v)
        reattempts = [c for c in rescued if (c.outcome or {}).get("action") == "reattempt"]
        llm_calls = sum((c.state or {}).get("llm_calls", 0) for c in convs)
        messages = sum(c.agent_messages or 0 for c in convs)
        llm_inr = llm_calls * (400 * settings.llm_inr_per_m_input + 60 * settings.llm_inr_per_m_output) / 1e6
        cost = llm_inr + messages * settings.inr_per_message
        return {
            "ndrs": total,
            "contacted": len(contacted),
            "replied": len(replied),
            "reply_rate": round(len(replied) / len(contacted), 4) if contacted else 0,
            "resolved": len(resolved),
            "rescued": len(rescued),
            "rto_confirmed": len(rto),
            "rescued_pct": round(len(rescued) / len(contacted), 4) if contacted else 0,
            "rto_rate": round(len(rto) / len(contacted), 4) if contacted else 0,
            "reattempts_booked": len(reattempts),
            "median_time_to_first_contact_s": round(median(ttfc), 1) if ttfc else None,
            "contacted_within_30m_pct": round(sum(1 for x in ttfc if x <= 1800) / len(ttfc), 4) if ttfc else None,
            "median_time_to_resolve_s": round(median(ttr), 1) if ttr else None,
            "needs_ops": by_status.get("needs_ops", 0) + by_status.get("write_pending", 0),
            "human": by_status.get("human", 0),
            "opted_out": by_status.get("opted_out", 0),
            "by_status": by_status,
            "by_outcome": by_outcome,
            "llm_calls": llm_calls,
            "inr_per_message": settings.inr_per_message,
            "cost_inr": round(cost, 2),
            "cost_per_rescued_inr": round(cost / len(rescued), 2) if rescued else None,
        }
