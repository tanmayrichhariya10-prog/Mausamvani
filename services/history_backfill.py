"""Fill each fixed city up to TARGET_READINGS with past hourly Open-Meteo values.

Runs at startup and does nothing for cities that already have enough readings.
"""
import logging
from datetime import datetime, timedelta

from database.db import get_connection
from services.multi_city_collector import SUPPORTED_CITIES
from services.weather_service import FORECAST_URL

TARGET_READINGS = 270
MINIMUM_READINGS = 250
TIMEZONE = "Asia/Kolkata"
UTC_OFFSET = timedelta(hours=5, minutes=30)
FIELDS = ("temperature_2m", "apparent_temperature", "relative_humidity_2m",
          "wind_speed_10m", "precipitation", "weather_code")


def _count(conn, city):
    return conn.execute(
        "SELECT COUNT(*) FROM weather_snapshots WHERE LOWER(TRIM(location_name)) = ?",
        (city["name"].casefold(),),
    ).fetchone()[0]


def backfill_history(weather_service):
    """Return the number of rows added."""
    with get_connection() as conn:
        short = [c for c in SUPPORTED_CITIES if _count(conn, c) < MINIMUM_READINGS]
    if not short:
        return 0
    data = weather_service._get(FORECAST_URL, {
        "latitude": ",".join(str(c["latitude"]) for c in short),
        "longitude": ",".join(str(c["longitude"]) for c in short),
        "hourly": ",".join(FIELDS),
        "past_hours": TARGET_READINGS + 48,
        "forecast_hours": 0,
        "timezone": TIMEZONE,
    })
    results = data if isinstance(data, list) else [data]
    rows = []
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for city, result in zip(short, results):
            hourly = result.get("hourly") or {}
            key = city["name"].casefold()
            needed = TARGET_READINGS - _count(conn, city)
            earliest = conn.execute(
                "SELECT MIN(observed_at) FROM weather_snapshots WHERE LOWER(TRIM(location_name)) = ?",
                (key,),
            ).fetchone()[0]
            # Newest first, and only older than what was collected live.
            for index in reversed(range(len(hourly.get("time") or []))):
                observed_at = hourly["time"][index]
                values = [hourly[field][index] for field in FIELDS]
                if needed <= 0:
                    break
                if (earliest and observed_at >= earliest) or values[0] is None:
                    continue
                claimed = conn.execute(
                    "INSERT OR IGNORE INTO weather_snapshot_keys (city_key, observed_at) VALUES (?, ?)",
                    (key, observed_at),
                )
                if claimed.rowcount:
                    rows.append((observed_at, city, values))
                    needed -= 1
        # Charts order rows by id: older readings need lower ids, across all cities.
        row_id = conn.execute("SELECT COALESCE(MIN(id), 1) FROM weather_snapshots").fetchone()[0]
        for observed_at, city, values in sorted(rows, key=lambda row: row[0], reverse=True):
            row_id -= 1
            saved_at = datetime.fromisoformat(observed_at) - UTC_OFFSET
            conn.execute(
                "INSERT INTO weather_snapshots (id, location_name, latitude, longitude, temperature, "
                "feels_like, humidity, wind_speed, precipitation, weather_code, observed_at, saved_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (row_id, city["name"], city["latitude"], city["longitude"], *values,
                 observed_at, saved_at.strftime("%Y-%m-%d %H:%M:%S")),
            )
    return len(rows)


def run_backfill(weather_service):
    try:
        logging.getLogger(__name__).warning("History backfill added %s rows", backfill_history(weather_service))
    except Exception:
        # Past data is optional; the site and live collector must keep working.
        logging.getLogger(__name__).exception("History backfill failed")
