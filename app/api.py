"""FastAPI routes for dashboard data."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .database import get_session
from .models import Order, SyncState
from .sla import percentile
from .sync import full_sync_cycle, refresh_dpd_tracking, sync_orders_from_mintsoft

router = APIRouter(prefix="/api")


def _date_filter(start: datetime | None, end: datetime | None):
    conds = []
    if start:
        conds.append(Order.created_date >= start)
    if end:
        conds.append(Order.created_date < end)
    return conds


def _parse_range(days: int | None, start: str | None, end: str | None) -> tuple[datetime, datetime]:
    if start and end:
        return datetime.fromisoformat(start), datetime.fromisoformat(end)
    d = days or 30
    end_dt = datetime.utcnow() + timedelta(days=1)
    return end_dt - timedelta(days=d + 1), end_dt


@router.get("/clients")
async def list_clients(session: AsyncSession = Depends(get_session)) -> list[str]:
    q = select(Order.client_name).where(Order.client_name.is_not(None)).distinct()
    rows = (await session.execute(q)).scalars().all()
    return sorted({r for r in rows if r})


@router.get("/couriers")
async def list_couriers(session: AsyncSession = Depends(get_session)) -> list[str]:
    q = select(Order.courier_name).where(Order.courier_name.is_not(None)).distinct()
    rows = (await session.execute(q)).scalars().all()
    return sorted({r for r in rows if r})


@router.get("/summary")
async def get_summary(
    days: int | None = 30,
    start: str | None = None,
    end: str | None = None,
    client: str | None = None,
    courier: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    start_dt, end_dt = _parse_range(days, start, end)
    conds = _date_filter(start_dt, end_dt)
    if client:
        conds.append(Order.client_name == client)
    if courier:
        conds.append(Order.courier_name == courier)

    base = select(Order).where(and_(*conds)) if conds else select(Order)
    orders = (await session.execute(base)).scalars().all()

    total = len(orders)
    dispatched = [o for o in orders if o.dispatched_date]
    delivered = [o for o in orders if o.delivered_date]
    wh_eligible = [o for o in orders if o.created_date and o.dispatched_date]
    wh_met = [o for o in wh_eligible if o.warehouse_sla_met is True]
    del_eligible = [o for o in delivered if o.dispatched_date]
    del_met = [o for o in del_eligible if o.delivery_sla_met is True]
    transits = [o.transit_hours for o in delivered if o.transit_hours is not None]

    return {
        "date_range": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
        "total_orders": total,
        "dispatched": len(dispatched),
        "delivered": len(delivered),
        "in_transit": len(dispatched) - len(delivered),
        "warehouse_sla": {
            "eligible": len(wh_eligible),
            "met": len(wh_met),
            "rate": round(len(wh_met) / len(wh_eligible) * 100, 1) if wh_eligible else None,
        },
        "delivery_sla": {
            "eligible": len(del_eligible),
            "met": len(del_met),
            "rate": round(len(del_met) / len(del_eligible) * 100, 1) if del_eligible else None,
        },
        "transit_time_hours": {
            "n": len(transits),
            "mean": round(sum(transits) / len(transits), 1) if transits else None,
            "median": round(percentile(transits, 50), 1) if transits else None,
            "p90": round(percentile(transits, 90), 1) if transits else None,
        },
    }


@router.get("/by-client")
async def by_client(
    days: int | None = 30,
    start: str | None = None,
    end: str | None = None,
    courier: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    start_dt, end_dt = _parse_range(days, start, end)
    conds = _date_filter(start_dt, end_dt)
    if courier:
        conds.append(Order.courier_name == courier)

    q = select(Order).where(and_(*conds)) if conds else select(Order)
    orders = (await session.execute(q)).scalars().all()

    by_client_map: dict[str, list[Order]] = {}
    for o in orders:
        key = o.client_name or "(no client)"
        by_client_map.setdefault(key, []).append(o)

    out: list[dict[str, Any]] = []
    for client_name, group in by_client_map.items():
        wh_elig = [o for o in group if o.created_date and o.dispatched_date]
        wh_met = [o for o in wh_elig if o.warehouse_sla_met is True]
        delivered = [o for o in group if o.delivered_date and o.dispatched_date]
        del_met = [o for o in delivered if o.delivery_sla_met is True]
        transits = [o.transit_hours for o in delivered if o.transit_hours is not None]
        out.append(
            {
                "client": client_name,
                "total_orders": len(group),
                "dispatched": sum(1 for o in group if o.dispatched_date),
                "delivered": len(delivered),
                "warehouse_sla_rate": round(len(wh_met) / len(wh_elig) * 100, 1) if wh_elig else None,
                "delivery_sla_rate": round(len(del_met) / len(delivered) * 100, 1) if delivered else None,
                "median_transit_hours": round(percentile(transits, 50), 1) if transits else None,
                "p90_transit_hours": round(percentile(transits, 90), 1) if transits else None,
            }
        )
    out.sort(key=lambda r: r["total_orders"], reverse=True)
    return out


@router.get("/orders")
async def list_orders(
    days: int | None = 30,
    start: str | None = None,
    end: str | None = None,
    client: str | None = None,
    courier: str | None = None,
    status: str | None = Query(None, description="dispatched|delivered|in_transit|breached"),
    limit: int = 200,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    start_dt, end_dt = _parse_range(days, start, end)
    conds = _date_filter(start_dt, end_dt)
    if client:
        conds.append(Order.client_name == client)
    if courier:
        conds.append(Order.courier_name == courier)
    if status == "delivered":
        conds.append(Order.delivered_date.is_not(None))
    elif status == "in_transit":
        conds.append(and_(Order.dispatched_date.is_not(None), Order.delivered_date.is_(None)))
    elif status == "dispatched":
        conds.append(Order.dispatched_date.is_not(None))
    elif status == "breached":
        conds.append(or_(Order.warehouse_sla_met.is_(False), Order.delivery_sla_met.is_(False)))

    count_q = select(func.count()).select_from(Order)
    if conds:
        count_q = count_q.where(and_(*conds))
    total = (await session.execute(count_q)).scalar() or 0

    q = select(Order)
    if conds:
        q = q.where(and_(*conds))
    q = q.order_by(Order.created_date.desc()).limit(limit).offset(offset)
    rows = (await session.execute(q)).scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "orders": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "client": o.client_name,
                "courier": o.courier_name,
                "service": o.courier_service,
                "tracking_number": o.tracking_number,
                "created_date": o.created_date.isoformat() if o.created_date else None,
                "dispatched_date": o.dispatched_date.isoformat() if o.dispatched_date else None,
                "delivered_date": o.delivered_date.isoformat() if o.delivered_date else None,
                "warehouse_sla_met": o.warehouse_sla_met,
                "delivery_sla_met": o.delivery_sla_met,
                "transit_hours": o.transit_hours,
                "tracking_status": o.tracking_status,
                "last_event": o.last_tracking_event,
                "country": o.ship_country,
                "postcode": o.ship_postcode,
            }
            for o in rows
        ],
    }


@router.post("/sync/run")
async def trigger_sync() -> dict:
    return await full_sync_cycle()


@router.post("/sync/orders")
async def trigger_orders_sync(full: bool = False) -> dict:
    return await sync_orders_from_mintsoft(force_full_backfill=full)


@router.post("/sync/tracking")
async def trigger_tracking_refresh(limit: int = 500) -> dict:
    return await refresh_dpd_tracking(limit=limit)


@router.get("/sync/status")
async def sync_status(session: AsyncSession = Depends(get_session)) -> dict:
    rows = (await session.execute(select(SyncState))).scalars().all()
    return {r.key: {"value": r.value, "updated_at": r.updated_at.isoformat()} for r in rows}
