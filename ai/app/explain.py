"""Exact explanations for the calibrated linear models ExamGuard ships.

Supported structure (the trainers produce exactly this):

    CalibratedClassifierCV(
        Pipeline(StandardScaler, LogisticRegression), method="sigmoid", ensemble=False
    )

For that structure the calibrated log-odds are an exact sum::

    decision  = b0 + sum_i w_i * (x_i - mean_i) / scale_i
    log-odds  = -(A * decision + B)
              = baseline + sum_i contribution_i
    baseline       = -(A * b0 + B)
    contribution_i = -A * w_i * (x_i - mean_i) / scale_i

Contributions are in log-odds units relative to a feature sitting at its training mean, so a
negative value means "this feature lowered the priority". Policy caps are applied after the
model and are reported separately; they are never redistributed over features.

Any other structure (for example the legacy ``ensemble=True`` average of several calibrated
models, whose average of sigmoids is not additive) yields ``None``: callers must then say the
explanation is unavailable instead of presenting rule weights as model reasons.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

NEUTRAL_LOG_ODDS = 0.05
EXPLANATION_METHOD = "EXACT_LOG_ODDS"


@dataclass(frozen=True)
class LinearExplanation:
    baseline_log_odds: float
    contributions: dict[str, float]
    log_odds: float
    probability: float

    def as_dict(self, *, limit: int = 6, cap: float | None = None, capped: bool = False) -> dict:
        ranked = sorted(self.contributions.items(), key=lambda item: (-abs(item[1]), item[0]))
        drivers = [
            {
                "feature": name,
                "logOdds": round(value, 4),
                "direction": (
                    "neutral"
                    if abs(value) < NEUTRAL_LOG_ODDS
                    else "raises"
                    if value > 0
                    else "lowers"
                ),
            }
            for name, value in ranked[:limit]
        ]
        return {
            "method": EXPLANATION_METHOD,
            "units": "log-odds relative to training means",
            "baselineLogOdds": round(self.baseline_log_odds, 4),
            "logOdds": round(self.log_odds, 4),
            "modelProbability": round(self.probability, 4),
            "drivers": drivers,
            "omittedFeatures": max(0, len(ranked) - limit),
            "policyCap": {"applied": capped, "cap": cap},
        }


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exponent = math.exp(value)
    return exponent / (1.0 + exponent)


def linear_parameters(model: Any) -> dict | None:
    """Return scaler/coefficient/calibrator parameters, or None if not exactly explainable."""
    try:
        calibrated = model.calibrated_classifiers_
        if len(calibrated) != 1 or calibrated[0].method != "sigmoid":
            return None
        pipeline = calibrated[0].estimator
        scaler, logistic = pipeline[0], pipeline[-1]
        if len(pipeline) != 2 or type(scaler).__name__ != "StandardScaler":
            return None
        if type(logistic).__name__ != "LogisticRegression" or logistic.coef_.shape[0] != 1:
            return None
        calibrator = calibrated[0].calibrators[0]
        mean = [float(value) for value in (scaler.mean_ if scaler.with_mean else [0.0] * len(logistic.coef_[0]))]
        scale = [float(value) for value in (scaler.scale_ if scaler.with_std else [1.0] * len(logistic.coef_[0]))]
        return {
            "mean": mean,
            "scale": scale,
            "coefficients": [float(value) for value in logistic.coef_[0]],
            "intercept": float(logistic.intercept_[0]),
            "calibratorA": float(calibrator.a_),
            "calibratorB": float(calibrator.b_),
            "classes": [int(value) for value in model.classes_],
        }
    except (AttributeError, IndexError, TypeError):
        return None


def explain_linear(model: Any, feature_order: list[str], vector: list[float]) -> LinearExplanation | None:
    parameters = linear_parameters(model)
    if parameters is None or parameters["classes"] != [0, 1]:
        return None
    if len(vector) != len(feature_order) or len(vector) != len(parameters["coefficients"]):
        return None
    a = parameters["calibratorA"]
    contributions = {}
    for name, value, mean, scale, weight in zip(
        feature_order, vector, parameters["mean"], parameters["scale"], parameters["coefficients"]
    ):
        standardized = (float(value) - mean) / scale if scale else 0.0
        contributions[name] = -a * weight * standardized
    baseline = -(a * parameters["intercept"] + parameters["calibratorB"])
    log_odds = baseline + sum(contributions.values())
    return LinearExplanation(baseline, contributions, log_odds, _sigmoid(log_odds))


def unavailable(reason: str) -> dict:
    return {"method": "UNAVAILABLE", "reason": reason, "drivers": []}
