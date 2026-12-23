"""Backfill hourly Open-Meteo reanalysis for Mausamvani's fixed 10 cities.

Run from the inner Mausamvani folder:
    ..\\.venv\\Scripts\\python.exe backfill_historical_cities.py

The script backs up the SQLite database before writing, preserves existing rows,
marks inserted rows as historical_reanalysis, and skips existing city/timestamp pairs.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import DATABASE_PATH
from services.multi_city_collector import SUPPORTED_CITIES

API_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEZONE = "Asia/Kolkata"
HOURLY_FIELDS = "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,wind_speed_10m,weather_code"


def fetch_city(city: dict, start: str, end: str) -> dict:
    params = {
        "latitude": city["latitude"], "longitude": city["longitude"],
        "start_date": start, "end_date": end, "hourly": HOURLY_FIELDS,
        "timezone": TIMEZONE, "wind_speed_unit": "kmh", "precipitation_unit": "mm",
        "temperature_unit": "celsius", "models": "era5_land",
    }
    url = f"{API_URL}?{urlencode(params)}"
    request = Request(url, headers={"User-Agent": "Mausamvani/1.0 historical-backfill"})
    with urlopen(request, timeout=45) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("error"):
        raise RuntimeError(payload.get("reason", "Open-Meteo returned an error"))
    return payload


def main() -> int:
    db_path = Path(DATABASE_PATH).resolve()
    if not db_path.exists():
        print(f"Database not found: {db_path}")
        return 2

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(weather_snapshots)")}
        if "data_source" not in columns:
            conn.execute("ALTER TABLE weather_snapshots ADD COLUMN data_source TEXT NOT NULL DEFAULT 'live'")
            conn.commit()

        bounds = conn.execute(
            "SELECT MIN(date(observed_at)), MAX(date(observed_at)) FROM weather_snapshots WHERE LOWER(TRIM(location_name))='bhopal'"
        ).fetchone()
        if not bounds or not bounds[0] or not bounds[1]:
            print("No Bhopal observation date range found. Nothing was changed.")
            return 3

        start_date = date.fromisoformat(bounds[0])
        # ERA5-Land is normally delayed by about five days; leave the newest
        # period to the live collector rather than inventing unavailable values.
        safe_end = date.today() - timedelta(days=5)
        end_date = min(date.fromisoformat(bounds[1]), safe_end)
        if end_date < start_date:
            print(f"Historical archive is not yet available for {start_date} (five-day delay). No rows inserted.")
            return 0

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = db_path.with_name(f"{db_path.stem}_before_backfill_{stamp}{db_path.suffix}")
        conn.commit()
        shutil.copy2(db_path, backup)
        print(f"Database backup: {backup}")
        print(f"Bhopal reference range: {start_date} to {bounds[1]}")
        print(f"Historical reanalysis range: {start_date} to {end_date}")

        total_inserted = 0
        for city in SUPPORTED_CITIES:
            if city["name"] == "Bhopal":
                continue
            try:
                payload = fetch_city(city, start_date.isoformat(), end_date.isoformat())
                hourly = payload.get("hourly") or {}
                times = hourly.get("time") or []
                inserted = 0
                for index, observed_at in enumerate(times):
                    values = {
                        "temperature": (hourly.get("temperature_2m") or [None] * len(times))[index],
                        "humidity": (hourly.get("relative_humidity_2m") or [None] * len(times))[index],
                        "feels_like": (hourly.get("apparent_temperature") or [None] * len(times))[index],
                        "precipitation": (hourly.get("precipitation") or [None] * len(times))[index],
                        "wind_speed": (hourly.get("wind_speed_10m") or [None] * len(times))[index],
                        "weather_code": (hourly.get("weather_code") or [None] * len(times))[index],
                    }
                    exists = conn.execute(
                        "SELECT 1 FROM weather_snapshots WHERE LOWER(TRIM(location_name))=? AND observed_at=? LIMIT 1",
                        (city["name"].casefold(), observed_at),
                    ).fetchone()
                    if exists:
                        continue
                    # Claim the same canonical city/timestamp key used by the live
                    # collector. The registry insert and snapshot insert share the
                    # current city transaction, so a failed insert rolls both back.
                    claimed = conn.execute(
                        "INSERT OR IGNORE INTO weather_snapshot_keys (city_key, observed_at) VALUES (?, ?)",
                        (city["name"].strip().casefold(), observed_at),
                    )
                    if claimed.rowcount == 0:
                        continue
                    conn.execute("""INSERT INTO weather_snapshots
                        (location_name, latitude, longitude, temperature, feels_like, humidity,
                         wind_speed, precipitation, weather_code, observed_at, data_source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'historical_reanalysis')""",
                        (city["name"], city["latitude"], city["longitude"], values["temperature"],
                         values["feels_like"], values["humidity"], values["wind_speed"],
                         values["precipitation"], values["weather_code"], observed_at))
                    inserted += 1
                conn.commit()
                total_inserted += inserted
                print(f"{city['name']}: inserted {inserted} historical rows")
            except Exception as exc:
                conn.rollback()
                print(f"{city['name']}: FAILED - {exc}")
            time.sleep(0.25)

        print(f"\nBackfill finished. New historical rows inserted: {total_inserted}")
        print("Existing observations were preserved; duplicates were skipped.")
        print("Historical rows are labelled data_source='historical_reanalysis'.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
