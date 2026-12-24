# Walkthrough notes

## 1. Role-play: explaining a wrong reschedule to Ritu (Dellivery ops head)

> **Ritu:** A courier in Pune went to a customer on Sunday. Your bot booked it. Couriers get penalised for this. What happened?

**Own it first.** "That's on us. The customer was booked for the wrong day and your courier made a wasted trip. Here's what happened, what we've already done and what changes."

**What happened (from the shipment timeline in the console):** show the AWB's timeline: NDR received, the customer's message, what the agent read back ("Sunday 27 Dec, morning"), the customer's "yes", the TMS write with its idempotency key, and the courier's attempt. The timeline tells us which of three failures it was:
1. *We parsed the day wrong* (for example "Monday" read as the wrong week). The read-back says the wrong date and the customer said yes anyway.
2. *We wrote twice* (a retry after a lost response). The ledger shows two keys for one AWB.
3. *The TMS accepted an invalid date.* Our validation should have stopped it either way.

**What we did today:** called the customer with the desk and rebooked them by hand. Checked every re-attempt booked in the last 7 days for the same pattern with one ledger query (duplicate AWB, Sunday dates, dates outside +3 days). Listed any other affected shipments for her team.

**What changes:** a regression test for that exact message. If it was case 1: tighten the parser and always show the full date ("Mon, 28 Dec") in the read-back, which we already do. If case 2: it can't recur, because each write carries a deterministic key and is read back before any retry (chaos test: 90% lost responses, still one write). Plus an alert on any second re-attempt for the same AWB.

**What I won't do:** blame the customer for saying "yes", or the TMS for accepting it.

## 2. Scoping trade-offs

| Chose | Over | Why |
|---|---|---|
| Rules-first agent, LLM as an optional fallback | LLM-first | ₹0 per rescue (finance's line is ₹10), deterministic, no PII to vendors, 300/300 on the samples (they reuse ~140 distinct messages, so the blind sets in the README are the honest score). Cost: phrasing is less flexible. Mitigated by the fallback and the desk hand-off. |
| Web chat with WhatsApp's shape | Real WhatsApp Business API | Meta approval and template review take weeks. The engine is channel-agnostic, so WhatsApp is an adapter later. |
| Confirm before every write | Writing as soon as we understand | One extra turn, in exchange for no wrong bookings. Couriers get penalised for wrong ones. |
| Polling as source of truth | Webhook only | Karan said the webhook drops events. The webhook is a deduped fast path. |
| One reminder then the desk | Multiple nudges | Ritu: "we don't spam". |
| SQLite default, Postgres optional | Mandatory Postgres | Zero-cost demo. Postgres is one variable on Railway. |
| Shared ops token | Full auth/roles | Pilot with one desk. SSO is week 3+. |

## 3. What I would measure in week 1 of a real rollout

1. **Safety first (daily, target zero):** double re-attempts per AWB, Sunday or out-of-window bookings, messages after STOP, replies the no-promise guard blocked, PII found in logs.
2. **Reach:** % of NDRs messaged within 30 minutes of `attempted_at`; message delivery failures.
3. **Engagement:** reply rate by language, reason and brand; reply time.
4. **Resolution:** rescued % (re-attempt, address, prepaid), RTO confirmed %, median time to resolve, hand-off rate and why (no reply, unknown, human asked, TMS down).
5. **Quality:** desk audits of 50 random conversations a day (was the outcome right?), and how often customers say "no" at the read-back (a proxy for misunderstanding).
6. **Business (lagging):** re-attempt delivery success vs. the desk's, RTO rate on pilot brands vs. a holdout, ₹ cost per rescued shipment.
7. **System:** TMS 5xx/429 rate, retries per write, writes recovered by read-back, p95 reply latency.
