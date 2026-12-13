"""Compare rule fusion, learned logistic fusion and simple baselines on held-out synthetic cohorts.

    python -m app.training.export --out data
    python -m app.research.synthetic_compare --data data --out reports/synthetic-compare

Every method is scored **post-cap** (the same caps production applies), on the same cohort-held-out
test split the production trainer uses. Logistic fusion is fitted on training cohorts only; nothing
is tuned on test cohorts. Budgets are realistic per-exam review budgets (top k per cohort) plus the
production minimum-priority policy, so the comparison answers "what would a reviewer see" rather
than "which score has the best global AUC".

Synthetic cohorts only show that the wiring works and how methods differ under the simulator's
assumptions. They support no claim about real exams (see docs/RESEARCH_PROTOCOL.md).
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ..config import settings
from ..features.fusion import INCIDENT_FEATURE_ORDER, PAIR_FEATURE_ORDER
from ..training.train import _load_rows, _split_by_cohort
from .fairness import subgroup_report
from .metrics import evaluate_scores
from .pair_benchmark import prepare_out_dir, write_benchmark_bundle
from .provenance import sha256_value
from .schema import ResearchManifest
from .scoring import apply_review_policy, baseline_scores, score_incident_rows, score_pair_rows

PER_COHORT_BUDGETS = (3, 5, 10)
GLOBAL_BUDGETS = ((0.05, "fraction"), (0.10, "fraction"), (0.20, "fraction"))
METHODS = {
    "pair": ("rules", "logistic", "lexical", "random", "prevalence"),
    "incident": ("rules", "logistic", "prohibited", "random", "prevalence"),
}
SUBGROUP_FIELDS = ("questionType",)


def fit_logistic(rows: list[dict], order: list[str], seed: int):
    """Same estimator as production training (``app.training.train``), fitted on ``rows`` only."""
    x = np.asarray([[float(row["features"].get(name, 0.0)) for name in order] for row in rows])
    y = np.asarray([int(row["label"]) for row in rows])
    if y.min() == y.max():
        raise ValueError("training cohorts contain a single class")
    estimator = make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=4000, class_weight="balanced", random_state=seed),
    )
    return CalibratedClassifierCV(estimator, method="sigmoid", cv=3, ensemble=False).fit(x, y)


def _single_feature(rows: list[dict], feature: str) -> list[float]:
    return [round(min(100.0, max(0.0, float(row["features"].get(feature, 0.0)) * 100.0)), 2) for row in rows]


def method_scores(kind: str, method: str, rows: list[dict], *, model, prevalence: float, seed: int):
    """Post-cap priority scores (and probabilities when the method produces them)."""
    order = PAIR_FEATURE_ORDER if kind == "pair" else INCIDENT_FEATURE_ORDER
    scorer = score_pair_rows if kind == "pair" else score_incident_rows
    if method == "rules":
        result = scorer(rows, mode="rules")
    elif method == "logistic":
        result = scorer(rows, mode="learned", model=model, feature_order=order)
    elif method in {"random", "prevalence"}:
        result = baseline_scores(rows, method=method, prevalence=prevalence, seed=seed)
    elif kind == "pair" and method == "lexical":
        result = score_pair_rows(rows, mode="lexical")
    elif kind == "incident" and method == "prohibited":
        return _single_feature(rows, "prohibited"), None
    else:
        raise ValueError(f"unknown {kind} method: {method}")
    return result.scores, result.probabilities


def per_cohort_budget(rows: list[dict], scores: list[float], ks=PER_COHORT_BUDGETS) -> list[dict]:
    """Review the top k units of every cohort (ties broken by unit id, as production does)."""
    by_cohort: dict[str, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        by_cohort[str(row["cohort"])].append(index)
    positives = sum(int(row["label"]) for row in rows)
    output = []
    for k in ks:
        reviewed = true_positives = 0
        cohorts_with_miss = 0
        for indices in by_cohort.values():
            ordered = sorted(indices, key=lambda i: (-scores[i], str(rows[i]["unitId"])))
            top = ordered[:k]
            found = sum(int(rows[i]["label"]) for i in top)
            reviewed += len(top)
            true_positives += found
            cohort_positives = sum(int(rows[i]["label"]) for i in indices)
            cohorts_with_miss += int(found < min(cohort_positives, k))
        output.append(
            {
                "kPerCohort": k,
                "cohorts": len(by_cohort),
                "reviewed": reviewed,
                "truePositives": true_positives,
                "falseAlarms": reviewed - true_positives,
                "falseAlarmsPerCohort": (reviewed - true_positives) / len(by_cohort),
                "precision": true_positives / reviewed if reviewed else None,
                "recall": true_positives / positives if positives else None,
                "missedPositives": positives - true_positives,
                "cohortsBelowAttainableRecall": cohorts_with_miss,
            }
        )
    return output


def policy_workload(rows: list[dict], scores: list[float], min_priority: float) -> dict:
    """Production review policy (minimum priority, no cap on findings) applied per cohort."""
    policy = apply_review_policy(rows, scores, min_priority=min_priority)
    selected = [i for i, chosen in enumerate(policy["selectable"]) if chosen]
    cohorts = len({row["cohort"] for row in rows})
    true_positives = sum(int(rows[i]["label"]) for i in selected)
    positives = sum(int(row["label"]) for row in rows)
    return {
        "minPriority": min_priority,
        "findings": len(selected),
        "findingsPerCohort": len(selected) / cohorts if cohorts else None,
        "falseAlarmsPerCohort": (len(selected) - true_positives) / cohorts if cohorts else None,
        "precision": true_positives / len(selected) if selected else None,
        "recall": true_positives / positives if positives else None,
    }


def compare_kind(
    kind: str, rows: list[dict], *, seed: int, bootstrap_iterations: int, min_priority: float
) -> tuple[dict, dict]:
    rows = [row for row in rows if row.get("scorable", True)]
    train, validation, test = _split_by_cohort(rows, seed)
    order = PAIR_FEATURE_ORDER if kind == "pair" else INCIDENT_FEATURE_ORDER
    model = fit_logistic(train, order, seed)
    prevalence = sum(int(row["label"]) for row in train) / len(train)
    fields = tuple(field for field in SUBGROUP_FIELDS if len({row.get(field) for row in test}) > 1)
    methods = {}
    for method in METHODS[kind]:
        scores, probabilities = method_scores(
            kind, method, test, model=model, prevalence=prevalence, seed=seed
        )
        entry = {
            "ranking": evaluate_scores(
                test,
                scores,
                probabilities=probabilities,
                budgets=GLOBAL_BUDGETS,
                bootstrap_iterations=bootstrap_iterations,
                seed=seed,
            ),
            "perCohortBudget": per_cohort_budget(test, scores),
            "productionPolicy": policy_workload(test, scores, min_priority),
        }
        if fields:
            entry["subgroups"] = subgroup_report(
                test, scores, probabilities=probabilities, budgets=GLOBAL_BUDGETS, group_fields=fields
            )
        if method == "logistic":
            entry["scoreSemantics"] = "post-cap priority = calibrated probability x 100, then policy caps"
        methods[method] = entry
    split = {
        "kind": kind,
        "splitBy": "cohort",
        "seed": seed,
        "trainCohorts": sorted({row["cohort"] for row in train}),
        "validationCohorts": sorted({row["cohort"] for row in validation}),
        "testCohorts": sorted({row["cohort"] for row in test}),
        "rowCounts": {"train": len(train), "validation": len(validation), "test": len(test)},
    }
    split["sha256"] = sha256_value(split)
    return methods, split


def results_table(kind: str, methods: dict, k: int = 5) -> str:
    lines = [
        f"### {kind}",
        "",
        f"| Method | AP | ROC AUC | Recall @ {k}/cohort | False alarms / cohort @ {k} | Findings / cohort at min priority | Policy precision |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]

    def fmt(value):
        return "n/a" if value is None else f"{value:.3f}"

    for method, values in methods.items():
        budget = next(item for item in values["perCohortBudget"] if item["kPerCohort"] == k)
        policy = values["productionPolicy"]
        lines.append(
            f"| {method} | {fmt(values['ranking']['averagePrecision'])} | {fmt(values['ranking']['rocAuc'])} "
            f"| {fmt(budget['recall'])} | {fmt(budget['falseAlarmsPerCohort'])} "
            f"| {fmt(policy['findingsPerCohort'])} | {fmt(policy['precision'])} |"
        )
    return "\n".join(lines)


def run(data_dir: Path, out_dir: Path, *, seed: int, bootstrap_iterations: int, track: bool) -> dict:
    manifest = ResearchManifest.model_validate(
        json.loads((data_dir / "research-manifest.json").read_text(encoding="utf-8"))
    )
    if manifest.source != "examguard-simulator":
        raise SystemExit("synthetic_compare runs on simulator exports only")
    prepare_out_dir(out_dir)
    report = {"schemaVersion": "1.0", "study": "synthetic-fusion-comparison", "methods": {}}
    splits = {}
    minimums = {"pair": settings.min_pair_priority, "incident": settings.min_incident_priority}
    for kind, file in (("pair", "pairs.jsonl"), ("incident", "incidents.jsonl")):
        methods, split = compare_kind(
            kind,
            _load_rows(data_dir / file),
            seed=seed,
            bootstrap_iterations=bootstrap_iterations,
            min_priority=minimums[kind],
        )
        report["methods"][kind] = methods
        splits[kind] = split
    report["claim"] = (
        "Simulator cohorts only: shows relative behaviour of the methods under the simulator's "
        "assumptions. Not evidence of real-world accuracy."
    )
    tables = "\n\n".join(results_table(kind, report["methods"][kind]) for kind in ("pair", "incident"))
    card = (
        "# Synthetic fusion comparison\n\n"
        "Held-out simulator cohorts; every score is post-cap. Logistic fusion fitted on training "
        "cohorts only. Simulator results are not evidence of real-world accuracy.\n\n" + tables + "\n"
    )
    result = write_benchmark_bundle(
        out_dir,
        report=report,
        split_manifest=splits,
        manifest=manifest,
        model_card=card,
        track=track,
        run_name="synthetic-fusion-comparison",
        params={"seed": seed, "bootstrapIterations": bootstrap_iterations},
        tags={"study": "synthetic-compare", "datasetVersion": manifest.datasetVersion},
    )
    print(tables)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--bootstrap-iterations", type=int, default=500)
    parser.add_argument("--track", action="store_true")
    args = parser.parse_args()
    run(args.data, args.out, seed=args.seed, bootstrap_iterations=args.bootstrap_iterations, track=args.track)


if __name__ == "__main__":
    main()
