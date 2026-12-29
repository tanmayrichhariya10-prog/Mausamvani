from flask import Flask, render_template, request, jsonify, send_file, Response
from copy import deepcopy
from threading import Lock
import csv
import hmac
import io
import re
import time
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from urllib.parse import unquote
from services.weather_service import WeatherService, WeatherServiceError
from services.multi_city_collector import MultiCityWeatherCollector
from services.chat_service import answer_weather_question
from services.report_service import build_weather_report
from services.weather_alert_service import generate_weather_alerts
from services.data_analysis_service import enrich_analytics_with_pandas, build_eda_summary, build_statistical_analysis
from services.ml_prediction_service import build_temperature_prediction
from services.time_series_service import build_time_series_forecast, build_forecast_model_comparison
from services.powerbi_data_service import prepare_powerbi_weather_data, build_city_weather_comparison
from config import DATABASE_PATH
from database.db import (
    init_db,
    save_search,
    save_weather_snapshot,
    get_recent_searches,
    get_weather_analytics,
    get_weather_export_records,
    save_alert_history,
    get_alert_history,
    clear_alert_history,
)

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False
weather_service = WeatherService()
weather_collector = MultiCityWeatherCollector(weather_service, save_weather_snapshot)

# Short-lived server-side cache for read-heavy dashboard endpoints.
# Entries are invalidated whenever a new weather lookup writes history/snapshots.
_dashboard_cache = {}
_dashboard_cache_lock = Lock()
_DASHBOARD_CACHE_TTL = 10
_DASHBOARD_CACHE_MAX_ENTRIES = 128

def _invalidate_dashboard_cache():
    with _dashboard_cache_lock:
        _dashboard_cache.clear()

def _cached_dashboard_json(cache_key, loader):
    now = time.monotonic()
    with _dashboard_cache_lock:
        cached = _dashboard_cache.get(cache_key)
        if cached and now - cached[0] < _DASHBOARD_CACHE_TTL:
            response = jsonify(deepcopy(cached[1]))
            response.headers["X-Mausamvani-Cache"] = "HIT"
            return response
        if cached:
            _dashboard_cache.pop(cache_key, None)

    payload = loader()
    with _dashboard_cache_lock:
        # Remove expired entries and cap memory use for long-running sessions.
        expired = [key for key, (created, _) in _dashboard_cache.items()
                   if now - created >= _DASHBOARD_CACHE_TTL]
        for key in expired:
            _dashboard_cache.pop(key, None)
        if len(_dashboard_cache) >= _DASHBOARD_CACHE_MAX_ENTRIES:
            oldest = min(_dashboard_cache, key=lambda key: _dashboard_cache[key][0])
            _dashboard_cache.pop(oldest, None)
        _dashboard_cache[cache_key] = (time.monotonic(), deepcopy(payload))
    response = jsonify(payload)
    response.headers["X-Mausamvani-Cache"] = "MISS"
    return response


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "app": "Mausamvani"})


@app.get("/api/collector/status")
def collector_status():
    """Expose the background multi-city collection schedule and last run."""
    return jsonify(weather_collector.status())


@app.get("/api/weather")
def weather():
    city = (request.args.get("city") or "").strip()
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    try:
        if lat is not None and lon is not None:
            result = weather_service.by_coordinates(float(lat), float(lon))
        elif city:
            result = weather_service.by_city(city)
        else:
            return jsonify({"error": "Enter a city or select a point on the map."}), 400

        location = result["location"]
        save_search(location["name"], location["latitude"], location["longitude"])
        save_weather_snapshot(result)
        _invalidate_dashboard_cache()

        # The dashboard already requested this forecast. Build its selected-
        # location alert summary from the same response instead of making the
        # browser call /api/alerts immediately afterwards.
        alert_summary = generate_weather_alerts(result)
        save_alert_history(
            alert_summary.get("location") or {},
            alert_summary.get("alerts") or []
        )
        result["alert_summary"] = alert_summary
        return jsonify(result)
    except ValueError:
        return jsonify({"error": "Coordinates must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/weather-report")
def weather_report():
    """Generate a downloadable PDF report for a city or selected map coordinates."""
    city = (request.args.get("city") or "").strip()
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    try:
        if lat is not None and lon is not None:
            weather_data = weather_service.by_coordinates(float(lat), float(lon))
        elif city:
            weather_data = weather_service.by_city(city)
        else:
            return jsonify({"error": "Select a location or enter a city before generating the report."}), 400
        pdf = build_weather_report(weather_data)
        safe_city = "".join(ch for ch in (weather_data.get("location", {}).get("name") or "weather") if ch.isalnum() or ch in "-_ ").strip().replace(" ", "_") or "weather"
        return send_file(pdf, mimetype="application/pdf", as_attachment=True, download_name=f"Mausamvani_{safe_city}_Weather_Report.pdf")
    except ValueError:
        return jsonify({"error": "Coordinates must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/alerts")
def weather_alerts():
    """Generate informational weather alerts for a city or map coordinates."""
    city = (request.args.get("city") or "").strip()
    lat = request.args.get("lat")
    lon = request.args.get("lon")

    try:
        if lat is not None and lon is not None:
            weather_data = weather_service.by_coordinates(float(lat), float(lon))
        elif city:
            weather_data = weather_service.by_city(city)
        else:
            return jsonify({"error": "Provide a city or both latitude and longitude."}), 400

        payload = generate_weather_alerts(weather_data)
        save_alert_history(payload.get("location") or {}, payload.get("alerts") or [])
        return jsonify(payload)
    except ValueError:
        return jsonify({"error": "Coordinates must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/alert-history")
def alert_history():
    city = (request.args.get("city") or "").strip() or None
    try:
        limit = request.args.get("limit", default=50, type=int)
        items = get_alert_history(city=city, limit=limit)
        return jsonify({"items": items, "count": len(items), "city": city})
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a number."}), 400


# Wrong admin passwords per visitor: {ip: (count, time of latest)}. Held in memory,
# which is enough for the single Gunicorn worker; a restart clears it.
_MAX_PASSWORD_FAILURES = 5
_PASSWORD_BLOCK_SECONDS = 15 * 60
_password_failures = {}
_password_failures_lock = Lock()


@app.delete("/api/alert-history")
def delete_alert_history():
    # The site is public, so clearing needs a password. Unset means nobody can clear.
    expected = os.environ.get("ADMIN_PASSWORD", "")
    supplied = unquote(request.headers.get("X-Admin-Password", ""))
    # Railway's proxy puts the visitor's address in X-Real-IP.
    visitor = request.headers.get("X-Real-IP") or request.remote_addr
    with _password_failures_lock:
        now = time.monotonic()
        for ip, (_, latest) in list(_password_failures.items()):
            if now - latest >= _PASSWORD_BLOCK_SECONDS:
                del _password_failures[ip]
        failures = _password_failures.get(visitor, (0, now))[0]
        if failures >= _MAX_PASSWORD_FAILURES:
            return jsonify({"error": "Too many wrong passwords. Try again in 15 minutes."}), 429
        if not expected or not hmac.compare_digest(supplied.encode(), expected.encode()):
            if supplied:
                _password_failures[visitor] = (failures + 1, now)
            return jsonify({"error": "Wrong or missing admin password."}), 403
        _password_failures.pop(visitor, None)
    city = (request.args.get("city") or "").strip() or None
    deleted = clear_alert_history(city=city)
    return jsonify({"deleted": deleted, "city": city})


@app.post("/api/admin/database-backup")
def download_database_backup():
    """Create a consistent SQLite snapshot and return it to an authenticated admin."""
    expected = os.environ.get("ADMIN_PASSWORD", "")
    supplied = request.headers.get("X-Admin-Password", "")
    visitor = request.headers.get("X-Real-IP") or request.remote_addr or "unknown"

    if not expected:
        return jsonify({"error": "Database backup is unavailable because ADMIN_PASSWORD is not configured."}), 503

    with _password_failures_lock:
        now = time.monotonic()
        for ip, (_, latest) in list(_password_failures.items()):
            if now - latest >= _PASSWORD_BLOCK_SECONDS:
                del _password_failures[ip]
        failures = _password_failures.get(visitor, (0, now))[0]
        if failures >= _MAX_PASSWORD_FAILURES:
            return jsonify({"error": "Too many wrong passwords. Try again in 15 minutes."}), 429
        if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
            if supplied:
                _password_failures[visitor] = (failures + 1, now)
            return jsonify({"error": "Wrong or missing admin password."}), 403
        _password_failures.pop(visitor, None)

    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix="mausamvani-backup-", suffix=".db")
        os.close(fd)

        # SQLite's backup API produces a transactionally consistent copy even
        # while the collector is writing to the live database.
        with sqlite3.connect(str(DATABASE_PATH), timeout=30) as source:
            with sqlite3.connect(temp_path, timeout=30) as destination:
                source.backup(destination)
                check = destination.execute("PRAGMA integrity_check").fetchone()
                if not check or check[0] != "ok":
                    raise sqlite3.DatabaseError("The generated database backup failed its integrity check.")

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_UTC")
        response = send_file(
            temp_path,
            mimetype="application/vnd.sqlite3",
            as_attachment=True,
            download_name=f"mausamvani_backup_{stamp}.db",
            conditional=False,
        )
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.call_on_close(lambda: os.path.exists(temp_path) and os.remove(temp_path))
        return response
    except (OSError, sqlite3.Error) as exc:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                app.logger.exception("Could not remove temporary database backup")
        app.logger.exception("Database backup failed")
        return jsonify({"error": "Database backup could not be created. Check the server logs."}), 500


@app.get("/api/temperature-grid")
def temperature_grid():
    """Return current Open-Meteo temperatures sampled across the visible map."""
    try:
        north = float(request.args.get("north", ""))
        south = float(request.args.get("south", ""))
        east = float(request.args.get("east", ""))
        west = float(request.args.get("west", ""))
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            return jsonify({"error": "Map bounds are invalid."}), 400

        # A modest 5x5 grid limits provider requests while giving the overlay useful coverage.
        steps = 5
        latitudes = [south + (north - south) * i / (steps - 1) for i in range(steps)]
        longitudes = [west + (east - west) * i / (steps - 1) for i in range(steps)]
        coordinates = [(lat, lon) for lat in latitudes for lon in longitudes]
        return jsonify({"points": weather_service.temperature_grid(coordinates), "source": "Open-Meteo"})
    except ValueError:
        return jsonify({"error": "Map bounds must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/rainfall-grid")
def rainfall_grid():
    """Return current Open-Meteo precipitation samples across the visible map."""
    try:
        north = float(request.args.get("north", ""))
        south = float(request.args.get("south", ""))
        east = float(request.args.get("east", ""))
        west = float(request.args.get("west", ""))
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            return jsonify({"error": "Map bounds are invalid."}), 400
        steps = 5
        latitudes = [south + (north - south) * i / (steps - 1) for i in range(steps)]
        longitudes = [west + (east - west) * i / (steps - 1) for i in range(steps)]
        coordinates = [(lat, lon) for lat in latitudes for lon in longitudes]
        return jsonify({"points": weather_service.rainfall_grid(coordinates), "source": "Open-Meteo"})
    except ValueError:
        return jsonify({"error": "Map bounds must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/wind-grid")
def wind_grid():
    """Return current 10 m wind-speed samples across the visible map."""
    try:
        north = float(request.args.get("north", ""))
        south = float(request.args.get("south", ""))
        east = float(request.args.get("east", ""))
        west = float(request.args.get("west", ""))
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            return jsonify({"error": "Map bounds are invalid."}), 400
        steps = 5
        latitudes = [south + (north - south) * i / (steps - 1) for i in range(steps)]
        longitudes = [west + (east - west) * i / (steps - 1) for i in range(steps)]
        coordinates = [(lat, lon) for lat in latitudes for lon in longitudes]
        return jsonify({"points": weather_service.wind_grid(coordinates), "source": "Open-Meteo"})
    except ValueError:
        return jsonify({"error": "Map bounds must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/cloud-grid")
def cloud_grid():
    """Return current cloud-cover samples across the visible map."""
    try:
        north = float(request.args.get("north", ""))
        south = float(request.args.get("south", ""))
        east = float(request.args.get("east", ""))
        west = float(request.args.get("west", ""))
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            return jsonify({"error": "Map bounds are invalid."}), 400
        steps = 5
        latitudes = [south + (north - south) * i / (steps - 1) for i in range(steps)]
        longitudes = [west + (east - west) * i / (steps - 1) for i in range(steps)]
        coordinates = [(lat, lon) for lat in latitudes for lon in longitudes]
        return jsonify({"points": weather_service.cloud_grid(coordinates), "source": "Open-Meteo"})
    except ValueError:
        return jsonify({"error": "Map bounds must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/alerts-grid")
def alerts_grid():
    """Screen visible map samples for app-level weather alerts (not official warnings)."""
    try:
        north = float(request.args.get("north", ""))
        south = float(request.args.get("south", ""))
        east = float(request.args.get("east", ""))
        west = float(request.args.get("west", ""))
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            return jsonify({"error": "Map bounds are invalid."}), 400
        steps = 5
        latitudes = [south + (north - south) * i / (steps - 1) for i in range(steps)]
        longitudes = [west + (east - west) * i / (steps - 1) for i in range(steps)]
        coordinates = [(lat, lon) for lat in latitudes for lon in longitudes]
        readings = weather_service.alert_grid(coordinates)
        alerts = []
        for point in readings:
            temp = point.get("temperature")
            rain = point.get("precipitation")
            wind = point.get("wind_speed")
            common = {"latitude": point["latitude"], "longitude": point["longitude"], "observed_at": point.get("time")}
            if temp is not None and temp >= 40:
                alerts.append({**common, "type": "heat", "severity": "high", "title": "Very high temperature", "detail": f"Temperature is {temp:.1f} °C (app threshold: 40 °C).", "value": temp, "unit": "°C"})
            elif temp is not None and temp >= 35:
                alerts.append({**common, "type": "heat", "severity": "moderate", "title": "High temperature", "detail": f"Temperature is {temp:.1f} °C (app threshold: 35 °C).", "value": temp, "unit": "°C"})
            if rain is not None and rain >= 7.5:
                alerts.append({**common, "type": "rain", "severity": "high", "title": "Heavy rainfall", "detail": f"Current precipitation is {rain:.1f} mm/h (app threshold: 7.5 mm/h).", "value": rain, "unit": "mm/h"})
            elif rain is not None and rain >= 2.5:
                alerts.append({**common, "type": "rain", "severity": "moderate", "title": "Elevated rainfall", "detail": f"Current precipitation is {rain:.1f} mm/h (app threshold: 2.5 mm/h).", "value": rain, "unit": "mm/h"})
            if wind is not None and wind >= 60:
                alerts.append({**common, "type": "wind", "severity": "high", "title": "Very strong wind", "detail": f"Wind speed is {wind:.0f} km/h (app threshold: 60 km/h).", "value": wind, "unit": "km/h"})
            elif wind is not None and wind >= 40:
                alerts.append({**common, "type": "wind", "severity": "moderate", "title": "Strong wind", "detail": f"Wind speed is {wind:.0f} km/h (app threshold: 40 km/h).", "value": wind, "unit": "km/h"})
        return jsonify({"alerts": alerts, "sample_count": len(readings), "source": "Open-Meteo", "notice": "App-generated screening thresholds; not official weather warnings."})
    except ValueError:
        return jsonify({"error": "Map bounds must be valid numbers."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code



@app.get("/api/air-quality")
def air_quality():
    """Return current air-quality indicators for a selected coordinate."""
    try:
        latitude = float(request.args.get("lat", ""))
        longitude = float(request.args.get("lon", ""))
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return jsonify({"error": "Coordinates are outside the valid range."}), 400
        return jsonify(weather_service.air_quality(latitude, longitude))
    except ValueError:
        return jsonify({"error": "Valid latitude and longitude are required."}), 400
    except WeatherServiceError as exc:
        app.logger.warning("Weather provider request failed (status %s)", exc.status_code)
        return jsonify({"error": "Weather data is temporarily unavailable. Please try again shortly."}), exc.status_code


@app.get("/api/history")
def history():
    try:
        limit = request.args.get("limit", default=10, type=int)
        safe_limit = max(1, min(int(limit), 50))
        return _cached_dashboard_json(
            ("history", safe_limit),
            lambda: {"items": get_recent_searches(safe_limit)}
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a number."}), 400


@app.get("/api/analytics")
def analytics():
    city = (request.args.get("city") or "").strip() or None
    scope = request.args.get("scope", "all").strip().lower()
    if scope not in {"all", "automatic"}: scope = "all"
    try:
        limit = request.args.get("limit", default=10000, type=int)
        safe_limit = max(1, min(int(limit), 10000))
        normalized_city = city.casefold() if city else None
        def build_analytics_payload():
            payload = get_weather_analytics(city=city, limit=safe_limit, scope=scope)
            return enrich_analytics_with_pandas(payload)

        return _cached_dashboard_json(
            ("analytics", normalized_city, scope, safe_limit),
            build_analytics_payload
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a number."}), 400



@app.get("/api/analytics/export.csv")
def export_weather_analytics_csv():
    """Download saved weather snapshots as a Power BI-friendly CSV."""
    city = (request.args.get("city") or "").strip() or None
    try:
        limit = request.args.get("limit", default=5000, type=int)
        if limit < 1 or limit > 10000:
            return jsonify({"error": "Limit must be between 1 and 10000."}), 400

        records = get_weather_export_records(city=city, limit=limit)
        columns = [
            "location_name", "latitude", "longitude", "temperature", "feels_like",
            "humidity", "wind_speed", "precipitation", "weather_code",
            "observed_at", "saved_at"
        ]
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)

        filename_city = re.sub(r"[^A-Za-z0-9_-]+", "_", city).strip("_") if city else "all_cities"
        response = Response(
            "\ufeff" + output.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="mausamvani_weather_{filename_city}.csv"'}
        )
        response.headers["X-Export-Record-Count"] = str(len(records))
        response.headers["X-Export-Scope"] = city or "all_cities"
        return response
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a valid number."}), 400


@app.get("/api/analytics/powerbi/cleaned.csv")
def export_powerbi_cleaned_csv():
    """Download validated and Power BI-ready weather snapshot data."""
    city = (request.args.get("city") or "").strip() or None
    try:
        limit = request.args.get("limit", default=10000, type=int)
        if limit < 1 or limit > 10000:
            return jsonify({"error": "Limit must be between 1 and 10000."}), 400
        records = get_weather_export_records(city=city, limit=limit)
        cleaned, _ = prepare_powerbi_weather_data(records)
        output = io.StringIO(newline="")
        cleaned.to_csv(output, index=False)
        filename_city = re.sub(r"[^A-Za-z0-9_-]+", "_", city).strip("_") if city else "all_cities"
        response = Response(
            "\ufeff" + output.getvalue(), mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="mausamvani_powerbi_cleaned_{filename_city}.csv"'}
        )
        response.headers["X-Export-Record-Count"] = str(len(cleaned))
        return response
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a valid number."}), 400


@app.get("/api/analytics/powerbi/city-comparison")
def powerbi_city_comparison():
    """Return city-wise weather aggregates for Power BI comparison visuals."""
    try:
        limit = request.args.get("limit", default=10000, type=int)
        if limit < 1 or limit > 10000:
            return jsonify({"error": "Limit must be between 1 and 10000."}), 400
        records = get_weather_export_records(city=None, limit=limit)
        rows, summary = build_city_weather_comparison(records)
        return jsonify({"summary": summary, "cities": rows})
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a valid number."}), 400


@app.get("/api/analytics/powerbi/city-comparison.csv")
def export_powerbi_city_comparison_csv():
    """Download city-wise weather aggregates as a Power BI CSV."""
    try:
        limit = request.args.get("limit", default=10000, type=int)
        if limit < 1 or limit > 10000:
            return jsonify({"error": "Limit must be between 1 and 10000."}), 400
        records = get_weather_export_records(city=None, limit=limit)
        rows, _ = build_city_weather_comparison(records)
        columns = ["city", "observation_count"] + [f"{metric}_{stat}" for metric in ("temperature", "feels_like", "humidity", "wind_speed", "precipitation") for stat in ("avg", "min", "max")] + ["latest_observed_at"]
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        response = Response("\ufeff" + output.getvalue(), mimetype="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="mausamvani_city_weather_comparison.csv"'})
        response.headers["X-Export-City-Count"] = str(len(rows))
        return response
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a valid number."}), 400


@app.get("/api/analytics/powerbi/quality")
def powerbi_data_quality_report():
    """Return a JSON summary of the Power BI data-cleaning operations."""
    city = (request.args.get("city") or "").strip() or None
    try:
        limit = request.args.get("limit", default=10000, type=int)
        if limit < 1 or limit > 10000:
            return jsonify({"error": "Limit must be between 1 and 10000."}), 400
        records = get_weather_export_records(city=city, limit=limit)
        _, report = prepare_powerbi_weather_data(records)
        report["city_filter"] = city or "all_cities"
        return jsonify(report)
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a valid number."}), 400


@app.get("/api/eda")
def exploratory_data_analysis():
    city = (request.args.get("city") or "").strip() or None
    scope = request.args.get("scope", "all").strip().lower()
    if scope not in {"all", "automatic"}: scope = "all"
    try:
        limit = request.args.get("limit", default=10000, type=int)
        safe_limit = max(1, min(int(limit), 10000))
        normalized_city = city.casefold() if city else None
        def build_eda_payload():
            payload = get_weather_analytics(city=city, limit=safe_limit, scope=scope)
            return build_eda_summary(payload)
        return _cached_dashboard_json(("eda", normalized_city, scope, safe_limit), build_eda_payload)
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a number."}), 400


@app.get("/api/statistics")
def statistical_analysis():
    city = (request.args.get("city") or "").strip() or None
    scope = request.args.get("scope", "all").strip().lower()
    if scope not in {"all", "automatic"}: scope = "all"
    try:
        limit = request.args.get("limit", default=10000, type=int)
        safe_limit = max(1, min(int(limit), 10000))
        normalized_city = city.casefold() if city else None

        def build_statistics_payload():
            payload = get_weather_analytics(city=city, limit=safe_limit, scope=scope)
            return build_statistical_analysis(payload)

        return _cached_dashboard_json(
            ("statistics", normalized_city, scope, safe_limit),
            build_statistics_payload,
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a number."}), 400


@app.get("/api/ml-predictions")
def ml_temperature_prediction():
    city = (request.args.get("city") or "").strip()
    if not city:
        return jsonify({"error": "Please provide a city, for example ?city=Bhopal."}), 400
    try:
        limit = request.args.get("limit", default=500, type=int)
        safe_limit = max(1, min(int(limit), 500))
        normalized_city = city.casefold()
        def build_prediction_payload():
            payload = get_weather_analytics(city=city, limit=safe_limit)
            return build_temperature_prediction(payload)
        return _cached_dashboard_json(
            ("ml_prediction", normalized_city, safe_limit), build_prediction_payload
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a number."}), 400


@app.get("/api/time-series-forecast")
def time_series_forecast():
    city = (request.args.get("city") or "").strip()
    if not city:
        return jsonify({"error": "Please provide a city, for example ?city=Bhopal."}), 400
    try:
        limit = request.args.get("limit", default=500, type=int)
        steps = request.args.get("steps", default=6, type=int)
        safe_limit = max(1, min(int(limit), 500))
        safe_steps = max(1, min(int(steps), 12))
        normalized_city = city.casefold()
        def build_forecast_payload():
            payload = get_weather_analytics(city=city, limit=safe_limit)
            return build_time_series_forecast(payload, steps=safe_steps)
        return _cached_dashboard_json(
            ("time_series_forecast", normalized_city, safe_limit, safe_steps),
            build_forecast_payload,
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Limit and steps must be valid numbers."}), 400


@app.get("/api/time-series-model-comparison")
def time_series_model_comparison():
    city = (request.args.get("city") or "").strip()
    if not city:
        return jsonify({"error": "Please provide a city, for example ?city=Bhopal."}), 400
    try:
        limit = request.args.get("limit", default=500, type=int)
        safe_limit = max(1, min(int(limit), 500))
        normalized_city = city.casefold()
        def build_comparison_payload():
            payload = get_weather_analytics(city=city, limit=safe_limit)
            return build_forecast_model_comparison(payload)
        return _cached_dashboard_json(
            ("time_series_model_comparison", normalized_city, safe_limit),
            build_comparison_payload,
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Limit must be a valid number."}), 400


@app.post("/api/chat")
def chat():
    payload = request.get_json(silent=True) or {}
    message = str(payload.get("message", "")).strip()
    weather_data = payload.get("weather")
    language = payload.get("language", "en")
    if not message:
        return jsonify({"error": "Please enter a question."}), 400
    return jsonify({"reply": answer_weather_question(message, weather_data, language)})


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return jsonify({"error": "API route not found."}), 404
    return "Page not found", 404


if __name__ == "__main__":
    init_db()
    # Flask's debug reloader starts the application twice. Start the collector
    # only in the serving child process to avoid duplicate API calls.
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        weather_collector.start()
    app.run(host="127.0.0.1", port=5000, debug=False)
