"""Post-policy ranking, calibration, and review-workload metrics."""

from __future__ import annotations

import math
from collections import Counter
from typing import Callable, Iterable

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

DEFAULT_BUDGETS = ((0.01, "fraction"), (0.05, "fraction"), (0.10, "fraction"))


def _logit(scores: np.ndarray) -> np.ndarray:
    clipped = np.clip(scores, 1e-6, 1.0 - 1e-6)
    return np.log(clipped / (1.0 - clipped))


def _validated_scores(labels: list[int], scores: list[float]) -> tuple[np.ndarray, np.ndarray]:
    if len(labels) != len(scores):
        raise ValueError("labels and scores must have equal length")
    y = np.asarray(labels, dtype=int)
    p = np.asarray(scores, dtype=float)
    if not np.isin(y, [0, 1]).all():
        raise ValueError("labels must be binary 0/1 values")
    if not np.isfinite(p).all():
        raise ValueError("scores must be finite")
    return y, p


def calibration_metrics(labels: list[int], probabilities: list[float], bins: int = 15) -> dict:
    if bins < 1:
        raise ValueError("bins must be positive")
    empty = {"brier": None, "ece": None, "slope": None, "intercept": None, "bins": []}
    if not labels:
        return empty
    y, p = _validated_scores(labels, probabilities)
    if not ((p >= 0.0) & (p <= 1.0)).all():
        raise ValueError("probabilities must be in [0, 1]")
    edges = np.linspace(0.0, 1.0, bins + 1)
    reliability = []
    ece = 0.0
    for index in range(bins):
        mask = (p >= edges[index]) & (p < edges[index + 1] if index < bins - 1 else p <= edges[index + 1])
        if not mask.any():
            continue
        count = int(mask.sum())
        confidence = float(p[mask].mean())
        accuracy = float(y[mask].mean())
        reliability.append(
            {
                "lower": float(edges[index]),
                "upper": float(edges[index + 1]),
                "count": count,
                "confidence": confidence,
                "accuracy": accuracy,
            }
        )
        ece += count / len(y) * abs(accuracy - confidence)
    slope = intercept = None
    if len(np.unique(y)) == 2:
        calibrator = LogisticRegression(C=np.inf, solver="lbfgs", max_iter=2000)
        calibrator.fit(_logit(p).reshape(-1, 1), y)
        slope = float(calibrator.coef_[0][0])
        intercept = float(calibrator.intercept_[0])
    return {
        "brier": float(np.mean((y - p) ** 2)),
        "ece": float(ece),
        "slope": slope,
        "intercept": intercept,
        "bins": reliability,
    }


def threshold_metrics(labels: list[int], scores: list[float], threshold: float) -> dict:
    y, p = _validated_scores(labels, scores)
    if not math.isfinite(float(threshold)):
        raise ValueError("threshold must be finite")
    if not len(y):
        return {
            "threshold": float(threshold),
            "flagged": 0,
            "truePositives": 0,
            "falsePositives": 0,
            "falseNegatives": 0,
            "precision": None,
            "recall": None,
            "f1": None,
            "accuracy": None,
        }
    predicted = p >= float(threshold)
    true_positives = int(np.sum(predicted & (y == 1)))
    false_positives = int(np.sum(predicted & (y == 0)))
    false_negatives = int(np.sum(~predicted & (y == 1)))
    precision = true_positives / (true_positives + false_positives) if predicted.any() else 0.0
    positives = int(y.sum())
    recall = true_positives / positives if positives else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "threshold": float(threshold),
        "flagged": int(predicted.sum()),
        "truePositives": true_positives,
        "falsePositives": false_positives,
        "falseNegatives": false_negatives,
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "accuracy": float(np.mean(predicted == y)),
    }


def select_threshold(labels: list[int], scores: list[float], *, steps: int = 100) -> tuple[float, float]:
    if steps < 1:
        raise ValueError("threshold grid steps must be positive")
    if not labels:
        raise ValueError("threshold selection requires validation labels")
    best: tuple[float, float, float] | None = None
    for threshold in np.linspace(0.0, 1.0, steps + 1):
        metrics = threshold_metrics(labels, scores, float(threshold))
        candidate = (metrics["f1"], -abs(float(threshold) - 0.5), -float(threshold))
        if best is None or candidate > best:
            best = candidate
    assert best is not None
    return -best[2], best[0]


def budget_count(
    total: int,
    budget: int | float,
    *,
    unit: str = "fraction",
    minutes_per_case: float = 5.0,
) -> int:
    if total < 0:
        raise ValueError("total must be non-negative")
    if total == 0:
        return 0
    if not math.isfinite(float(budget)) or float(budget) <= 0:
        raise ValueError("budget must be positive")
    if unit == "fraction":
        if not 0.0 < float(budget) <= 1.0:
            raise ValueError("fraction budget must be in (0, 1]")
        return max(1, int(total * float(budget)))
    if unit == "cases":
        if not float(budget).is_integer():
            raise ValueError("case budget must be an integer")
        return max(1, min(total, int(budget)))
    if unit == "minutes":
        if not math.isfinite(minutes_per_case) or minutes_per_case <= 0:
            raise ValueError("minutes_per_case must be positive")
        return max(1, min(total, int(float(budget) / minutes_per_case)))
    raise ValueError(f"unknown budget unit: {unit}")


def ranking_metrics(
    labels: list[int],
    scores: list[float],
    unit_ids: list[str],
    budgets: Iterable[tuple[int | float, str]] = DEFAULT_BUDGETS,
    *,
    minutes_per_case: float = 5.0,
    selectable: list[bool] | None = None,
) -> dict:
    if not (len(labels) == len(scores) == len(unit_ids)):
        raise ValueError("labels, scores, and unit_ids must have equal length")
    if selectable is not None and len(selectable) != len(labels):
        raise ValueError("selectable and labels must have equal length")
    if len(set(unit_ids)) != len(unit_ids):
        raise ValueError("unit_ids must be unique")
    if not labels:
        return {"rows": 0, "positives": 0, "averagePrecision": None, "rocAuc": None, "budgets": []}
    y, p = _validated_scores(labels, scores)
    order = sorted(range(len(labels)), key=lambda index: (-p[index], unit_ids[index]))
    queue = order if selectable is None else [index for index in order if selectable[index]]
    positives = int(y.sum())
    single_class = len(np.unique(y)) < 2
    results = []
    for budget, unit in budgets:
        reviewed = min(
            len(queue),
            budget_count(len(y), budget, unit=unit, minutes_per_case=minutes_per_case),
        )
        selected = np.asarray(queue[:reviewed], dtype=int)
        true_positives = int(y[selected].sum())
        false_positives = reviewed - true_positives
        recall = true_positives / positives if positives else None
        precision = true_positives / reviewed if reviewed else None
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0
        results.append(
            {
                "budget": budget,
                "unit": unit,
                "reviewed": reviewed,
                "truePositives": true_positives,
                "falsePositives": false_positives,
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "falseAlarmsPerReviewed": false_positives / reviewed if reviewed else None,
                "falseAlarmsPer1000Eligible": false_positives / len(y) * 1000.0,
                "selectionRate": reviewed / len(y),
                "positivesRemaining": positives - true_positives,
                "missedPositives": positives - true_positives,
            }
        )
    return {
        "rows": len(y),
        "positives": positives,
        "positiveRate": positives / len(y),
        "selectable": len(queue),
        "policyExcluded": len(y) - len(queue),
        "averagePrecision": None if single_class else float(average_precision_score(y, p)),
        "rocAuc": None if single_class else float(roc_auc_score(y, p)),
        "budgets": results,
    }


def clustered_bootstrap_ci(
    labels: list[int],
    scores: list[float],
    groups: list[str],
    metric: Callable[[list[int], list[float]], float],
    *,
    iterations: int = 500,
    seed: int = 7,
    confidence: float = 0.95,
) -> dict | None:
    if not (len(labels) == len(scores) == len(groups)):
        raise ValueError("labels, scores, and groups must have equal length")
    if iterations < 1 or not 0.0 < confidence < 1.0:
        raise ValueError("iterations and confidence must define a valid interval")
    _validated_scores(labels, scores)
    members = {
        group: [index for index, value in enumerate(groups) if value == group]
        for group in sorted(set(groups))
    }
    if len(members) < 2:
        return None
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(iterations):
        sampled = Counter(rng.choice(list(members), size=len(members), replace=True).tolist())
        indices = [index for group, count in sampled.items() for index in members[group] for _ in range(count)]
        sampled_labels = [labels[index] for index in indices]
        if len(set(sampled_labels)) < 2:
            continue
        try:
            value = metric(sampled_labels, [scores[index] for index in indices])
        except ValueError:
            continue
        if value is not None and math.isfinite(value):
            values.append(float(value))
    if not values:
        return None
    alpha = (1.0 - confidence) / 2.0
    lower, upper = np.quantile(values, [alpha, 1.0 - alpha])
    return {
        "lower": float(lower),
        "upper": float(upper),
        "iterations": len(values),
        "requestedIterations": iterations,
        "groups": len(members),
        "confidence": confidence,
        "method": "cluster-bootstrap",
    }


def evaluate_scores(
    rows: list[dict],
    scores: list[float],
    *,
    probabilities: list[float] | None = None,
    budgets: Iterable[tuple[int | float, str]] = DEFAULT_BUDGETS,
    minutes_per_case: float = 5.0,
    selectable: list[bool] | None = None,
    bootstrap_iterations: int = 0,
    seed: int = 7,
) -> dict:
    if len(rows) != len(scores):
        raise ValueError("rows and scores must have equal length")
    if probabilities is not None and len(probabilities) != len(rows):
        raise ValueError("probabilities and rows must have equal length")
    labels = [int(row["label"]) for row in rows]
    unit_ids = [str(row.get("unitId", index)) for index, row in enumerate(rows)]
    groups = [str(row.get("cohort", row.get("candidateGroupId", "all"))) for row in rows]
    report = ranking_metrics(
        labels,
        scores,
        unit_ids,
        budgets,
        minutes_per_case=minutes_per_case,
        selectable=selectable,
    )
    if probabilities is None:
        report["calibration"] = {
            "status": "NOT_APPLICABLE",
            "reason": "Calibration requires explicit probabilities; capped review priorities are not probabilities.",
            "brier": None,
            "ece": None,
            "slope": None,
            "intercept": None,
            "bins": [],
        }
    else:
        report["calibration"] = calibration_metrics(labels, probabilities)
    if bootstrap_iterations:
        report["averagePrecisionCi"] = clustered_bootstrap_ci(
            labels,
            scores,
            groups,
            lambda y, p: float(average_precision_score(y, p)),
            iterations=bootstrap_iterations,
            seed=seed,
        )
    return report
