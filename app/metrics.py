"""Ops metrics: contacted, resolved, rescued %, time to resolve, cost per rescue."""
from __future__ import annotations

from statistics import median

from .config import settings
from .db import Conversation, session_scope
from .llm import usage

RESCUE_ACTIONS = {"reattempt", "address_update", "prepaid"}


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
        rescued = [c for c in resolved if (c.outcome or {}).get("action") in RESCUE_ACTIONS]
        rto = [c for c in resolved if (c.outcome or {}).get("action") == "rto"]
        by_status: dict[str, int] = {}
        by_outcome: dict[str, int] = {}
        for c in convs:
            by_status[c.status] = by_status.get(c.status, 0) + 1
            a = (c.outcome or {}).get("action")
            if a:
                by_outcome[a] = by_outcome.get(a, 0) + 1
        ttr = []
        for c in resolved:
            if c.first_contact_at and c.resolved_at:
                a, b = c.first_contact_at, c.resolved_at
                if a.tzinfo is None and b.tzinfo is not None:
                    b = b.replace(tzinfo=None)
                if b.tzinfo is None and a.tzinfo is not None:
                    a = a.replace(tzinfo=None)
                ttr.append((b - a).total_seconds())
        messages = sum(c.agent_messages or 0 for c in convs)
        cost = usage.inr() + messages * settings.inr_per_message
        return {
            "ndrs": total,
            "contacted": len(contacted),
            "replied": len(replied),
            "reply_rate": round(len(replied) / len(contacted), 4) if contacted else 0,
            "resolved": len(resolved),
            "rescued": len(rescued),
            "rto_confirmed": len(rto),
            "rescued_pct": round(len(rescued) / len(contacted), 4) if contacted else 0,
            "median_time_to_resolve_s": round(median(ttr), 1) if ttr else None,
            "needs_ops": by_status.get("needs_ops", 0) + by_status.get("write_pending", 0),
            "human": by_status.get("human", 0),
            "opted_out": by_status.get("opted_out", 0),
            "by_status": by_status,
            "by_outcome": by_outcome,
            "llm_calls": usage.calls,
            "cost_inr": round(cost, 2),
            "cost_per_rescued_inr": round(cost / len(rescued), 2) if rescued else None,
        }
