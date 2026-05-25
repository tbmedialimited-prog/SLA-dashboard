"""SLA calculation rules.

  Warehouse SLA: order created on a working day before cutoff (default 13:00 UK)
    must dispatch same working day. After cutoff or non-working day -> next
    working day.

  Delivery SLA: delivered within DPD_DELIVERY_SLA_DAYS working days of dispatch.

All datetimes in the DB are UTC-naive. We convert to Europe/London for
business-day arithmetic.
"""
from __future__ import annotations

from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

from .config import settings

UK_TZ = ZoneInfo("Europe/London")
UTC = ZoneInfo("UTC")


def _to_uk(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UK_TZ)


def _is_working_day(d: date) -> bool:
    # Mon-Fri. (Bank holidays not modeled; add a list if needed.)
    return d.weekday() < 5


def _next_working_day(d: date) -> date:
    nxt = d + timedelta(days=1)
    while not _is_working_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def expected_dispatch_date(created_utc: datetime) -> date:
    local = _to_uk(created_utc)
    cutoff = time(settings.warehouse_cutoff_hour, settings.warehouse_cutoff_minute)
    if _is_working_day(local.date()) and local.time() <= cutoff:
        return local.date()
    return _next_working_day(local.date())


def warehouse_sla_met(created_utc: datetime, dispatched_utc: datetime | None) -> bool | None:
    if dispatched_utc is None:
        return None
    expected = expected_dispatch_date(created_utc)
    dispatched_local = _to_uk(dispatched_utc).date()
    return dispatched_local <= expected


def add_working_days(start: date, n: int) -> date:
    cur = start
    added = 0
    while added < n:
        cur = _next_working_day(cur)
        added += 1
    return cur


def delivery_sla_met(
    dispatched_utc: datetime | None,
    delivered_utc: datetime | None,
    sla_days: int | None = None,
) -> bool | None:
    if dispatched_utc is None or delivered_utc is None:
        return None
    sla_days = sla_days if sla_days is not None else settings.dpd_delivery_sla_days
    dispatched_local_date = _to_uk(dispatched_utc).date()
    delivered_local_date = _to_uk(delivered_utc).date()
    deadline = add_working_days(dispatched_local_date, sla_days)
    return delivered_local_date <= deadline


def transit_hours(dispatched_utc: datetime | None, delivered_utc: datetime | None) -> float | None:
    if dispatched_utc is None or delivered_utc is None:
        return None
    return (delivered_utc - dispatched_utc).total_seconds() / 3600.0


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return s[f]
    return s[f] + (s[c] - s[f]) * (k - f)
