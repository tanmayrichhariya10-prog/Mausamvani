"""Pandas/NumPy analysis helpers for saved Mausamvani weather observations."""

import numpy as np
import pandas as pd


def _number_or_none(value, digits=2):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits)


def enrich_analytics_with_pandas(payload):
    """Add descriptive statistics without changing the existing analytics schema."""
    result = dict(payload or {})
    records = result.get("records") or []
    frame = pd.DataFrame.from_records(records)

    numeric_columns = [
        "temperature", "feels_like", "humidity", "wind_speed", "precipitation"
    ]
    for column in numeric_columns:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    def describe(column):
        if column not in frame.columns:
            values = pd.Series(dtype="float64")
        else:
            values = frame[column].dropna()
        if values.empty:
            return {"count": 0, "mean": None, "median": None, "min": None, "max": None, "std": None}
        return {
            "count": int(values.count()),
            "mean": _number_or_none(np.mean(values)),
            "median": _number_or_none(np.median(values)),
            "min": _number_or_none(np.min(values)),
            "max": _number_or_none(np.max(values)),
            "std": _number_or_none(np.std(values, ddof=0)),
        }

    city_summary = []
    if not frame.empty and "location_name" in frame.columns:
        for city, group in frame.groupby("location_name", dropna=False):
            city_summary.append({
                "city": str(city) if pd.notna(city) else "Unknown",
                "record_count": int(len(group)),
                "temperature_average": _number_or_none(group["temperature"].mean()) if "temperature" in group else None,
                "precipitation_total": _number_or_none(group["precipitation"].fillna(0).sum()) if "precipitation" in group else None,
                "humidity_average": _number_or_none(group["humidity"].mean()) if "humidity" in group else None,
            })
        city_summary.sort(key=lambda item: item["record_count"], reverse=True)

    result["data_science"] = {
        "powered_by": ["Pandas", "NumPy"],
        "record_count": int(len(frame)),
        "temperature": describe("temperature"),
        "precipitation": describe("precipitation"),
        "humidity": describe("humidity"),
        "wind_speed": describe("wind_speed"),
        "city_summary": city_summary,
        "note": "Statistics are calculated from saved weather observations, not continuous historical measurements."
    }
    return result


def build_eda_summary(payload):
    """Return exploratory summaries and correlations for saved weather snapshots."""
    records = (payload or {}).get("records") or []
    frame = pd.DataFrame.from_records(records)
    columns = ["temperature", "feels_like", "humidity", "wind_speed", "precipitation"]
    for column in columns:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    available = [column for column in columns if column in frame.columns]
    clean = frame[available].replace([np.inf, -np.inf], np.nan) if available else pd.DataFrame()

    distributions = {}
    for column in available:
        values = clean[column].dropna()
        if values.empty:
            distributions[column] = {"count": 0, "bins": [], "message": "No saved values available."}
            continue
        counts, edges = np.histogram(values.to_numpy(dtype=float), bins=min(8, max(1, int(np.ceil(np.sqrt(len(values)))))))
        distributions[column] = {
            "count": int(values.count()),
            "bins": [{"from": _number_or_none(edges[i]), "to": _number_or_none(edges[i+1]), "count": int(counts[i])} for i in range(len(counts))],
        }

    correlations = {}
    if len(available) >= 2 and len(clean) >= 2:
        corr = clean.corr(method="pearson", min_periods=2)
        for row in corr.index:
            correlations[str(row)] = {str(col): _number_or_none(corr.loc[row, col], 3) for col in corr.columns}

    city_comparison = []
    if not frame.empty and "location_name" in frame.columns:
        for city, group in frame.groupby("location_name", dropna=False):
            item = {"city": str(city) if pd.notna(city) else "Unknown", "record_count": int(len(group))}
            for column in ["temperature", "humidity", "wind_speed", "precipitation"]:
                item[f"{column}_average"] = _number_or_none(group[column].mean()) if column in group else None
            city_comparison.append(item)
        city_comparison.sort(key=lambda item: item["record_count"], reverse=True)

    return {
        "powered_by": ["Pandas", "NumPy"],
        "record_count": int(len(frame)),
        "distributions": distributions,
        "correlation_matrix": correlations,
        "city_comparison": city_comparison,
        "insights_note": "Correlations describe relationships in saved snapshots; they do not prove causation. Results depend on the available observations.",
    }



def build_statistical_analysis(payload):
    """Calculate descriptive statistics and IQR outliers for saved observations."""
    records = (payload or {}).get("records") or []
    frame = pd.DataFrame.from_records(records)
    columns = ["temperature", "feels_like", "humidity", "wind_speed", "precipitation"]
    for column in columns:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    statistics = {}
    outliers = []
    for column in columns:
        if column not in frame.columns:
            values = pd.Series(dtype="float64")
        else:
            values = frame[column].replace([np.inf, -np.inf], np.nan).dropna()

        if values.empty:
            statistics[column] = {
                "count": 0, "mean": None, "median": None, "mode": [],
                "variance": None, "standard_deviation": None,
                "minimum": None, "q1": None, "q3": None,
                "maximum": None, "percentile_90": None,
                "iqr": None, "lower_bound": None, "upper_bound": None,
                "outlier_count": 0,
            }
            continue

        q1 = float(values.quantile(0.25))
        median = float(values.median())
        q3 = float(values.quantile(0.75))
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        modes = values.mode().tolist()
        flagged = values[(values < lower) | (values > upper)]

        statistics[column] = {
            "count": int(values.count()),
            "mean": _number_or_none(values.mean()),
            "median": _number_or_none(median),
            "mode": [_number_or_none(v) for v in modes[:5]],
            "variance": _number_or_none(values.var(ddof=0)),
            "standard_deviation": _number_or_none(values.std(ddof=0)),
            "minimum": _number_or_none(values.min()),
            "q1": _number_or_none(q1),
            "q3": _number_or_none(q3),
            "maximum": _number_or_none(values.max()),
            "percentile_90": _number_or_none(values.quantile(0.90)),
            "iqr": _number_or_none(iqr),
            "lower_bound": _number_or_none(lower),
            "upper_bound": _number_or_none(upper),
            "outlier_count": int(len(flagged)),
        }

        if len(outliers) < 100:
            for index, value in flagged.items():
                row = frame.loc[index]
                outliers.append({
                    "variable": column,
                    "value": _number_or_none(value),
                    "city": str(row.get("location_name") or "Unknown"),
                    "observed_at": str(row.get("observed_at") or row.get("saved_at") or ""),
                    "method": "IQR (1.5 × IQR)",
                })

    temperature = statistics.get("temperature", {})
    temp_outlier_count = temperature.get("outlier_count", 0)
    return {
        "powered_by": ["Pandas", "NumPy"],
        "record_count": int(len(frame)),
        "statistics": statistics,
        "outliers": outliers,
        "outlier_limit": 100,
        "temperature_anomaly_count": int(temp_outlier_count),
        "methodology": {
            "quartiles": "25th and 75th percentiles",
            "variance": "Population variance (ddof=0)",
            "outlier_detection": "Values below Q1 - 1.5×IQR or above Q3 + 1.5×IQR",
            "scope": "Only saved weather observations returned by the analytics query.",
        },
        "note": "Statistical outliers are unusual within this dataset; they are not automatically weather warnings or errors.",
    }
