"""Model comparison for experimental next-saved-observation temperature prediction.

Hourly sequences are preferred when enough are available. Cities with a
non-hourly collection cadence use an interval-aware fallback whose lag features
include elapsed time. This is an educational model, not a fixed-horizon forecast.
"""
import math
from datetime import datetime

import numpy as np
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


MIN_SUPERVISED_SAMPLES = 30
MIN_INTERVAL_MINUTES = 45
MAX_INTERVAL_MINUTES = 75
MAX_TARGET_GAP_MINUTES = 180


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _metrics(actual, predicted):
    return {
        "mae_celsius": round(float(mean_absolute_error(actual, predicted)), 3),
        "rmse_celsius": round(float(np.sqrt(mean_squared_error(actual, predicted))), 3),
        "r2": round(float(r2_score(actual, predicted)), 3) if len(actual) >= 2 else None,
        "samples": int(len(actual)),
    }


def _normalize_records(records):
    """Validate and deduplicate records by observation timestamp (last wins)."""
    by_timestamp = {}
    for row in records:
        temp = _number(row.get("temperature"))
        humidity = _number(row.get("humidity"))
        wind = _number(row.get("wind_speed"))
        stamp = str(row.get("observed_at") or row.get("saved_at") or "")
        if temp is None or humidity is None or wind is None or not stamp:
            continue
        try:
            parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        # Convert naive/aware timestamps to comparable UTC-naive values.
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None)
        by_timestamp[parsed] = {
            "timestamp": stamp, "dt": parsed, "temperature": temp,
            "humidity": humidity, "wind_speed": wind,
            "precipitation": _number(row.get("precipitation")) or 0.0,
            "feels_like": _number(row.get("feels_like")),
        }
    return [by_timestamp[key] for key in sorted(by_timestamp)]


def _feature_row(window, include_intervals=False):
    prev = window[-2]
    t1, t2, t3 = (window[-offset]["temperature"] for offset in (2, 3, 4))
    feels = prev["feels_like"] if prev["feels_like"] is not None else prev["temperature"]
    values = [
        t1, t2, t3, prev["humidity"], prev["wind_speed"],
        prev["precipitation"], feels, (t1 + t2 + t3) / 3.0, t1 - t2,
    ]
    if include_intervals:
        gaps = [
            (window[j + 1]["dt"] - window[j]["dt"]).total_seconds() / 60.0
            for j in range(3)
        ]
        # Log scaling limits the influence of long collection outages.
        values.extend(math.log1p(max(0.0, gap)) for gap in gaps)
    return values


def _make_dataset(normalized, hourly_only=False):
    features, targets = [], []
    for index in range(3, len(normalized)):
        window = normalized[index - 3:index + 1]
        gaps = [(window[j + 1]["dt"] - window[j]["dt"]).total_seconds() / 60.0
                for j in range(3)]
        # A next-observation target after a long collection outage is not a
        # comparable short-step prediction. Keep the source record in the DB,
        # but exclude this training/evaluation transition from the dataset.
        target_gap_minutes = gaps[-1]
        if target_gap_minutes > MAX_TARGET_GAP_MINUTES:
            continue
        if hourly_only and not all(MIN_INTERVAL_MINUTES <= gap <= MAX_INTERVAL_MINUTES for gap in gaps):
            continue
        features.append(_feature_row(window, include_intervals=not hourly_only))
        targets.append(normalized[index]["temperature"])
    return np.asarray(features, dtype=float), np.asarray(targets, dtype=float)


def _candidates():
    return {
        "LinearRegression": LinearRegression(),
        "RandomForestRegressor": RandomForestRegressor(
            n_estimators=180, max_depth=4, min_samples_leaf=3,
            max_features=0.8, random_state=42, n_jobs=1,
        ),
        "GradientBoostingRegressor": GradientBoostingRegressor(
            n_estimators=100, learning_rate=0.03, max_depth=2,
            min_samples_leaf=3, loss="huber", random_state=42,
        ),
    }


def build_temperature_prediction(analytics_payload):
    """Evaluate chronologically and predict the next saved-observation step."""
    normalized = _normalize_records(analytics_payload.get("records") or [])
    city = analytics_payload.get("city")

    # Prefer the cleaner hourly dataset where it is large enough. For cities
    # whose collectors naturally save at other intervals, use all consecutive
    # observations with elapsed-time features instead of returning blank.
    hourly_X, hourly_y = _make_dataset(normalized, hourly_only=True)
    if len(hourly_X) >= MIN_SUPERVISED_SAMPLES:
        X, y, mode = hourly_X, hourly_y, "hourly"
    else:
        X, y = _make_dataset(normalized, hourly_only=False)
        mode = "interval_aware"

    if len(X) < MIN_SUPERVISED_SAMPLES:
        return {
            "status": "insufficient_data",
            "message": (
                f"At least {MIN_SUPERVISED_SAMPLES + 3} distinct valid observations "
                "are required for chronological train/validation/test evaluation."
            ),
            "city": city, "usable_observations": len(normalized),
            "supervised_samples": int(len(X)), "minimum_required": MIN_SUPERVISED_SAMPLES + 3,
            "target": "Next saved-observation temperature (°C)",
            "scope": "Saved observations for the requested city only.",
        }

    n = len(X)
    train_end = int(n * 0.70)
    validation_end = int(n * 0.85)
    if train_end < 10 or validation_end <= train_end or validation_end >= n:
        return {
            "status": "insufficient_data",
            "message": "Not enough samples for the chronological evaluation partitions.",
            "city": city, "usable_observations": len(normalized),
            "supervised_samples": n, "minimum_required": MIN_SUPERVISED_SAMPLES + 3,
        }

    X_train, y_train = X[:train_end], y[:train_end]
    X_val, y_val = X[train_end:validation_end], y[train_end:validation_end]
    X_test, y_test = X[validation_end:], y[validation_end:]
    candidates = _candidates()

    validation_results = [{
        "model": "PersistenceBaseline",
        **_metrics(y_val, X[train_end:validation_end, 0]),
    }]
    for name, estimator in candidates.items():
        estimator.fit(X_train, y_train)
        validation_results.append({"model": name, **_metrics(y_val, estimator.predict(X_val))})

    best_name = min(validation_results, key=lambda item: item["mae_celsius"])["model"]
    if best_name == "PersistenceBaseline":
        test_predictions = X[validation_end:, 0]
    else:
        selected = candidates[best_name]
        selected.fit(X[:validation_end], y[:validation_end])
        test_predictions = selected.predict(X_test)
    test_metrics = _metrics(y_test, test_predictions)

    latest = normalized[-1]
    latest_window = normalized[-4:] if len(normalized) >= 4 else []
    latest_hourly = bool(latest_window) and all(
        MIN_INTERVAL_MINUTES <= (latest_window[j + 1]["dt"] - latest_window[j]["dt"]).total_seconds() / 60.0 <= MAX_INTERVAL_MINUTES
        for j in range(3)
    )
    # A model trained only on hourly windows must not be applied to a different
    # live cadence. The interval-aware fallback can safely consume that cadence.
    if mode == "hourly" and not latest_hourly:
        best_name = "PersistenceBaseline"
        prediction = latest["temperature"]
    elif best_name == "PersistenceBaseline":
        prediction = latest["temperature"]
    else:
        latest_features = np.asarray([_feature_row(latest_window, include_intervals=(mode == "interval_aware"))], dtype=float)
        final_model = candidates[best_name]
        final_model.fit(X, y)
        prediction = float(final_model.predict(latest_features)[0])

    actual_vs_predicted = [
        {"sample": index + 1, "actual_celsius": round(float(actual), 2),
         "predicted_celsius": round(float(pred), 2)}
        for index, (actual, pred) in enumerate(zip(y_test, test_predictions))
    ]
    return {
        "status": "ok", "city": city, "model": best_name,
        "model_selection": "Lowest validation MAE; chronological split",
        "target": "Next saved-observation temperature (°C)",
        "prediction_celsius": round(float(prediction), 1),
        "latest_observation": {
            "timestamp": latest["timestamp"],
            "temperature_celsius": latest["temperature"],
            "humidity_percent": latest["humidity"],
            "wind_speed_kmh": latest["wind_speed"],
        },
        "training": {
            "usable_observations": len(normalized), "supervised_samples": n,
            "data_strategy": mode,
            "interval_filter": "Targets after gaps over 180 minutes are excluded; consecutive 45–75 minute windows are preferred when enough samples exist, otherwise elapsed-time features are used.",
            "latest_sequence_hourly": latest_hourly,
            "training_samples": int(len(X_train)),
            "validation_samples": int(len(X_val)),
            "test_samples": int(len(X_test)),
            "split": "Chronological 70/15/15; no random shuffle",
        },
        "validation_comparison": validation_results,
        "evaluation": test_metrics, "actual_vs_predicted": actual_vs_predicted,
        "feature_inputs": [
            "temperature_lag_1", "temperature_lag_2", "temperature_lag_3",
            "humidity_lag_1", "wind_speed_lag_1", "precipitation_lag_1",
            "feels_like_lag_1", "temperature_rolling_mean_3", "temperature_change_lag_1",
        ] + (["interval_minutes_lag_1", "interval_minutes_lag_2", "interval_minutes_lag_3"] if mode == "interval_aware" else []),
        "limitations": [
            "Predicts the next saved-observation step, not a fixed number of hours ahead.",
            "Hourly sequences are preferred; other collection cadences are represented with elapsed-time lag features.",
            "Small or irregular datasets can still produce uncertain scores; metrics describe only the chronological saved-data holdout.",
            "This is an experimental educational model, not an official meteorological forecast. Use an established weather forecast for real decisions.",
        ],
    }
