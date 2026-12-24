"""Re-attempt date rules: today to 3 days ahead (IST), never on a Sunday."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from .nlu import DayRef

IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS_AHEAD = 3
SLOTS = ("morning", "afternoon", "evening")


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()


LAST_SAME_DAY_HOUR = 17  # after 5pm IST we stop offering "today" (the TMS still accepts it if asked)


def allowed_dates(now: datetime | None = None) -> list[date]:
    t = today_ist(now)
    hour = (now or datetime.now(timezone.utc)).astimezone(IST).hour
    start = 1 if hour >= LAST_SAME_DAY_HOUR else 0
    days = [t + timedelta(days=i) for i in range(start, MAX_DAYS_AHEAD + 1) if (t + timedelta(days=i)).weekday() != 6]
    return days or [t + timedelta(days=MAX_DAYS_AHEAD)]


def resolve_day(ref: DayRef, now: datetime | None = None) -> date | None:
    t = today_ist(now)
    if ref.offset is not None:
        return t + timedelta(days=ref.offset)
    if ref.weekday is not None:
        delta = (ref.weekday - t.weekday()) % 7
        return t + timedelta(days=delta)
    if ref.day_of_month is not None:
        month = ref.month or t.month
        year = t.year
        try:
            d = date(year, month, ref.day_of_month)
        except ValueError:
            return None
        if d < t:
            # "5th" said on the 28th means next month; "Jan 2" said in Dec means next year
            if ref.month is None:
                m2, y2 = (t.month % 12) + 1, t.year + (1 if t.month == 12 else 0)
                try:
                    d = date(y2, m2, ref.day_of_month)
                except ValueError:
                    return None
            else:
                try:
                    d = date(year + 1, month, ref.day_of_month)
                except ValueError:
                    return None
        return d
    return None


SLOT_END_HOUR = {"morning": 12, "afternoon": 16, "evening": 20}


def slot_open(d: date, slot: str, now: datetime | None = None) -> bool:
    """A slot today can be booked until an hour before it ends; the courier needs time to get there."""
    now = now or datetime.now(timezone.utc)
    if d != today_ist(now):
        return d > today_ist(now)
    local = now.astimezone(IST)
    return local.hour + local.minute / 60 < SLOT_END_HOUR.get(slot, 20) - 1


def check_date(d: date, now: datetime | None = None) -> tuple[bool, str | None, date | None]:
    """Returns (ok, problem, suggestion). problem is one of past, sunday, too_far."""
    t = today_ist(now)
    allowed = allowed_dates(now)
    if d < t:
        return False, "past", allowed[0] if allowed else None
    if d.weekday() == 6 and d <= t + timedelta(days=MAX_DAYS_AHEAD):
        nxt = next((a for a in allowed if a > d), None) or (allowed[-1] if allowed else None)
        return False, "sunday", nxt
    if d > t + timedelta(days=MAX_DAYS_AHEAD):
        return False, "too_far", allowed[-1] if allowed else None
    return True, None, None
