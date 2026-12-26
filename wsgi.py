"""WSGI entry point for Render/Gunicorn."""
import os
from pathlib import Path
from threading import Thread

from app import app, init_db, weather_collector, weather_service
from config import DATABASE_PATH
from services.history_backfill import run_backfill

# Ensure the SQLite parent directory exists on a fresh deployment.
Path(DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)
init_db()
Thread(target=run_backfill, args=(weather_service,), daemon=True).start()

# One Gunicorn worker is configured in render.yaml. The collector is best-effort;
# free hosting may sleep/restart, so it is not a durable scheduled job.
if os.environ.get("MAUSAMVANI_DISABLE_COLLECTOR", "").lower() not in {"1", "true", "yes"}:
    weather_collector.start()
