from io import BytesIO
from datetime import datetime
from xml.sax.saxutils import escape

import requests
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


# WMO weather interpretation codes returned by Open-Meteo.
WMO_CONDITIONS = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def weather_condition(code):
    """Return a readable description for an Open-Meteo WMO weather code."""
    if code is None:
        return "Not available"
    try:
        numeric_code = int(code)
    except (TypeError, ValueError):
        return str(code)
    return WMO_CONDITIONS.get(numeric_code, f"Unknown condition (code {numeric_code})")


def _reverse_geocode(latitude, longitude):
    """Best-effort OSM reverse geocoding for map-selected coordinates.

    This is optional: if the service is unavailable or rate-limited, the PDF
    still generates and displays the coordinates instead of failing.
    """
    if latitude is None or longitude is None:
        return None
    try:
        response = requests.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={
                "lat": latitude,
                "lon": longitude,
                "format": "jsonv2",
                "zoom": 10,
                "addressdetails": 1,
            },
            headers={"User-Agent": "MausamvaniWeatherApp/1.0 (weather report location lookup)"},
            timeout=3,
        )
        response.raise_for_status()
        address = (response.json() or {}).get("address") or {}
        place = (
            address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("municipality")
            or address.get("suburb")
            or address.get("county")
        )
        region = address.get("state") or address.get("state_district") or ""
        country = address.get("country") or ""
        if place:
            return {"name": place, "region": region, "country": country}
    except (requests.RequestException, ValueError, TypeError):
        pass
    return None


def _location_for_report(location):
    location = dict(location or {})
    name = str(location.get("name") or "").strip()
    # Coordinate-only names are produced when a user clicks directly on the map.
    looks_like_coordinates = not name or ("," in name and all(
        part.strip().replace("-", "", 1).replace(".", "", 1).isdigit()
        for part in name.split(",", 1)
    ))
    if looks_like_coordinates:
        resolved = _reverse_geocode(location.get("latitude"), location.get("longitude"))
        if resolved:
            location.update(resolved)
        elif not name:
            location["name"] = "Selected location"
    return location


def _safe(value):
    return escape(str(value if value is not None else "--"))


def build_weather_report(weather):
    """Build a printable PDF from a live Open-Meteo weather payload."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="ReportTitle", parent=styles["Title"], alignment=0,
        textColor=colors.HexColor("#173b63"), fontSize=22, leading=26, spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="SectionBlue", parent=styles["Heading2"],
        textColor=colors.HexColor("#176b87"), fontSize=13,
        leading=16, spaceBefore=10, spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name="SmallMuted", parent=styles["Normal"],
        textColor=colors.HexColor("#617184"), fontSize=8, leading=11,
    ))

    location = _location_for_report(weather.get("location") or {})
    current = weather.get("current") or {}
    hourly = weather.get("hourly") or {}
    daily = weather.get("daily") or {}
    units = weather.get("units") or {}

    city = str(location.get("name") or "Selected location")
    region = " · ".join(str(x) for x in [location.get("region"), location.get("country")] if x)
    temp_unit = units.get("temperature", "°C")
    wind_unit = units.get("wind_speed", "km/h")
    rain_unit = units.get("precipitation", "mm")

    story = [
        Paragraph("MAUSAMVANI", styles["ReportTitle"]),
        Paragraph("Your Intelligent Weather Companion", styles["SmallMuted"]),
        Spacer(1, 5 * mm),
        Paragraph(f"Weather Report — {_safe(city)}", styles["Heading1"]),
    ]
    if region:
        story.append(Paragraph(_safe(region), styles["Normal"]))
    generated = datetime.now().strftime("%d %b %Y, %I:%M %p")
    timezone = location.get("timezone") or "provider local time"
    story.append(Paragraph(
        f"Generated: {_safe(generated)} · Data source: Open-Meteo · Local time: {_safe(timezone)}",
        styles["SmallMuted"],
    ))

    story.append(Paragraph("Current conditions", styles["SectionBlue"]))
    condition = weather_condition(current.get("weather_code"))
    rows = [
        ["Metric", "Reading", "Metric", "Reading"],
        ["Condition", condition, "Temperature", f"{current.get('temperature_2m', '--')} {temp_unit}"],
        ["Feels like", f"{current.get('apparent_temperature', '--')} {temp_unit}", "Humidity", f"{current.get('relative_humidity_2m', '--')}%"],
        ["Wind speed", f"{current.get('wind_speed_10m', '--')} {wind_unit}", "Precipitation", f"{current.get('precipitation', '--')} {rain_unit}"],
        ["Observed at", current.get("time", "--"), "Coordinates", f"{location.get('latitude', '--')}, {location.get('longitude', '--')}"],
    ]
    current_table = Table(rows, colWidths=[30 * mm, 52 * mm, 30 * mm, 52 * mm], repeatRows=1)
    current_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#173b63")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f3f7fb")),
        ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#d7e0e9")),
        ("PADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(current_table)

    story.append(Paragraph("Next 12 hours", styles["SectionBlue"]))
    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    probabilities = hourly.get("precipitation_probability") or []
    rainfall = hourly.get("precipitation") or []
    now = str(current.get("time") or "")
    start = next((i for i, value in enumerate(times) if str(value) >= now), 0)
    hourly_rows = [["Time", "Temperature", "Rain chance", "Precipitation"]]
    for i in range(start, min(start + 12, len(times))):
        hourly_rows.append([
            str(times[i]).replace("T", " "),
            f"{temps[i]} {temp_unit}" if i < len(temps) and temps[i] is not None else "--",
            f"{probabilities[i]}%" if i < len(probabilities) and probabilities[i] is not None else "--",
            f"{rainfall[i]} {rain_unit}" if i < len(rainfall) and rainfall[i] is not None else "--",
        ])
    if len(hourly_rows) == 1:
        hourly_rows.append(["Hourly forecast unavailable", "--", "--", "--"])
    hourly_table = Table(hourly_rows, colWidths=[48 * mm, 38 * mm, 38 * mm, 40 * mm], repeatRows=1)
    hourly_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#176b87")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#d7e0e9")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f7fb")]),
        ("PADDING", (0, 0), (-1, -1), 5),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
    ]))
    story.append(hourly_table)

    story.append(Paragraph("7-day forecast", styles["SectionBlue"]))
    dates = daily.get("time") or []
    codes = daily.get("weather_code") or []
    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    rain_max = daily.get("precipitation_probability_max") or []
    daily_rows = [["Date", "Condition", "Low", "High", "Rain chance"]]
    for i, date in enumerate(dates[:7]):
        daily_rows.append([
            str(date),
            weather_condition(codes[i]) if i < len(codes) else "--",
            f"{lows[i]} {temp_unit}" if i < len(lows) and lows[i] is not None else "--",
            f"{highs[i]} {temp_unit}" if i < len(highs) and highs[i] is not None else "--",
            f"{rain_max[i]}%" if i < len(rain_max) and rain_max[i] is not None else "--",
        ])
    if len(daily_rows) == 1:
        daily_rows.append(["Daily forecast unavailable", "--", "--", "--", "--"])
    daily_table = Table(daily_rows, colWidths=[27 * mm, 42 * mm, 29 * mm, 29 * mm, 35 * mm], repeatRows=1)
    daily_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#173b63")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#d7e0e9")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f7fb")]),
        ("PADDING", (0, 0), (-1, -1), 5),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(daily_table)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        "Weather values are model-based forecasts and may change. This report is informational and is not an official weather warning.",
        styles["SmallMuted"],
    ))
    story.append(Paragraph("Source: Open-Meteo · Generated by Mausamvani", styles["SmallMuted"]))

    doc.build(story)
    buffer.seek(0)
    return buffer
