"""Mintsoft API client.

Auth: GET /api/Auth?APIKey=<key> -> { "Token": "..." }
Token is then sent as the Authorization header (raw, no "Bearer" prefix).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx

from .config import settings

log = logging.getLogger(__name__)


class MintsoftError(Exception):
    pass


class MintsoftClient:
    def __init__(self) -> None:
        self.base_url = settings.mintsoft_base_url.rstrip("/")
        self.api_key = settings.mintsoft_api_key
        self._token: str | None = None
        self._token_obtained_at: datetime | None = None
        self._token_ttl = timedelta(hours=1)
        self._lock = asyncio.Lock()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0))

    async def close(self) -> None:
        await self._client.aclose()

    async def _ensure_token(self, force: bool = False) -> str:
        async with self._lock:
            now = datetime.utcnow()
            if (
                not force
                and self._token
                and self._token_obtained_at
                and (now - self._token_obtained_at) < self._token_ttl
            ):
                return self._token

            if not self.api_key:
                raise MintsoftError("MINTSOFT_API_KEY is not set in .env")

            url = f"{self.base_url}/api/Auth"
            if settings.debug_api:
                log.info("Mintsoft auth: GET %s", url)
            r = await self._client.get(url, params={"APIKey": self.api_key})
            if r.status_code != 200:
                raise MintsoftError(f"Mintsoft auth failed: {r.status_code} {r.text[:200]}")
            data = r.json()
            token = data.get("Token") or data.get("token")
            if not token:
                raise MintsoftError(f"Mintsoft auth returned no token: {data}")
            self._token = token
            self._token_obtained_at = now
            return token

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        for attempt in (1, 2):
            token = await self._ensure_token(force=(attempt == 2))
            headers = kwargs.pop("headers", {}) if attempt == 1 else kwargs.get("headers", {})
            headers = {**headers, "Authorization": token, "Accept": "application/json"}
            url = f"{self.base_url}{path}"
            if settings.debug_api:
                log.info("Mintsoft %s %s params=%s", method, url, kwargs.get("params"))
            r = await self._client.request(method, url, headers=headers, **kwargs)
            if r.status_code == 401 and attempt == 1:
                continue
            if r.status_code >= 400:
                raise MintsoftError(f"Mintsoft {method} {path} -> {r.status_code}: {r.text[:300]}")
            if not r.content:
                return None
            try:
                return r.json()
            except Exception:
                return r.text
        raise MintsoftError("Unreachable")

    async def get_orders(
        self,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        page: int = 1,
        page_size: int = 200,
    ) -> list[dict]:
        params: dict[str, Any] = {"Page": page, "PageSize": page_size}
        if start:
            params["StartDate"] = start.strftime("%Y-%m-%dT%H:%M:%S")
        if end:
            params["EndDate"] = end.strftime("%Y-%m-%dT%H:%M:%S")
        data = await self._request("GET", "/api/Order/Search", params=params)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("Results") or data.get("Orders") or []
        return []

    async def iter_orders(self, *, start: datetime, end: datetime, page_size: int = 200):
        page = 1
        while True:
            batch = await self.get_orders(start=start, end=end, page=page, page_size=page_size)
            if not batch:
                return
            for o in batch:
                yield o
            if len(batch) < page_size:
                return
            page += 1

    async def get_order_detail(self, order_id: int) -> dict | None:
        try:
            return await self._request("GET", f"/api/Order/{order_id}")
        except MintsoftError as e:
            log.warning("Failed to fetch order %s: %s", order_id, e)
            return None


mintsoft_client = MintsoftClient()
