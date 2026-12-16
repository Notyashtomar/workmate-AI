"""Reproducible statistical helpers.

These functions are the only place financial and operational arithmetic is done.
Language models are not asked to calculate.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import stats


def finite_numbers(values: list[object]) -> np.ndarray:
    numbers = []
    for value in values:
        try:
            number = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            numbers.append(number)
    return np.array(numbers, dtype=float)


def modified_zscores(values: list[object]) -> dict:
    """Iglewicz and Hoaglin modified z-score. Threshold 3.5 flags an unusual point."""
    array = finite_numbers(values)
    if array.size == 0:
        return {"method": "modified z-score", "flags": [], "scores": [], "note": "No numeric values were available."}
    median = float(np.median(array))
    mad = float(stats.median_abs_deviation(array, scale=1))
    if array.size < 5:
        return {
            "method": "insufficient sample",
            "flags": [False] * int(array.size),
            "scores": [None] * int(array.size),
            "note": "Fewer than 5 numeric values, so no outlier threshold was applied.",
            "median": median,
            "mad": mad,
        }
    if mad == 0:
        flags = array > (median * 3 if median else 0)
        return {
            "method": "median multiple because MAD is zero",
            "flags": [bool(flag) for flag in flags],
            "scores": [None] * int(array.size),
            "note": "The median absolute deviation was zero. Values above three times the median were flagged.",
            "median": median,
            "mad": mad,
        }
    scores = 0.6745 * (array - median) / mad
    flags = np.abs(scores) > 3.5
    result = {
        "method": "modified z-score (Iglewicz and Hoaglin), threshold 3.5",
        "flags": [bool(flag) for flag in flags],
        "scores": [round(float(score), 3) for score in scores],
        "note": "A point is unusual when its modified z-score exceeds 3.5.",
        "median": median,
        "mad": mad,
    }
    if array.size >= 40:
        try:
            from sklearn.ensemble import IsolationForest

            forest = IsolationForest(random_state=42, contamination="auto")
            labels = forest.fit_predict(array.reshape(-1, 1))
            result["isolation_forest_flags"] = [bool(label == -1) for label in labels]
            result["method"] += "; IsolationForest (scikit-learn, random_state=42) run as a second opinion"
        except ImportError:
            result["note"] += " IsolationForest was not run because scikit-learn could not be loaded."
    return result


def forecast_linear(values: list[object], periods: int = 3) -> dict:
    """Ordinary least squares trend. Seasonality is not modelled."""
    array = finite_numbers(values)
    if array.size < 3:
        return {
            "ok": False,
            "error": "At least 3 observations are required to fit a trend. No forecast was invented.",
        }
    if periods < 1 or periods > 12:
        return {"ok": False, "error": "Forecast horizon must be between 1 and 12 periods."}
    x = np.arange(array.size, dtype=float).reshape(-1, 1)
    scipy_slope, scipy_intercept, r_value, p_value, stderr = stats.linregress(x.ravel(), array)
    fit_name = "scipy.stats.linregress"
    slope = float(scipy_slope)
    intercept = float(scipy_intercept)
    try:
        from sklearn.linear_model import LinearRegression

        model = LinearRegression()
        model.fit(x, array)
        slope = float(model.coef_[0])
        intercept = float(model.intercept_)
        fit_name = "scikit-learn LinearRegression, cross-checked with scipy.stats.linregress"
    except ImportError:
        fit_name = "scipy.stats.linregress because scikit-learn could not be loaded"
    fitted = intercept + slope * x.ravel()
    residuals = array - fitted
    degrees = max(int(array.size) - 2, 1)
    residual_scale = float(np.sqrt(np.sum(residuals**2) / degrees))
    x_mean = float(x.mean())
    ssx = float(np.sum((x.ravel() - x_mean) ** 2))
    critical = float(stats.t.ppf(0.975, degrees))
    future_rows = []
    for step in range(1, periods + 1):
        future_x = array.size - 1 + step
        predicted = intercept + slope * future_x
        leverage = 1 + 1 / array.size + ((future_x - x_mean) ** 2) / ssx if ssx else 1
        margin = critical * residual_scale * math.sqrt(max(leverage, 0))
        future_rows.append(
            {
                "period_index": int(future_x + 1),
                "forecast": round(predicted, 2),
                "lower_95": round(predicted - margin, 2),
                "upper_95": round(predicted + margin, 2),
            }
        )
    disagreement = abs(slope - float(scipy_slope)) > 1e-6 or abs(intercept - float(scipy_intercept)) > 1e-4
    return {
        "ok": True,
        "method": f"Ordinary least squares linear regression ({fit_name}).",
        "assumptions": [
            "The historical series continues as a straight line.",
            "Seasonality was not modelled.",
            "The 95% interval is an approximate prediction interval using the residual standard error and a Student-t critical value.",
            "This is not a causal forecast and it does not include events that are absent from the history.",
        ],
        "observations": int(array.size),
        "slope_per_period": round(slope, 6),
        "intercept": round(intercept, 6),
        "r_squared": round(float(r_value**2), 4),
        "p_value": None if math.isnan(float(p_value)) else round(float(p_value), 6),
        "standard_error": None if math.isnan(float(stderr)) else round(float(stderr), 6),
        "cross_check_disagreement": disagreement,
        "forecasts": future_rows,
    }
