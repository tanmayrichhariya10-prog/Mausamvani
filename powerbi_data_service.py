"""Prepare saved Mausamvani weather snapshots for Power BI imports."""
import pandas as pd

COLUMNS = ["location_name", "latitude", "longitude", "temperature", "feels_like", "humidity", "wind_speed", "precipitation", "weather_code", "observed_at", "saved_at"]
NUMERIC_RANGES = {"latitude": (-90, 90), "longitude": (-180, 180), "temperature": (-90, 65), "feels_like": (-90, 70), "humidity": (0, 100), "wind_speed": (0, 400), "precipitation": (0, 500), "weather_code": (0, 999)}


def prepare_powerbi_weather_data(records):
    """Normalize, validate, deduplicate and sort records; never impute weather values."""
    frame = pd.DataFrame(records or [])
    for column in COLUMNS:
        if column not in frame.columns:
            frame[column] = pd.NA
    frame = frame[COLUMNS].copy()
    input_rows = len(frame)
    duplicates_removed = 0
    if input_rows:
        frame["location_name"] = frame["location_name"].astype("string").str.strip()
        frame.loc[frame["location_name"].eq(""), "location_name"] = pd.NA
        for column, (low, high) in NUMERIC_RANGES.items():
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
            frame.loc[~frame[column].between(low, high), column] = pd.NA
        frame["weather_code"] = frame["weather_code"].round().astype("Int64")
        for column in ("observed_at", "saved_at"):
            frame[column] = frame[column].astype("string").str.strip()
            frame.loc[frame[column].eq(""), column] = pd.NA
        frame["_dedupe_time"] = frame["observed_at"].fillna(frame["saved_at"])
        duplicate_mask = frame["location_name"].notna() & frame["_dedupe_time"].notna() & frame.duplicated(subset=["location_name", "_dedupe_time"], keep="last")
        duplicates_removed = int(duplicate_mask.sum())
        frame = frame.loc[~duplicate_mask].drop(columns=["_dedupe_time"])
        frame = frame.sort_values(["observed_at", "saved_at"], na_position="last", kind="stable")
    report = {
        "status": "ok", "input_rows": input_rows, "output_rows": len(frame),
        "duplicate_rows_removed": duplicates_removed,
        "rows_with_missing_city": int(frame["location_name"].isna().sum()),
        "missing_values_by_column": {c: int(frame[c].isna().sum()) for c in COLUMNS},
        "cleaning_rules": ["Trim whitespace from city names.", "Convert numeric fields; invalid text becomes blank.", "Set out-of-range numeric values to blank.", "Remove duplicate city/time records, keeping the latest saved copy.", "Sort chronologically by observed_at and saved_at.", "Preserve missing values as blanks; do not impute weather measurements."],
        "notes": ["Plausibility checks are data-quality filters, not meteorological validation.", "Rows with missing weather measurements are retained for transparent reporting."]
    }
    return frame[COLUMNS], report


def build_city_weather_comparison(records):
    """Aggregate cleaned weather snapshots into comparable city-level metrics."""
    frame, quality = prepare_powerbi_weather_data(records)
    if frame.empty or frame["location_name"].dropna().empty:
        return [], {"status": "ok", "cities_compared": 0, "source_rows": len(frame), "data_quality": quality}

    metrics = ["temperature", "feels_like", "humidity", "wind_speed", "precipitation"]
    rows = []
    for city, group in frame.dropna(subset=["location_name"]).groupby("location_name", sort=True):
        item = {"city": str(city), "observation_count": int(len(group))}
        for column in metrics:
            values = pd.to_numeric(group[column], errors="coerce").dropna()
            item[f"{column}_avg"] = round(float(values.mean()), 2) if not values.empty else None
            item[f"{column}_min"] = round(float(values.min()), 2) if not values.empty else None
            item[f"{column}_max"] = round(float(values.max()), 2) if not values.empty else None
        latest = group.dropna(subset=["observed_at"]).tail(1)
        item["latest_observed_at"] = str(latest.iloc[0]["observed_at"]) if not latest.empty else None
        rows.append(item)

    return rows, {"status": "ok", "cities_compared": len(rows), "source_rows": len(frame), "metrics": metrics, "aggregation": "city-wise average, minimum and maximum across cleaned saved observations", "data_quality": quality}
