"""FastAPI app entrypoint with background scheduler."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router as api_router
from .config import settings
from .database import init_db
from .dpd import dpd_client
from .mintsoft import mintsoft_client
from .sync import full_sync_cycle

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("app")

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        full_sync_cycle,
        "interval",
        minutes=settings.sync_interval_minutes,
        next_run_time=None,  # don't auto-run on startup; user kicks first sync via UI
        id="full_sync",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    log.info(
        "Scheduler started. Sync every %s min.",
        settings.sync_interval_minutes,
    )

    yield

    scheduler.shutdown(wait=False)
    await mintsoft_client.close()
    await dpd_client.close()


app = FastAPI(title="Warehouse SLA Dashboard", lifespan=lifespan)
app.include_router(api_router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}
