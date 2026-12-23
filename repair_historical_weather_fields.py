"""Repair missing fields in Mausamvani historical-reanalysis observations.

Run from the inner Mausamvani folder with Flask stopped:
    ..\\.venv\\Scripts\\python.exe repair_historical_weather_fields.py

Only NULL fields in rows labelled historical_reanalysis are filled, using
Open-Meteo Archive API values matched by canonical city and exact observation
 timestamp. Existing live observations and non-NULL values are never changed.
A timestamped database backup is created before any update.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import DATABASE_PATH
from services.multi_city_collector import SUPPORTED_CITIES

API_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEZONE = "Asia/Kolkata"
FIELDS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,"
    "precipitation,wind_speed_10m,weather_code"
)
FIELD_MAP = {
    "temperature": "temperature_2m",
    "humidity": "relative_humidity_2m",
    "feels_like": "apparent_temperature",
    "precipitation": "precipitation",
    "wind_speed": "wind_speed_10m",
    "weather_code": "weather_code",
}


def fetch_archive(city: dict, start: str, end: str) -> dict:
    base = {
        "latitude": city["latitude"], "longitude": city["longitude"],
        "start_date": start, "end_date": end, "hourly": FIELDS,
        "timezone": TIMEZONE, "wind_speed_unit": "kmh",
        "precipitation_unit": "mm", "temperature_unit": "celsius",
    }
    # Prefer the same ERA5-Land source used by the original backfill. If that
    # response omits the wind variable, retry the archive's default best match.
    attempts = [("ERA5-Land", {**base, "models": "era5_land"}),
                ("Archive default", base)]
    last_error = None
    for label, params in attempts:
        url = f"{API_URL}?{urlencode(params)}"
        request = Request(url, headers={"User-Agent": "Mausamvani/1.0 historical-repair"})
        try:
            with urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("error"):
                raise RuntimeError(payload.get("reason", "Open-Meteo API error"))
            hourly = payload.get("hourly") or {}
            times = hourly.get("time") or []
            wind = hourly.get("wind_speed_10m") or []
            if times and len(wind) == len(times) and any(v is not None for v in wind):
                print(f"  Source: {label}; returned {len(times)} hourly timestamps")
                return payload
            last_error = RuntimeError(
                f"{label} response did not contain usable wind_speed_10m values"
            )
        except Exception as exc:
            last_error = exc
        time.sleep(1)
    raise RuntimeError(f"Could not retrieve complete archive fields: {last_error}")


def main() -> int:
    db_path = Path(DATABASE_PATH).resolve()
    if not db_path.is_file():
        print(f"Database not found: {db_path}")
        return 2

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(weather_snapshots)")}
        required = {"location_name", "observed_at", "data_source", *FIELD_MAP.keys()}
        missing = required - cols
        if missing:
            print("Database schema is missing required columns:", ", ".join(sorted(missing)))
            return 3

        city_jobs = []
        for city in SUPPORTED_CITIES:
            rows = conn.execute(
                """SELECT observed_at FROM weather_snapshots
                   WHERE LOWER(TRIM(location_name)) = LOWER(?)
                     AND data_source = 'historical_reanalysis'
                     AND (temperature IS NULL OR humidity IS NULL OR feels_like IS NULL
                          OR precipitation IS NULL OR wind_speed IS NULL OR weather_code IS NULL)
                   ORDER BY observed_at""", (city["name"],)
            ).fetchall()
            dates = [str(r["observed_at"])[:10] for r in rows if r["observed_at"]]
            if dates:
                city_jobs.append((city, min(dates), max(dates), len(rows)))

        if not city_jobs:
            print("No historical_reanalysis rows with missing weather fields were found.")
            return 0

        print("Historical rows requiring repair:")
        for city, start, end, count in city_jobs:
            print(f"  {city['name']}: {count} rows; {start} to {end}")

        # Fetch and validate all city payloads before making any database change.
        payloads = []
        for city, start, end, count in city_jobs:
            print(f"Fetching {city['name']}...")
            payload = fetch_archive(city, start, end)
            hourly = payload.get("hourly") or {}
            times = hourly.get("time") or []
            if not times:
                raise RuntimeError(f"{city['name']}: archive returned no timestamps")
            for api_key in FIELD_MAP.values():
                values = hourly.get(api_key)
                if values is not None and len(values) != len(times):
                    raise RuntimeError(f"{city['name']}: inconsistent length for {api_key}")
            payloads.append((city, hourly, times))
            time.sleep(0.25)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = db_path.with_name(f"{db_path.stem}_before_weather_repair_{stamp}{db_path.suffix}")
        conn.commit()
        shutil.copy2(db_path, backup)
        print(f"Database backup created: {backup}")

        total_updated = 0
        total_filled = {name: 0 for name in FIELD_MAP}
        conn.execute("BEGIN")
        try:
            for city, hourly, times in payloads:
                index_by_time = {timestamp: i for i, timestamp in enumerate(times)}
                rows = conn.execute(
                    """SELECT id, observed_at, temperature, humidity, feels_like,
                              precipitation, wind_speed, weather_code
                       FROM weather_snapshots
                       WHERE LOWER(TRIM(location_name)) = LOWER(?)
                         AND data_source = 'historical_reanalysis'
                         AND (temperature IS NULL OR humidity IS NULL OR feels_like IS NULL
                              OR precipitation IS NULL OR wind_speed IS NULL OR weather_code IS NULL)""",
                    (city["name"],)
                ).fetchall()
                city_updates = 0
                for row in rows:
                    idx = index_by_time.get(row["observed_at"])
                    if idx is None:
                        continue
                    updates = {}
                    for db_field, api_field in FIELD_MAP.items():
                        api_values = hourly.get(api_field) or []
                        value = api_values[idx] if idx < len(api_values) else None
                        if row[db_field] is None and value is not None:
                            updates[db_field] = value
                    if not updates:
                        continue
                    assignments = ", ".join(f"{field} = ?" for field in updates)
                    conn.execute(
                        f"UPDATE weather_snapshots SET {assignments} WHERE id = ? AND data_source = 'historical_reanalysis'",
                        (*updates.values(), row["id"]),
                    )
                    city_updates += 1
                    for field in updates:
                        total_filled[field] += 1
                total_updated += city_updates
                print(f"  {city['name']}: repaired {city_updates} rows")
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        print(f"\nRepair complete. Rows updated: {total_updated}")
        print("Missing fields filled:")
        for field, count in total_filled.items():
            print(f"  {field}: {count}")
        print("Only NULL fields in historical_reanalysis rows were changed.")
        print("Live observations and existing non-NULL values were preserved.")
        print("Run the ML endpoint again for each city to verify usable observation counts.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Repair stopped safely: {exc}")
        raise SystemExit(1)
