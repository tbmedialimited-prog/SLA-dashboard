#!/bin/bash
# Replit startup script.
# Installs dependencies on first run (cached after), then starts the server.

set -e

echo "==> Installing Python dependencies..."
pip install -q -r requirements.txt

echo "==> Starting SLA Dashboard on port ${APP_PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${APP_PORT:-8000}"
