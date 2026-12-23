"""Experimental time-series forecasting from Mausamvani's saved observations.

Forecast horizons are observation steps, not fixed hours. Saved snapshots may
be irregular, so this module reports interval quality and does not fabricate
missing historical readings.
"""
from datetime import datetime, timedelta, timezone
import math

import numpy as np
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def _finite(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # Keep naive database timestamps as local wall time. Convert explicitly
        # timezone-aware timestamps to local time before interval calculations.
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError, OverflowError):
        return None


def _features(values):
    a, b, c = values[-1], values[-2], values[-3]
    return [a, b, c, (a + b + c) / 3.0, a - b]


def build_time_series_forecast(analytics_payload, steps=6):
    city = analytics_payload.get("city")
    steps = max(1, min(int(steps), 12))
    rows = []
    for row in analytics_payload.get("records") or []:
        temp = _finite(row.get("temperature"))
        stamp = _parse_time(row.get("observed_at") or row.get("saved_at"))
        if temp is not None and stamp is not None:
            rows.append((stamp, temp))
    rows.sort(key=lambda item: item[0])

    # Duplicate timestamps count as one observation; keep the last reading.
    deduped = {}
    for stamp, temp in rows:
        deduped[stamp] = temp
    observations = sorted(deduped.items(), key=lambda item: item[0])
    values = [item[1] for item in observations]
    if len(values) < 15:
        return {
            "status": "insufficient_data",
            "city": city,
            "message": "At least 15 timestamped temperature observations are required for this experimental forecast.",
            "usable_observations": len(values),
            "minimum_required": 15,
            "scope": "Saved weather observations for the selected city only.",
        }

    intervals = [
        (observations[i][0] - observations[i - 1][0]).total_seconds() / 60.0
        for i in range(1, len(observations))
    ]
    median_interval = max(1.0, float(np.median(intervals)))
    long_gaps = [gap for gap in intervals if gap > median_interval * 2.5]
    estimated_missing = sum(max(0, int(round(gap / median_interval)) - 1) for gap in long_gaps)
    interval_std = float(np.std(intervals)) if intervals else 0.0
    interval_cv = interval_std / median_interval if median_interval else 0.0
    irregular = bool(long_gaps) or interval_cv > 0.5

    X, y = [], []
    for index in range(3, len(values)):
        X.append(_features(values[:index]))
        y.append(values[index])
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)

    split = max(3, int(len(X) * 0.8))
    split = min(split, len(X) - 2)
    model = LinearRegression().fit(X[:split], y[:split])
    test_predictions = model.predict(X[split:])
    actual = y[split:]
    mae = float(mean_absolute_error(actual, test_predictions))
    rmse = float(np.sqrt(mean_squared_error(actual, test_predictions)))
    r2 = float(r2_score(actual, test_predictions)) if len(actual) >= 2 else None

    # Refit on all labelled history for recursive future predictions.
    final_model = LinearRegression().fit(X, y)
    rolling = list(values[-3:])
    forecast = []
    last_observation_time = observations[-1][0]
    now_local = datetime.now().astimezone().replace(tzinfo=None)
    # Do not label a newly generated forecast with timestamps already in the past
    # when the latest saved weather snapshot is stale.
    forecast_anchor = max(last_observation_time, now_local)
    interval = timedelta(minutes=median_interval)
    for step in range(1, steps + 1):
        predicted = float(final_model.predict(np.asarray([_features(rolling)], dtype=float))[0])
        predicted = max(-90.0, min(65.0, predicted))
        rolling.append(predicted)
        forecast_time = forecast_anchor + interval * step
        forecast.append({
            "step": step,
            "timestamp": forecast_time.isoformat(timespec="minutes"),
            "temperature_celsius": round(predicted, 1),
        })

    quality_warnings = []
    if long_gaps:
        quality_warnings.append(
            f"{len(long_gaps)} long observation gap(s) exceed 2.5 times the median interval."
        )
    if interval_cv > 0.5:
        quality_warnings.append("Observation intervals vary substantially; forecast timing is approximate.")
    if estimated_missing:
        quality_warnings.append(
            f"Approximately {estimated_missing} expected observation slot(s) may be missing; no values were imputed."
        )

    return {
        "status": "ok",
        "city": city,
        "method": "LinearRegression autoregression with 3 temperature lags, rolling mean and recent change",
        "target": "Future temperature at the next saved-observation intervals (°C)",
        "forecast_steps": steps,
        "latest_observation": {
            "timestamp": last_observation_time.isoformat(timespec="minutes"),
            "temperature_celsius": round(values[-1], 1),
        },
        "forecast_schedule": {
            "anchor_timestamp": forecast_anchor.isoformat(timespec="minutes"),
            "anchor_reason": "Current local time was used because the latest saved observation was older than now."
            if forecast_anchor > last_observation_time else "Latest saved observation.",
            "interval_minutes": round(median_interval, 1),
        },
        "forecast": forecast,
        "data_quality": {
            "usable_observations": len(observations),
            "median_observation_interval_minutes": round(median_interval, 1),
            "minimum_interval_minutes": round(min(intervals), 1),
            "maximum_interval_minutes": round(max(intervals), 1),
            "interval_standard_deviation_minutes": round(interval_std, 1),
            "interval_coefficient_of_variation": round(interval_cv, 3),
            "long_gaps_over_2_5x_median": len(long_gaps),
            "estimated_missing_observation_slots": int(estimated_missing),
            "irregular_intervals": irregular,
            "missing_values_imputed": False,
            "timestamped_records_only": True,
            "warnings": quality_warnings,
        },
        "evaluation": {
            "method": "Chronological 80/20 holdout; no random shuffle",
            "mae_celsius": round(mae, 3),
            "rmse_celsius": round(rmse, 3),
            "r2": round(r2, 3) if r2 is not None and math.isfinite(r2) else None,
            "test_samples": int(len(actual)),
        },
        "limitations": [
            "Forecast points are observation steps, not guaranteed hourly or daily forecasts.",
            "Forecast timestamps use the median interval and may be approximate when observations are irregular.",
            "Missing historical readings are reported, not imputed.",
            "Sparse snapshots and seasonal changes can reduce reliability.",
            "This is an experimental data-science forecast, not an official meteorological forecast.",
        ],
    }


def build_forecast_model_comparison(analytics_payload):
    """Compare simple forecasting methods on the same chronological holdout.

    Each test prediction is one-step-ahead and uses only observations available
    before that target. No random shuffling or future-value leakage is used.
    """
    city = analytics_payload.get("city")
    rows = []
    for row in analytics_payload.get("records") or []:
        temp = _finite(row.get("temperature"))
        stamp = _parse_time(row.get("observed_at") or row.get("saved_at"))
        if temp is not None and stamp is not None:
            rows.append((stamp, temp))
    rows.sort(key=lambda item: item[0])
    deduped = {}
    for stamp, temp in rows:
        deduped[stamp] = temp
    observations = sorted(deduped.items(), key=lambda item: item[0])
    values = [item[1] for item in observations]

    minimum = 15
    if len(values) < minimum:
        return {
            "status": "insufficient_data",
            "city": city,
            "message": f"At least {minimum} timestamped observations are required for model comparison.",
            "usable_observations": len(values),
            "minimum_required": minimum,
            "reliability": {
                "level": "Insufficient data",
                "is_probability": False,
                "explanation": "At least 15 timestamped observations are required before a comparison can be evaluated.",
                "warnings": ["Collect more timestamped observations before interpreting model reliability."],
                "recommendations": ["Continue collecting weather snapshots at reasonably regular intervals."],
            },
        }

    # Use the final 20% as chronological test; retain at least 3 training points.
    split = max(3, int(len(values) * 0.8))
    split = min(split, len(values) - 2)
    actual, predictions = [], {
        "PersistenceBaseline": [],
        "MovingAverage3": [],
        "LinearRegressionAutoregression": [],
    }
    target_times = []
    for index in range(split, len(values)):
        history = values[:index]
        target = values[index]
        actual.append(target)
        target_times.append(observations[index][0].isoformat(timespec="minutes"))
        predictions["PersistenceBaseline"].append(history[-1])
        predictions["MovingAverage3"].append(float(np.mean(history[-3:])))
        if len(history) >= 4:
            features = np.asarray([_features(history[:i]) for i in range(3, len(history))], dtype=float)
            targets = np.asarray(history[3:], dtype=float)
            estimator = LinearRegression().fit(features, targets)
            pred = float(estimator.predict(np.asarray([_features(history)], dtype=float))[0])
        else:
            pred = history[-1]
        predictions["LinearRegressionAutoregression"].append(pred)

    actual_arr = np.asarray(actual, dtype=float)
    results = []
    for name, predicted in predictions.items():
        pred_arr = np.asarray(predicted, dtype=float)
        results.append({
            "model": name,
            "mae_celsius": round(float(mean_absolute_error(actual_arr, pred_arr)), 3),
            "rmse_celsius": round(float(np.sqrt(mean_squared_error(actual_arr, pred_arr))), 3),
            "r2": round(float(r2_score(actual_arr, pred_arr)), 3) if len(actual_arr) >= 2 else None,
            "test_samples": int(len(actual_arr)),
        })
    best = min(results, key=lambda item: item["mae_celsius"])
    # Reliability is a cautious evidence rating, not a statistical confidence
    # interval or probability that a forecast will be correct.
    intervals = [
        (observations[i][0] - observations[i - 1][0]).total_seconds() / 60.0
        for i in range(1, len(observations))
    ]
    median_interval = float(np.median(intervals)) if intervals else 0.0
    interval_cv = (float(np.std(intervals)) / median_interval) if median_interval else 0.0
    long_gap_count = sum(1 for gap in intervals if median_interval and gap > 2.5 * median_interval)
    warnings = []
    if len(values) < 30:
        warnings.append("Historical sample is small; collect more saved observations before relying on this model.")
    if len(actual) < 10:
        warnings.append("Fewer than 10 holdout samples are available, so accuracy metrics are unstable.")
    if best["r2"] is None or best["r2"] < 0:
        warnings.append("The best model has negative R² and performed worse than predicting the holdout mean.")
    if best["mae_celsius"] > 1.0:
        warnings.append("The best model's average absolute error exceeds 1°C on this holdout.")
    if interval_cv > 0.5:
        warnings.append("Observation timing is irregular; the model's next-step horizon is not a consistent duration.")
    if long_gap_count:
        warnings.append(f"{long_gap_count} long gap(s) were detected between saved observations.")
    if len(actual) >= 20 and best["r2"] is not None and best["r2"] >= 0 and best["mae_celsius"] <= 1.0 and interval_cv <= 0.5:
        reliability_level = "Promising · experimental"
    elif len(actual) >= 10 and len(values) >= 30:
        reliability_level = "Limited · use cautiously"
    else:
        reliability_level = "Very limited · more data needed"
    recommendations = []
    if len(values) < 50:
        recommendations.append("Continue collecting timestamped weather snapshots to enlarge the training history.")
    if interval_cv > 0.5 or long_gap_count:
        recommendations.append("Aim for more regular observation intervals; do not fill gaps with invented readings.")
    if best["r2"] is None or best["r2"] < 0 or best["mae_celsius"] > 1.0:
        recommendations.append("Treat the persistence baseline as a benchmark and improve features before using forecasts operationally.")
    recommendations.append("Compare performance again on a larger, newer chronological holdout after more data is collected.")
    reliability = {
        "level": reliability_level,
        "is_probability": False,
        "explanation": "Evidence rating based on sample size, holdout error, R² and timestamp regularity; it is not a probability or confidence interval.",
        "usable_observations": int(len(values)),
        "training_observations": int(split),
        "test_samples": int(len(actual)),
        "best_model": best["model"],
        "best_mae_celsius": best["mae_celsius"],
        "best_r2": best["r2"],
        "median_interval_minutes": round(median_interval, 1),
        "interval_coefficient_of_variation": round(interval_cv, 3),
        "long_gap_count": int(long_gap_count),
        "warnings": warnings,
        "recommendations": recommendations,
    }
    comparison_rows = []
    for i, target in enumerate(actual):
        comparison_rows.append({
            "timestamp": target_times[i],
            "actual_celsius": round(float(target), 2),
            **{name: round(float(pred[i]), 2) for name, pred in predictions.items()},
        })
    return {
        "status": "ok",
        "city": city,
        "method": "Walk-forward chronological 80/20 holdout; no random shuffle",
        "training_observations": int(split),
        "test_samples": int(len(actual)),
        "usable_observations": int(len(values)),
        "best_model_by_mae": best["model"],
        "reliability": reliability,
        "model_comparison": results,
        "actual_vs_predicted": comparison_rows,
        "limitations": [
            "Models predict the next saved-observation temperature, not a fixed hourly or daily horizon.",
            "Irregular observation intervals mean consecutive test samples may be separated by very different durations.",
            "The test set is small; metrics are estimates and can change as new observations arrive.",
            "This experimental comparison is not an official meteorological forecast.",
        ],
    }
