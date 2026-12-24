import sqlite3
from config import DATABASE_PATH


# Canonical names for known aliases. Other user-selected locations are preserved.
_CITY_ALIASES = {
    "bhopal": "Bhopal",
    "indore": "Indore",
    "jabalpur": "Jabalpur",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "mumbai": "Mumbai",
    "hyderabad": "Hyderabad",
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "pune": "Pune",
    "chennai": "Chennai",
    "kolkata": "Kolkata",
}


def _canonical_location_name(name):
    cleaned = " ".join(str(name or "").split())
    return _CITY_ALIASES.get(cleaned.casefold(), cleaned)


def _location_name_aliases(canonical_name):
    aliases = [alias for alias, canonical in _CITY_ALIASES.items()
               if canonical.casefold() == canonical_name.casefold()]
    aliases.append(canonical_name.casefold())
    return sorted(set(aliases))


def get_connection():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_name TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                searched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS weather_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_name TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                temperature REAL,
                feels_like REAL,
                humidity REAL,
                wind_speed REAL,
                precipitation REAL,
                weather_code INTEGER,
                observed_at TEXT,
                saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_weather_snapshots_location_saved
            ON weather_snapshots(location_name, saved_at)
        """)
        # A separate unique-key registry makes snapshot de-duplication atomic.
        # Historical databases may already contain duplicates; seeding with
        # INSERT OR IGNORE preserves every existing weather row without deleting data.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS weather_snapshot_keys (
                city_key TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                PRIMARY KEY (city_key, observed_at)
            )
        """)
        existing_snapshots = conn.execute(
            "SELECT DISTINCT location_name, observed_at FROM weather_snapshots "
            "WHERE observed_at IS NOT NULL"
        ).fetchall()
        conn.executemany(
            "INSERT OR IGNORE INTO weather_snapshot_keys (city_key, observed_at) VALUES (?, ?)",
            [(_canonical_location_name(row[0]).casefold(), row[1]) for row in existing_snapshots]
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alert_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_key TEXT NOT NULL UNIQUE,
                location_name TEXT NOT NULL,
                alert_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                title TEXT NOT NULL,
                detail TEXT,
                starts_at TEXT,
                source TEXT,
                detected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_alert_history_location_detected
            ON alert_history(location_name, detected_at DESC)
        """)


def save_search(name, latitude, longitude):
    init_db()
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO search_history (location_name, latitude, longitude) VALUES (?, ?, ?)",
            (name, latitude, longitude)
        )


def save_weather_snapshot(weather):
    location = weather.get("location") or {}
    current = weather.get("current") or {}
    if not location.get("name") or not current:
        return

    init_db()
    observed_at = current.get("time")
    location_name = _canonical_location_name(location.get("name", "Unknown"))
    with get_connection() as conn:
        # Claim the city/timestamp key inside the same SQLite transaction as
        # the snapshot insert. The PRIMARY KEY prevents duplicates even when
        # the dashboard and background collector save concurrently.
        if observed_at:
            claimed = conn.execute(
                "INSERT OR IGNORE INTO weather_snapshot_keys (city_key, observed_at) VALUES (?, ?)",
                (location_name.casefold(), observed_at)
            )
            if claimed.rowcount == 0:
                return False
        conn.execute(
            """
            INSERT INTO weather_snapshots (
                location_name, latitude, longitude, temperature, feels_like,
                humidity, wind_speed, precipitation, weather_code, observed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                location_name, location.get("latitude"), location.get("longitude"),
                current.get("temperature_2m"), current.get("apparent_temperature"),
                current.get("relative_humidity_2m"), current.get("wind_speed_10m"),
                current.get("precipitation"), current.get("weather_code"), observed_at
            )
        )
    return True


def get_recent_searches(limit=10):
    limit = max(1, min(int(limit), 50))
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, location_name, latitude, longitude, searched_at
            FROM search_history
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


def get_weather_analytics(city=None, limit=10000, scope="all"):
    """Return the newest saved observations, up to the supported full-history limit.

    Legacy aliases (for example New Delhi) are included in city-filtered results
    and normalized in the returned records without rewriting stored history.
    """
    limit = max(1, min(int(limit), 10000))
    with get_connection() as conn:
        if city:
            canonical_city = _canonical_location_name(city)
            aliases = _location_name_aliases(canonical_city)
            placeholders = ",".join("?" for _ in aliases)
            rows = conn.execute(
                f"""
                SELECT location_name, temperature, feels_like, humidity,
                       wind_speed, precipitation, weather_code, observed_at, saved_at
                FROM weather_snapshots
                WHERE LOWER(TRIM(location_name)) IN ({placeholders})
                ORDER BY id DESC
                LIMIT ?
                """,
                (*aliases, limit)
            ).fetchall()
        elif scope == "automatic":
            automatic_cities = (
                "Bhopal", "Indore", "Jabalpur", "Delhi", "Mumbai",
                "Hyderabad", "Bengaluru", "Pune", "Chennai", "Kolkata",
                "New Delhi"
            )
            placeholders = ",".join("?" for _ in automatic_cities)
            rows = conn.execute(
                f"""
                SELECT location_name, temperature, feels_like, humidity,
                       wind_speed, precipitation, weather_code, observed_at, saved_at
                FROM weather_snapshots
                WHERE LOWER(TRIM(location_name)) IN ({placeholders})
                ORDER BY id DESC
                LIMIT ?
                """,
                (*(name.casefold() for name in automatic_cities), limit)
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT location_name, temperature, feels_like, humidity,
                       wind_speed, precipitation, weather_code, observed_at, saved_at
                FROM weather_snapshots
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,)
            ).fetchall()

    records = [dict(row) for row in rows]
    # Merge legacy aliases in analytics output while leaving the database intact.
    for record in records:
        record["location_name"] = _canonical_location_name(record.get("location_name"))
    temps = [r["temperature"] for r in records if r["temperature"] is not None]
    humidities = [r["humidity"] for r in records if r["humidity"] is not None]
    winds = [r["wind_speed"] for r in records if r["wind_speed"] is not None]

    def average(values):
        return round(sum(values) / len(values), 1) if values else None

    return {
        "city": city,
        "sample_count": len(records),
        "temperature": {
            "min": min(temps) if temps else None,
            "max": max(temps) if temps else None,
            "average": average(temps)
        },
        "humidity_average": average(humidities),
        "wind_speed_average": average(winds),
        "records": records
    }



def get_weather_export_records(city=None, limit=5000):
    """Return saved weather snapshots for CSV export, oldest first."""
    limit = max(1, min(int(limit), 10000))
    with get_connection() as conn:
        if city:
            rows = conn.execute(
                """
                SELECT location_name, latitude, longitude, temperature, feels_like,
                       humidity, wind_speed, precipitation, weather_code, observed_at, saved_at
                FROM weather_snapshots
                WHERE LOWER(location_name) = LOWER(?)
                ORDER BY id ASC
                LIMIT ?
                """,
                (city, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT location_name, latitude, longitude, temperature, feels_like,
                       humidity, wind_speed, precipitation, weather_code, observed_at, saved_at
                FROM weather_snapshots
                ORDER BY id ASC
                LIMIT ?
                """,
                (limit,)
            ).fetchall()
    return [dict(row) for row in rows]

def save_alert_history(location, alerts):
    """Persist actual detected alerts; empty/no-alert checks are not stored."""
    name = (location or {}).get("name") or "Selected location"
    if not alerts:
        return 0
    init_db()
    inserted = 0
    with get_connection() as conn:
        for alert in alerts:
            alert_type = str(alert.get("type") or "weather")
            severity = str(alert.get("severity") or "info")
            title = str(alert.get("title") or "Weather alert")
            starts_at = str(alert.get("starts_at") or "")
            # Stable key prevents repeated refreshes from duplicating the same event.
            key_source = "|".join((name.casefold(), alert_type, severity, title, starts_at))
            import hashlib
            alert_key = hashlib.sha256(key_source.encode("utf-8")).hexdigest()
            cursor = conn.execute(
                """INSERT OR IGNORE INTO alert_history
                   (alert_key, location_name, alert_type, severity, title, detail, starts_at, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (alert_key, name, alert_type, severity, title,
                 str(alert.get("detail") or ""), starts_at, str(alert.get("source") or "Open-Meteo"))
            )
            inserted += cursor.rowcount
    return inserted


def get_alert_history(city=None, limit=50):
    limit = max(1, min(int(limit), 200))
    with get_connection() as conn:
        if city:
            rows = conn.execute(
                """SELECT id, location_name, alert_type, severity, title, detail,
                          starts_at, source, detected_at
                   FROM alert_history WHERE LOWER(location_name)=LOWER(?)
                   ORDER BY id DESC LIMIT ?""", (city, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id, location_name, alert_type, severity, title, detail,
                          starts_at, source, detected_at
                   FROM alert_history ORDER BY id DESC LIMIT ?""", (limit,)
            ).fetchall()
    return [dict(row) for row in rows]


def clear_alert_history(city=None):
    init_db()
    with get_connection() as conn:
        if city:
            cursor = conn.execute("DELETE FROM alert_history WHERE LOWER(location_name)=LOWER(?)", (city,))
        else:
            cursor = conn.execute("DELETE FROM alert_history")
        return cursor.rowcount
