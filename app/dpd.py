"""DPD Local (Geopost) tracking API client.

Auth (DPD Local):
  POST {base}/user/?action=login
    Headers:
      Authorization: Basic base64(username:password)
      Accept: application/json
      Content-Type: application/json
      GeoClient: account/<accountNumber>     <-- DPD Local REQUIRES this
  -> { "data": { "geoSession": "..." } }

Tracking lookup:
  GET {base}/shipping/shipment/_search?searchType=trackingReferences&searchKeyword=<consignment>
    Headers:
      GeoSession: <token>
      Accept: application/json

History (per shipment):
  GET {base}/shipping/shipment/{shipmentId}/tracking
"""
from __future__ import annotations

import asyncio
import base64
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from .config import settings

log = logging.getLogger(__name__)


class DPDError(Exception):
    pass


class DPDLocalClient:
    def __init__(self) -> None:
        self.base_url = settings.dpd_base_url.rstrip("/")
        self.username = settings.dpd_username
        self.password = settings.dpd_password
        self.account_number = settings.dpd_account_number
        self._session_token: str | None = None
        self._session_obtained_at: datetime | None = None
        self._session_ttl = timedelta(minutes=30)
        self._lock = asyncio.Lock()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0))

    async def close(self) -> None:
        await self._client.aclose()

    async def _ensure_session(self, force: bool = False) -> str:
        async with self._lock:
            now = datetime.utcnow()
            if (
                not force
                and self._session_token
                and self._session_obtained_at
                and (now - self._session_obtained_at) < self._session_ttl
            ):
                return self._session_token

            if not self.username or not self.password:
                raise DPDError("DPD_USERNAME / DPD_PASSWORD not set in .env")
            if not self.account_number:
                raise DPDError("DPD_ACCOUNT_NUMBER not set in .env (required for DPD Local)")

            creds = base64.b64encode(
                f"{self.username}:{self.password}".encode("utf-8")
            ).decode("ascii")
            url = f"{self.base_url}/user/?action=login"
            headers = {
                "Authorization": f"Basic {creds}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "GeoClient": f"account/{self.account_number}",
            }
            if settings.debug_api:
                log.info("DPD Local auth: POST %s (account=%s)", url, self.account_number)
            r = await self._client.post(url, headers=headers)
            if r.status_code != 200:
                raise DPDError(f"DPD Local auth failed: {r.status_code} {r.text[:300]}")
            try:
                data = r.json()
            except Exception:
                raise DPDError(f"DPD Local auth returned non-JSON: {r.text[:300]}")
            session = (data.get("data") or {}).get("geoSession") or data.get("geoSession")
            if not session:
                raise DPDError(f"DPD Local auth gave no geoSession: {data}")
            self._session_token = session
            self._session_obtained_at = now
            return session

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        for attempt in (1, 2):
            session = await self._ensure_session(force=(attempt == 2))
            headers = kwargs.pop("headers", {}) if attempt == 1 else kwargs.get("headers", {})
            headers = {
                **headers,
                "GeoSession": session,
                "GeoClient": f"account/{self.account_number}",
                "Accept": "application/json",
            }
            url = f"{self.base_url}{path}"
            if settings.debug_api:
                log.info("DPD Local %s %s", method, url)
            r = await self._client.request(method, url, headers=headers, **kwargs)
            if r.status_code in (401, 403) and attempt == 1:
                continue
            if r.status_code >= 400:
                raise DPDError(f"DPD Local {method} {path} -> {r.status_code}: {r.text[:300]}")
            if not r.content:
                return None
            try:
                return r.json()
            except Exception:
                return r.text
        raise DPDError("Unreachable")

    async def track(self, consignment: str) -> dict | None:
        """
        Look up tracking for a consignment number.
        Returns: { consignment, status, delivered_at, last_event, raw }
        """
        if not consignment:
            return None

        path = (
            "/shipping/shipment/_search"
            f"?searchPage=1&searchPageSize=10"
            f"&searchType=trackingReferences&searchKeyword={consignment}"
        )
        try:
            data = await self._request("GET", path)
        except DPDError as e:
            log.warning("DPD Local track %s failed: %s", consignment, e)
            return {
                "consignment": consignment,
                "status": "not_found",
                "delivered_at": None,
                "last_event": str(e),
                "raw": None,
            }

        shipments = (data.get("data") or {}).get("shipments") or []
        if not shipments:
            return {
                "consignment": consignment,
                "status": "not_found",
                "delivered_at": None,
                "last_event": None,
                "raw": data,
            }

        sh = shipments[0]
        shipment_id = sh.get("shipmentId") or sh.get("shipmentReference")
        events: list[dict] = []
        if shipment_id:
            try:
                history = await self._request("GET", f"/shipping/shipment/{shipment_id}/tracking")
                events = (history.get("data") or {}).get("trackingEvent") or []
            except DPDError as e:
                log.debug("DPD Local history fetch failed for %s: %s", shipment_id, e)

        return _normalize(consignment, sh, events, raw=data)


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


_DELIVERED_KEYWORDS = ("delivered", "out for delivery completed", "consignment delivered")


def _normalize(consignment: str, shipment: dict, events: list[dict], raw: dict) -> dict:
    tracking_status = (shipment.get("trackingStatus") or "").lower()
    delivered_at: datetime | None = None
    last_event_text: str | None = None

    for ev in events:
        desc = (ev.get("trackingEventStatus") or ev.get("trackingEventDescription") or "").lower()
        if not desc:
            continue
        last_event_text = (
            ev.get("trackingEventStatus")
            or ev.get("trackingEventDescription")
            or last_event_text
        )
        if any(kw in desc for kw in _DELIVERED_KEYWORDS):
            dt = _parse_dt(ev.get("trackingEventDateTime") or ev.get("trackingEventDate"))
            if dt:
                delivered_at = dt

    if not delivered_at:
        dd = shipment.get("deliveryDetails")
        if isinstance(dd, dict):
            nd = dd.get("notificationDetails")
            if isinstance(nd, dict):
                dt = _parse_dt(nd.get("deliveredDateTime"))
                if dt:
                    delivered_at = dt

    if delivered_at:
        status = "delivered"
    elif "exception" in tracking_status or "problem" in tracking_status:
        status = "exception"
    elif tracking_status:
        status = "in_transit"
    else:
        status = "pending"

    if delivered_at and delivered_at.tzinfo is not None:
        delivered_at = delivered_at.astimezone(timezone.utc).replace(tzinfo=None)

    return {
        "consignment": consignment,
        "status": status,
        "delivered_at": delivered_at,
        "last_event": last_event_text or shipment.get("trackingStatus"),
        "raw": raw,
    }


dpd_client = DPDLocalClient()
