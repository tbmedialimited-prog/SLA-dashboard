# Warehouse SLA Console

Pulls orders from **Mintsoft**, looks up delivery timestamps via the **DPD Local** tracking API, and shows you a per-client SLA dashboard:

- **Warehouse SLA** — orders before 13:00 UK time must dispatch same working day
- **Delivery SLA** — DPD Local delivers within 1 working day of dispatch
- Median + P90 transit time, broken down per client

Single Python app. SQLite. One command to start.

---

## 1. Setup (one-time)

You need Python 3.11+ installed.

```bash
cd sla-dashboard
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Then open `.env` and fill in:

| Variable | Where to get it |
|---|---|
| `MINTSOFT_API_KEY` | Mintsoft account → Settings → API Keys |
| `DPD_USERNAME`, `DPD_PASSWORD` | Provided by DPD Local once you register at https://www.dpdlocal.co.uk/apps/api/ |
| `DPD_ACCOUNT_NUMBER` | Your DPD Local account number (numeric, e.g. `830567`) |

Leave everything else at defaults to start.

---

## 2. Run

```bash
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000.

The first time you load the dashboard:
1. Click **Sync now** — this backfills the last 90 days from Mintsoft, then looks up DPD tracking for any DPD orders.
2. Initial backfill of 90 days can take a few minutes depending on volume.
3. After that, the app auto-syncs every 15 minutes (configurable via `SYNC_INTERVAL_MINUTES`).

---

## 3. How it works

```
┌──────────────┐   GET orders          ┌──────────────┐
│   Mintsoft   │  ◄──────────────────  │              │
└──────────────┘                       │   FastAPI    │
                                       │   (this app) │
┌──────────────┐   GET tracking        │              │
│  DPD Local   │  ◄──────────────────  │   + SQLite   │
└──────────────┘                       └──────┬───────┘
                                              │
                                              ▼
                                       ┌──────────────┐
                                       │   Dashboard  │
                                       │   (browser)  │
                                       └──────────────┘
```

**Sync flow** (every 15 min by default):
1. Pull new/updated Mintsoft orders since last sync (with 2-day overlap to catch late dispatches).
2. For DPD orders that have been dispatched but not yet marked delivered, hit DPD Local's tracking API.
3. Compute & cache SLA flags.

**SLA computation** (`app/sla.py`):
- Warehouse SLA: order created on a working day before cutoff → must dispatch that working day. Otherwise → next working day.
- Delivery SLA: delivered within N working days of dispatch.
- All datetimes converted to Europe/London for business-day math.

---

## 4. Useful endpoints (for debugging or other tools)

```
GET  /api/summary?days=30                  → headline KPIs
GET  /api/by-client?days=30                → per-client breakdown
GET  /api/orders?days=30&status=breached   → order list
POST /api/sync/run                         → trigger full sync now
POST /api/sync/orders?full=true            → full 90-day backfill
POST /api/sync/tracking                    → just refresh DPD tracking
GET  /api/sync/status                      → last sync timestamps
```

OpenAPI docs at http://localhost:8000/docs.

---

## 5. Adding Royal Mail / other couriers later

The shape is already there:
1. Add a new client (e.g. `royalmail.py`) mirroring `dpd.py`'s interface — needs a `.track(consignment) -> {status, delivered_at, last_event}` method.
2. In `sync.refresh_dpd_tracking`, branch on courier name and call the right client.
3. The DB columns are courier-agnostic.

---

## 6. Deploying somewhere people can use it

For a small team, **Railway** or **Fly.io** are the easiest paths. Both deploy from a Git repo with HTTPS and a public URL in minutes.

Minimal Dockerfile (drop into project root):

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

Set the same env vars in the host's UI. Persist `sla.db` on a volume.

---

## 7. Things you may need to adjust

- **`Order/Search` endpoint name** — Mintsoft tenants occasionally use a different endpoint variant. If you get 404s on first sync, check Mintsoft's Swagger at https://api.mintsoft.co.uk/swagger/ui/index for your account's exact path and update `app/mintsoft.py`.
- **DPD field names** — DPD Local's JSON keys (`trackingEventStatus`, `deliveredDateTime`, etc.) are based on common Geopost responses. If your account's response shape differs slightly, set `DEBUG_API=true` in `.env`, run a sync, and the raw response will be logged so you can adjust `_normalize` in `app/dpd.py`.
- **Bank holidays** — currently only weekends are excluded from working-day math. Add a list in `app/sla.py` if you want to exclude UK bank holidays too.
