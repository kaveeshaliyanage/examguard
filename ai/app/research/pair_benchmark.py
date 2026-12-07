"""Shared evaluation for benchmark-only external sentence/answer-pair datasets.

Every dataset adapter produces rows with ``label``, ``unitId``, ``cohort`` (the cluster used
for bootstrap intervals), ``features.lexical``/``features.semantic`` and broad subgroup fields.
This module compares fixed similarity scores, simple learned fusion, and trivial baselines on
identical splits:

* thresholds and operating points are selected on validation rows only;
* learned models are fitted on training rows only and frozen before any test row is scored;
* test sets are scored once and reported separately (never pooled into model selection).

Nothing here writes or reads production ``*_fusion.joblib`` artifacts.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from .fairness import SUBGROUP_FIELDS, subgroup_report
from .metrics import evaluate_scores, select_threshold, threshold_metrics
from .provenance import ensure_kaggle_allowed, write_manifest
from .schema import ResearchManifest
from .scoring import baseline_scores
from .tracking import (
    finalize_bundle,
    log_bundle,
    log_metrics,
    tracked_run,
    verify_bundle,
    write_environment,
    write_environment_lock,
    write_json,
)

AI_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_BUDGETS = ((0.01, "fraction"), (0.05, "fraction"), (0.10, "fraction"), (100, "cases"))
COMBINED_WEIGHTS = {"lexical": 0.5, "semantic": 0.5}
LEARNED_METHODS = {
    "logistic_lexical": ["lexical"],
    "logistic": ["lexical", "semantic"],
}
FIXED_METHODS = ("lexical", "semantic", "combined")
BASELINE_METHODS = ("prevalence", "random")
METHODS = FIXED_METHODS + tuple(LEARNED_METHODS) + BASELINE_METHODS
SEMANTIC_METHODS = {"semantic", "combined", "logistic"}
UNAVAILABLE_SEMANTIC = "The optional semantic backend is unavailable; install requirements-semantic.txt."


class PairMethodModels:
    """Learned benchmark models fitted on training rows only."""

    def __init__(self) -> None:
        self.models: dict[str, Any] = {}
        self.summaries: dict[str, dict] = {}
        self.unavailable: dict[str, str] = {}

    def fit(self, train: list[dict], *, seed: int, semantic_available: bool) -> None:
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler

        labels = np.asarray([int(row["label"]) for row in train], dtype=int)
        for method, features in LEARNED_METHODS.items():
            if "semantic" in features and not semantic_available:
                self.unavailable[method] = UNAVAILABLE_SEMANTIC
                continue
            if len(np.unique(labels)) < 2:
                self.unavailable[method] = "Training rows contain a single class."
                continue
            matrix = _matrix(train, features)
            model = Pipeline(
                [
                    ("scale", StandardScaler()),
                    (
                        "logistic",
                        LogisticRegression(C=1.0, solver="lbfgs", max_iter=1000, random_state=seed),
                    ),
                ]
            )
            model.fit(matrix, labels)
            scaler = model.named_steps["scale"]
            logistic = model.named_steps["logistic"]
            self.models[method] = model
            self.summaries[method] = {
                "estimator": "StandardScaler + LogisticRegression(C=1.0, lbfgs)",
                "featureOrder": list(features),
                "scalerMean": [float(value) for value in scaler.mean_],
                "scalerScale": [float(value) for value in scaler.scale_],
                "coefficients": [float(value) for value in logistic.coef_[0]],
                "intercept": float(logistic.intercept_[0]),
                "trainRows": int(len(labels)),
                "trainPositiveRate": float(labels.mean()),
                "fittedOn": "TRAIN rows only",
            }

    def probabilities(self, method: str, rows: list[dict]) -> list[float] | None:
        model = self.models.get(method)
        if model is None:
            return None
        if not rows:
            return []
        values = model.predict_proba(_matrix(rows, LEARNED_METHODS[method]))[:, 1]
        return [float(value) for value in values]


def _matrix(rows: list[dict], features: list[str]) -> np.ndarray:
    matrix = np.asarray(
        [[float(row["features"][name]) for name in features] for row in rows],
        dtype=float,
    )
    if not np.isfinite(matrix).all():
        raise ValueError("benchmark features must be finite")
    return matrix


def method_scores(
    rows: list[dict],
    method: str,
    *,
    prevalence: float,
    seed: int,
    models: PairMethodModels,
) -> tuple[list[float] | None, list[float] | None]:
    """Return ``(ranking scores in [0, 1], probabilities or None)``."""
    semantic_ready = all(row["semanticAvailable"] for row in rows)
    if method in SEMANTIC_METHODS and not semantic_ready:
        return None, None
    if method == "lexical":
        return [float(row["features"]["lexical"]) for row in rows], None
    if method == "semantic":
        return [float(row["features"]["semantic"]) for row in rows], None
    if method == "combined":
        return [
            COMBINED_WEIGHTS["lexical"] * float(row["features"]["lexical"])
            + COMBINED_WEIGHTS["semantic"] * float(row["features"]["semantic"])
            for row in rows
        ], None
    if method in LEARNED_METHODS:
        probabilities = models.probabilities(method, rows)
        return probabilities, probabilities
    baseline = baseline_scores(rows, method=method, prevalence=prevalence, seed=seed)
    return [score / 100.0 for score in baseline.scores], None


def _score_semantics(method: str) -> str:
    if method == "prevalence":
        return "CONSTANT_PREVALENCE_BASELINE"
    if method == "random":
        return "DETERMINISTIC_RANDOM_BASELINE"
    if method in LEARNED_METHODS:
        return "IN_DISTRIBUTION_LOGISTIC_PROBABILITY_OF_BENCHMARK_LABEL"
    return "SIMILARITY_NOT_PROBABILITY"


def _subgroups(
    rows: list[dict],
    scores: list[float],
    probabilities: list[float] | None,
    fields: tuple[str, ...],
) -> dict | None:
    present = tuple(
        field
        for field in fields
        if any(row.get(field) not in (None, "") for row in rows)
        and len({str(row.get(field)) for row in rows}) > 1
    )
    if not present:
        return None
    return subgroup_report(
        rows,
        scores,
        probabilities=probabilities,
        budgets=BENCHMARK_BUDGETS,
        group_fields=present,
    )


def evaluate_method(
    method: str,
    validation: list[dict],
    tests: dict[str, list[dict]],
    *,
    prevalence: float,
    seed: int,
    bootstrap_iterations: int,
    models: PairMethodModels,
    subgroup_fields: Iterable[str] = (),
    category_field: str | None = None,
) -> dict:
    if method in models.unavailable:
        return {"status": "UNAVAILABLE", "reason": models.unavailable[method]}
    validation_scores, validation_probabilities = method_scores(
        validation, method, prevalence=prevalence, seed=seed, models=models
    )
    test_scores = {
        name: method_scores(rows, method, prevalence=prevalence, seed=seed, models=models)
        for name, rows in tests.items()
    }
    if validation_scores is None or any(scores is None for scores, _ in test_scores.values()):
        return {"status": "UNAVAILABLE", "reason": UNAVAILABLE_SEMANTIC}
    validation_labels = [int(row["label"]) for row in validation]
    threshold, validation_f1 = select_threshold(validation_labels, validation_scores, steps=100)
    fields = tuple(subgroup_fields)
    results: dict[str, dict] = {}
    for name, rows in tests.items():
        scores, probabilities = test_scores[name]
        result = {
            "thresholdMetrics": threshold_metrics(
                [int(row["label"]) for row in rows], scores, threshold
            ),
            "ranking": evaluate_scores(
                rows,
                scores,
                probabilities=probabilities,
                budgets=BENCHMARK_BUDGETS,
                bootstrap_iterations=bootstrap_iterations,
                seed=seed,
            ),
        }
        subgroups = _subgroups(rows, scores, probabilities, fields) if fields else None
        if subgroups is not None:
            result["subgroups"] = subgroups
        if category_field:
            result["acceptanceByCategory"] = acceptance_by_category(
                rows, scores, threshold, category_field
            )
        results[name] = result
    output = {
        "status": "EVALUATED",
        "scoreSemantics": _score_semantics(method),
        "thresholdSource": "VALIDATION_F1_GRID_0.01_TIE_CLOSEST_TO_0.5",
        "validation": {
            "selectedThreshold": threshold,
            "f1AtSelectedThreshold": validation_f1,
            "thresholdMetrics": threshold_metrics(validation_labels, validation_scores, threshold),
            "ranking": evaluate_scores(
                validation,
                validation_scores,
                probabilities=validation_probabilities,
                budgets=BENCHMARK_BUDGETS,
            ),
        },
        "tests": results,
    }
    if method in models.summaries:
        output["model"] = models.summaries[method]
    return output


def acceptance_by_category(
    rows: list[dict], scores: list[float], threshold: float, field: str
) -> dict[str, dict]:
    """P(score >= validation threshold | category): exposes lexically similar hard negatives."""
    counts: dict[str, int] = {}
    accepted: dict[str, int] = {}
    for row, score in zip(rows, scores):
        category = str(row.get(field, "unknown/notCollected"))
        counts[category] = counts.get(category, 0) + 1
        accepted[category] = accepted.get(category, 0) + int(score >= threshold)
    return {
        category: {
            "rows": counts[category],
            "acceptedAtValidationThreshold": accepted[category],
            "acceptanceRate": accepted[category] / counts[category],
        }
        for category in sorted(counts)
    }


def evaluate_methods(
    train: list[dict],
    validation: list[dict],
    tests: dict[str, list[dict]],
    *,
    seed: int,
    bootstrap_iterations: int,
    subgroup_fields: Iterable[str] = (),
    primary_test: str | None = None,
    category_field: str | None = None,
) -> dict[str, dict]:
    if not train or not validation or not tests or any(not rows for rows in tests.values()):
        raise ValueError("benchmarks require non-empty train, validation and test rows")
    prevalence = sum(int(row["label"]) for row in train) / len(train)
    semantic_available = all(row["semanticAvailable"] for row in train + validation)
    models = PairMethodModels()
    models.fit(train, seed=seed, semantic_available=semantic_available)
    fields = tuple(field for field in subgroup_fields if field in SUBGROUP_FIELDS)
    methods = {
        method: evaluate_method(
            method,
            validation,
            tests,
            prevalence=prevalence,
            seed=seed,
            bootstrap_iterations=bootstrap_iterations,
            models=models,
            subgroup_fields=fields,
            category_field=category_field,
        )
        for method in METHODS
    }
    primary = primary_test or next(iter(tests))
    for values in methods.values():
        if values["status"] == "EVALUATED":
            values["test"] = values["tests"][primary]
    return methods


def _format(value: float | None) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "n/a"
    return f"{value:.4f}"


def results_table(methods: dict[str, dict], test_name: str) -> str:
    lines = [
        "| Method | Average precision | ROC AUC | Precision at top 5% | Recall at top 5% | Brier |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for method, values in methods.items():
        if values["status"] != "EVALUATED":
            lines.append(f"| {method} | unavailable | n/a | n/a | n/a | n/a |")
            continue
        ranking = values["tests"][test_name]["ranking"]
        budget = next(item for item in ranking["budgets"] if item["budget"] == 0.05)
        lines.append(
            "| {method} | {ap} | {auc} | {precision} | {recall} | {brier} |".format(
                method=method,
                ap=_format(ranking["averagePrecision"]),
                auc=_format(ranking["rocAuc"]),
                precision=_format(budget["precision"]),
                recall=_format(budget["recall"]),
                brier=_format(ranking["calibration"].get("brier")),
            )
        )
    return "\n".join(lines)


def write_benchmark_bundle(
    out_dir: Path,
    *,
    report: dict,
    split_manifest: dict,
    manifest: ResearchManifest,
    model_card: str,
    track: bool,
    run_name: str,
    params: dict,
    tags: dict,
) -> dict:
    """Write the aggregate-only bundle, verify it, and optionally log a local MLflow run."""
    ensure_kaggle_allowed(manifest)
    write_json(out_dir / "metrics.json", report)
    write_json(out_dir / "split.json", split_manifest)
    write_manifest(out_dir / "research-manifest.json", manifest)
    (out_dir / "MODEL_CARD.md").write_text(model_card, encoding="utf-8")
    write_environment(out_dir / "environment.json")
    write_environment_lock(out_dir / "environment-lock.txt")
    for name in ("requirements.txt", "requirements-research.txt"):
        shutil.copy2(AI_ROOT / name, out_dir / name)
    artifacts = {
        "metrics.json": "metrics",
        "split.json": "split",
        "research-manifest.json": "provenance",
        "MODEL_CARD.md": "model_card",
        "environment.json": "environment",
        "environment-lock.txt": "requirements",
        "requirements.txt": "requirements",
        "requirements-research.txt": "requirements",
    }
    bundle = finalize_bundle(out_dir, artifacts)
    assert verify_bundle(out_dir) == bundle

    tracking_path = None
    if track:
        with tracked_run(run_name, params=params, tags=tags) as run_id:
            log_metrics({"methods": report.get("methods", {}), "coverage": report.get("coverage", {})})
            log_bundle(out_dir)
        tracking_path = out_dir.parent / f"{out_dir.name}.tracking.json"
        write_json(tracking_path, {"runId": run_id, "bundleSha256": bundle["sha256"]})
    return {"bundle": bundle, "trackingFile": str(tracking_path) if tracking_path else None}


def prepare_out_dir(out_dir: Path) -> None:
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SystemExit(f"output directory must be empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
