"""Rule-based weather alert screening for Mausamvani.

These are app-generated informational alerts based on Open-Meteo forecast data,
not official meteorological warnings.
"""
from datetime import datetime

THUNDERSTORM_CODES = {95, 96, 99}


def _number(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _time_label(value):
    return str(value).replace("T", " ") if value else "Forecast period"


def generate_weather_alerts(weather, *, forecast_hours=24):
    """Create deduplicated alerts from current and hourly weather data.

    Expected input is the dictionary returned by WeatherService.by_city or
    WeatherService.by_coordinates.
    """
    location = weather.get("location") or {}
    current = weather.get("current") or {}
    hourly = weather.get("hourly") or {}
    alerts = []
    name = location.get("name") or "Selected location"

    def add(alert_type, severity, title, detail, starts_at=None, value=None, unit=None):
        alerts.append({
            "id": f"{alert_type}-{severity}",
            "type": alert_type,
            "severity": severity,
            "title": title,
            "detail": detail,
            "location": name,
            "starts_at": _time_label(starts_at),
            "value": value,
            "unit": unit,
            "source": "Open-Meteo",
            "official_warning": False,
        })

    # Current heat screening.
    current_temp = _number(current.get("temperature_2m"))
    if current_temp is not None:
        if current_temp >= 40:
            add("heat", "high", "Very high temperature",
                f"Current temperature is {current_temp:.1f} °C (app screening threshold: 40 °C).",
                current.get("time"), round(current_temp, 1), "°C")
        elif current_temp >= 35:
            add("heat", "moderate", "High temperature",
                f"Current temperature is {current_temp:.1f} °C (app screening threshold: 35 °C).",
                current.get("time"), round(current_temp, 1), "°C")

    # Current wind screening. The current endpoint supplies wind speed; no
    # hourly wind series is requested by this project's current weather service.
    wind = _number(current.get("wind_speed_10m"))
    if wind is not None:
        if wind >= 60:
            add("wind", "high", "Very strong wind",
                f"Current wind speed is {wind:.1f} km/h (app screening threshold: 60 km/h).",
                current.get("time"), round(wind, 1), "km/h")
        elif wind >= 40:
            add("wind", "moderate", "Strong wind",
                f"Current wind speed is {wind:.1f} km/h (app screening threshold: 40 km/h).",
                current.get("time"), round(wind, 1), "km/h")

    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    rain_probs = hourly.get("precipitation_probability") or []
    rain_amounts = hourly.get("precipitation") or []
    codes = hourly.get("weather_code") or []
    current_time = str(current.get("time") or "")

    # Start at the current forecast hour when possible, then inspect the next
    # forecast_hours entries. Open-Meteo hourly precipitation is in mm per hour.
    start = 0
    if current_time and current_time in times:
        start = times.index(current_time)
    end = min(max(len(times), len(temps), len(rain_probs), len(rain_amounts), len(codes)), start + forecast_hours)

    heat_peak = None
    heat_time = None
    rain_peak = None
    rain_time = None
    storm_time = None
    storm_code = None

    for i in range(start, end):
        temp = _number(temps[i]) if i < len(temps) else None
        probability = _number(rain_probs[i]) if i < len(rain_probs) else None
        amount = _number(rain_amounts[i]) if i < len(rain_amounts) else None
        code = _number(codes[i]) if i < len(codes) else None
        stamp = times[i] if i < len(times) else None

        if temp is not None and temp >= 35 and (heat_peak is None or temp > heat_peak):
            heat_peak, heat_time = temp, stamp
        if amount is not None and probability is not None and probability >= 60 and amount >= 2.5:
            if rain_peak is None or amount > rain_peak:
                rain_peak, rain_time = amount, stamp
        if code is not None and int(code) in THUNDERSTORM_CODES and storm_time is None:
            storm_time, storm_code = stamp, int(code)

    # Avoid duplicate heat alert if the current reading already generated one.
    if heat_peak is not None and not any(a["type"] == "heat" for a in alerts):
        severity = "high" if heat_peak >= 40 else "moderate"
        threshold = 40 if severity == "high" else 35
        title = "Very high temperature forecast" if severity == "high" else "High temperature forecast"
        add("heat", severity, title,
            f"Forecast temperature reaches {heat_peak:.1f} °C within the next {forecast_hours} hours (app screening threshold: {threshold} °C).",
            heat_time, round(heat_peak, 1), "°C")

    if rain_peak is not None:
        severity = "high" if rain_peak >= 7.5 else "moderate"
        title = "Heavy rainfall forecast" if severity == "high" else "Elevated rainfall forecast"
        add("rain", severity, title,
            f"Forecast precipitation reaches {rain_peak:.1f} mm/h with at least 60% rain probability (app screening threshold: 2.5 mm/h).",
            rain_time, round(rain_peak, 1), "mm/h")

    if storm_time is not None:
        add("thunderstorm", "high", "Thunderstorm indicated in forecast",
            f"The weather provider reports thunderstorm code {storm_code} for this forecast hour. Check official local advisories.",
            storm_time, storm_code, "weather code")

    severity_rank = {"high": 0, "moderate": 1, "low": 2}
    alerts.sort(key=lambda item: (severity_rank.get(item["severity"], 3), item["type"]))
    return {
        "location": location,
        "alerts": alerts,
        "alert_count": len(alerts),
        "checked_at": current.get("time") or datetime.now().isoformat(timespec="minutes"),
        "forecast_hours_checked": forecast_hours,
        "source": "Open-Meteo",
        "notice": "These are app-generated screening alerts based on forecast data, not official weather warnings. Thresholds are configurable and may not match government warning criteria.",
    }
