"""Background sync: pull Mintsoft orders, refresh DPD Local tracking."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .database import AsyncSessionLocal
from .dpd import dpd_client
from .mintsoft import mintsoft_client
from .models import Order, SyncState
from .sla import delivery_sla_met, transit_hours, warehouse_sla_met

log = logging.getLogger(__name__)


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    s = str(value)
    # Mintsoft's old-school WCF JSON sometimes returns "/Date(1234567890000)/"
    if s.startswith("/Date("):
        try:
            ms_str = s.replace("/Date(", "").rstrip(")/")
            for sep in ("+", "-"):
                if sep in ms_str[1:]:
                    ms_str = ms_str.split(sep)[0] if sep == "+" else ms_str.rsplit(sep, 1)[0]
                    break
            return datetime.utcfromtimestamp(int(ms_str) / 1000.0)
        except Exception:
            return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        pass
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _is_dpd(courier_name: str | None) -> bool:
    return bool(courier_name) and "dpd" in courier_name.lower()


def _extract_order_fields(raw: dict) -> dict:
    """Map a Mintsoft order dict to our DB columns (tolerant of field-name variants)."""
    def first(*keys):
        for k in keys:
            v = raw.get(k)
            if v not in (None, ""):
                return v
        return None

    order_id = first("ID", "Id", "OrderId", "OrderID")
    return {
        "id": int(order_id) if order_id is not None else None,
        "order_number": first("OrderNumber"),
        "external_reference": first("ExternalOrderReference", "ExternalReference"),
        "client_id": first("ClientId", "ClientID"),
        "client_name": first("ClientName", "Client"),
        "created_date": _parse_dt(first("OrderDate", "CreatedDate", "Created")),
        "dispatched_date": _parse_dt(first("DispatchedOn", "DispatchedDate", "Dispatched")),
        "courier_name": first("Courier", "CourierName"),
        "courier_service": first("CourierService", "ServiceName"),
        "tracking_number": first("TrackingNo", "TrackingNumber", "ConsignmentNumber"),
        "status": first("OrderStatus", "Status"),
        "ship_country": first("CountryCode", "Country"),
        "ship_postcode": first("Postcode", "PostalCode"),
    }


async def _get_state(session: AsyncSession, key: str) -> str | None:
    r = await session.get(SyncState, key)
    return r.value if r else None


async def _set_state(session: AsyncSession, key: str, value: str) -> None:
    r = await session.get(SyncState, key)
    if r:
        r.value = value
        r.updated_at = datetime.utcnow()
    else:
        session.add(SyncState(key=key, value=value, updated_at=datetime.utcnow()))


async def sync_orders_from_mintsoft(*, force_full_backfill: bool = False) -> dict:
    stats = {"fetched": 0, "inserted": 0, "updated": 0, "errors": 0}

    async with AsyncSessionLocal() as session:
        last_sync_str = await _get_state(session, "mintsoft_last_sync")

        if force_full_backfill or not last_sync_str:
            start = datetime.utcnow() - timedelta(days=settings.initial_backfill_days)
            log.info("Mintsoft FULL backfill from %s", start.isoformat())
        else:
            try:
                last_sync = datetime.fromisoformat(last_sync_str)
            except ValueError:
                last_sync = datetime.utcnow() - timedelta(days=settings.initial_backfill_days)
            start = last_sync - timedelta(days=2)
            log.info("Mintsoft incremental sync from %s", start.isoformat())

        end = datetime.utcnow()

        try:
            async for raw in mintsoft_client.iter_orders(start=start, end=end):
                stats["fetched"] += 1
                try:
                    fields = _extract_order_fields(raw)
                    if not fields["id"]:
                        continue
                    existing = await session.get(Order, fields["id"])
                    if existing is None:
                        o = Order(**fields)
                        if o.created_date and o.dispatched_date:
                            o.warehouse_sla_met = warehouse_sla_met(o.created_date, o.dispatched_date)
                        o.last_updated = datetime.utcnow()
                        session.add(o)
                        stats["inserted"] += 1
                    else:
                        changed = False
                        for k, v in fields.items():
                            if k == "id":
                                continue
                            if v is not None and getattr(existing, k) != v:
                                setattr(existing, k, v)
                                changed = True
                        if changed:
                            existing.last_updated = datetime.utcnow()
                            if existing.created_date and existing.dispatched_date:
                                existing.warehouse_sla_met = warehouse_sla_met(
                                    existing.created_date, existing.dispatched_date
                                )
                            stats["updated"] += 1
                except Exception as e:
                    log.exception("Failed to process order: %s", e)
                    stats["errors"] += 1

                if (stats["fetched"] % 500) == 0:
                    await session.commit()

            await _set_state(session, "mintsoft_last_sync", end.isoformat())
            await session.commit()
        except Exception as e:
            await session.rollback()
            log.exception("Mintsoft sync failed: %s", e)
            stats["errors"] += 1
            raise

    log.info("Mintsoft sync complete: %s", stats)
    return stats


async def refresh_dpd_tracking(limit: int = 500) -> dict:
    """Refresh DPD Local tracking for dispatched-but-not-delivered orders."""
    stats = {"checked": 0, "delivered": 0, "still_transit": 0, "errors": 0}

    async with AsyncSessionLocal() as session:
        q = (
            select(Order)
            .where(
                Order.courier_name.is_not(None),
                Order.dispatched_date.is_not(None),
                Order.tracking_number.is_not(None),
                Order.delivered_date.is_(None),
            )
            .order_by(Order.dispatched_date.desc())
            .limit(limit * 3)
        )
        rows = (await session.execute(q)).scalars().all()
        dpd_rows = [r for r in rows if _is_dpd(r.courier_name)][:limit]

        for o in dpd_rows:
            stats["checked"] += 1
            try:
                result = await dpd_client.track(o.tracking_number)
                if not result:
                    continue
                o.last_tracking_check = datetime.utcnow()
                o.last_tracking_event = (result.get("last_event") or "")[:255]
                o.tracking_status = result["status"]
                if result["status"] == "delivered" and result.get("delivered_at"):
                    o.delivered_date = result["delivered_at"]
                    o.delivery_sla_met = delivery_sla_met(o.dispatched_date, o.delivered_date)
                    o.transit_hours = transit_hours(o.dispatched_date, o.delivered_date)
                    stats["delivered"] += 1
                else:
                    stats["still_transit"] += 1
                o.last_updated = datetime.utcnow()
            except Exception as e:
                log.warning("DPD Local refresh failed for %s: %s", o.tracking_number, e)
                stats["errors"] += 1

            await asyncio.sleep(0.15)  # gentle throttle

            if (stats["checked"] % 50) == 0:
                await session.commit()

        await session.commit()

    log.info("DPD Local tracking refresh: %s", stats)
    return stats


async def full_sync_cycle() -> dict:
    log.info("Starting sync cycle")
    out: dict[str, Any] = {}
    try:
        out["mintsoft"] = await sync_orders_from_mintsoft()
    except Exception as e:
        out["mintsoft_error"] = str(e)
    try:
        out["dpd"] = await refresh_dpd_tracking()
    except Exception as e:
        out["dpd_error"] = str(e)
    return out
