"""Run benchmark-only external pair evaluation without production fusion training."""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings
from .adapters.paws import (
    PAWS_DATASET,
    PAWS_EXPECTED_SHA256,
    benchmark_rows,
    download_paws,
    lexical_scores,
    load_paws,
    semantic_scores,
)
from .metrics import evaluate_scores, select_threshold, threshold_metrics
from .provenance import build_manifest, ensure_kaggle_allowed, write_manifest
from .scoring import baseline_scores, coverage_report
from .splits import official_split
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
FEATURE_ORDER = ["lexical", "semantic"]
BENCHMARK_BUDGETS = ((0.01, "fraction"), (0.05, "fraction"), (0.10, "fraction"), (100, "cases"))
COMBINED_WEIGHTS = {"lexical": 0.5, "semantic": 0.5}
WARNING = (
    "PAWS measures paraphrase identification, not exam misconduct, AI use, or proctoring "
    "validity. Ranking budgets are evaluation analogues, not measured reviewer workload."
)


def _scores(rows: list[dict], method: str, *, prevalence: float, seed: int) -> list[float] | None:
    if method == "lexical":
        return [float(row["features"]["lexical"]) for row in rows]
    if method == "semantic":
        if not all(row["semanticAvailable"] for row in rows):
            return None
        return [float(row["features"]["semantic"]) for row in rows]
    if method == "combined":
        if not all(row["semanticAvailable"] for row in rows):
            return None
        return [
            COMBINED_WEIGHTS["lexical"] * float(row["features"]["lexical"])
            + COMBINED_WEIGHTS["semantic"] * float(row["features"]["semantic"])
            for row in rows
        ]
    baseline = baseline_scores(rows, method=method, prevalence=prevalence, seed=seed)
    return [score / 100.0 for score in baseline.scores]


def _evaluate_method(
    method: str,
    train: list[dict],
    validation: list[dict],
    test: list[dict],
    *,
    prevalence: float,
    seed: int,
    bootstrap_iterations: int,
) -> dict:
    validation_scores = _scores(validation, method, prevalence=prevalence, seed=seed)
    test_scores = _scores(test, method, prevalence=prevalence, seed=seed)
    if validation_scores is None or test_scores is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "The optional semantic backend is unavailable; install requirements-semantic.txt.",
        }
    threshold, validation_f1 = select_threshold(
        [row["label"] for row in validation], validation_scores, steps=100
    )
    validation_report = evaluate_scores(
        validation,
        validation_scores,
        budgets=BENCHMARK_BUDGETS,
    )
    test_report = evaluate_scores(
        test,
        test_scores,
        budgets=BENCHMARK_BUDGETS,
        bootstrap_iterations=bootstrap_iterations,
        seed=seed,
    )
    return {
        "status": "EVALUATED",
        "scoreSemantics": (
            "CONSTANT_PREVALENCE_BASELINE"
            if method == "prevalence"
            else "DETERMINISTIC_RANDOM_BASELINE"
            if method == "random"
            else "SIMILARITY_NOT_PROBABILITY"
        ),
        "thresholdSource": "VALIDATION_F1_GRID_0.01_TIE_CLOSEST_TO_0.5",
        "validation": {
            "selectedThreshold": threshold,
            "f1AtSelectedThreshold": validation_f1,
            "thresholdMetrics": threshold_metrics(
                [row["label"] for row in validation], validation_scores, threshold
            ),
            "ranking": validation_report,
        },
        "test": {
            "thresholdMetrics": threshold_metrics(
                [row["label"] for row in test], test_scores, threshold
            ),
            "ranking": test_report,
        },
    }


def _model_card(report: dict) -> str:
    rows = []
    for method, values in report["methods"].items():
        if values["status"] != "EVALUATED":
            rows.append(f"| {method} | unavailable | n/a | n/a |")
            continue
        ranking = values["test"]["ranking"]
        budget = next(item for item in ranking["budgets"] if item["budget"] == 0.01)
        rows.append(
            f"| {method} | {ranking['averagePrecision']:.4f} | {ranking['rocAuc']:.4f} | {budget['precision']:.4f} |"
        )
    files = "\n".join(
        f"- {split}: `{values['file']}` SHA-256 `{values['sha256']}`"
        for split, values in report["dataset"]["files"].items()
    )
    return f"""# PAWS paraphrase benchmark

## Intended use

Public CC0 paraphrase-identification research only. This bundle contains aggregate metrics,
exact split membership hashes, provenance, and environment pins. It contains no trained exam
misconduct model and no raw sentence text.

## Source files

{files}

Dataset version: `{report['dataset']['datasetVersion']}`

## Official test results

| Method | Average precision | ROC AUC | Precision at top 1% |
| --- | --- | --- | --- |
{chr(10).join(rows)}

Thresholds were selected on the official validation split using a predeclared 0.01 grid and
never on test rows. Lexical IDF was fit on unique official-training sentences only. Semantic
scores use the configured pretrained model without fitting on PAWS. The combined method is a
fixed 50/50 mean, not the production exam fusion policy.

## Limits

{WARNING}

Conflicting duplicate labels, short sentences, and any cross-split sentence groups are excluded and
counted in `metrics.json`. Scores are similarities or baselines, not probabilities of misconduct.
"""


def run_paws_benchmark(
    data_dir: Path,
    out_dir: Path,
    *,
    seed: int = 7,
    bootstrap_iterations: int = 200,
    track: bool = False,
    require_semantic: bool = False,
    download: bool = False,
) -> dict:
    if download:
        download_paws(data_dir)
    dataset = load_paws(data_dir, expected_hashes=PAWS_EXPECTED_SHA256)
    if not dataset.pairs:
        raise SystemExit("PAWS has no scorable pairs after leakage and label-conflict checks")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise SystemExit(f"output directory must be empty: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    train_pairs = [pair for pair in dataset.pairs if pair.split == "TRAIN"]
    lexical, lexical_backend = lexical_scores(dataset.pairs, train_pairs)
    semantic, semantic_state = semantic_scores(dataset.pairs)
    if require_semantic and semantic is None:
        raise SystemExit("semantic scoring is required but unavailable; install requirements-semantic.txt")
    rows = benchmark_rows(dataset.pairs, lexical, semantic)
    split = official_split(rows, group_fields=["sourceGroupId"], split_field="split")
    if split.external:
        raise SystemExit("PAWS official benchmark unexpectedly contains EXTERNAL rows")

    prevalence = sum(row["label"] for row in split.train) / len(split.train)
    methods = {
        method: _evaluate_method(
            method,
            split.train,
            split.validation,
            split.test,
            prevalence=prevalence,
            seed=seed,
            bootstrap_iterations=bootstrap_iterations,
        )
        for method in ("lexical", "semantic", "combined", "prevalence", "random")
    }
    report = {
        "schemaVersion": "1.0",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset.provenance,
        "split": {
            "splitBy": "official",
            "groupFields": ["sourceGroupId"],
            "sha256": split.manifest["sha256"],
            "trainRows": len(split.train),
            "validationRows": len(split.validation),
            "testRows": len(split.test),
            "externalRows": len(split.external),
        },
        "audit": dataset.audit,
        "coverage": coverage_report(rows),
        "semantic": {
            "state": semantic_state,
            "model": settings.semantic_model,
            "required": require_semantic,
        },
        "config": {
            "seed": seed,
            "featureOrder": FEATURE_ORDER,
            "lexicalBackend": lexical_backend,
            "lexicalReference": "unique official-training sentences",
            "combinedWeights": COMBINED_WEIGHTS,
            "thresholdGridSteps": 100,
            "thresholdTieBreak": "closest to 0.5, then higher threshold",
            "rankingBudgets": [{"budget": budget, "unit": unit} for budget, unit in BENCHMARK_BUDGETS],
            "bootstrapIterations": bootstrap_iterations,
            "scoreCaps": {},
        },
        "methods": methods,
        "warning": WARNING,
    }
    manifest_rows = rows + [
        {
            "unitId": f"paws-excluded:{item['sourceId']}:{item['pairSha256'][:20]}",
            "kind": "PAIR",
            "split": item["split"],
            "label": item["label"],
            "scorable": False,
            "exclusionReason": item["reason"],
        }
        for item in dataset.excluded
    ]
    manifest = build_manifest(
        dataset_id=dataset.provenance["datasetId"],
        intended_use="PUBLIC_BENCHMARK",
        source=PAWS_DATASET,
        license=dataset.provenance["license"],
        dataset_version=dataset.provenance["datasetVersion"],
        rows=manifest_rows,
        feature_order=FEATURE_ORDER,
        code_commit=None,
        config=report["config"],
        split_manifest=split.manifest,
        group_fields=["sourceGroupId"],
        semantic_backend=semantic_state,
        semantic_model=settings.semantic_model,
        score_caps={},
        warning=WARNING,
    )
    ensure_kaggle_allowed(manifest)
    write_json(out_dir / "metrics.json", report)
    write_json(out_dir / "split.json", split.manifest)
    write_manifest(out_dir / "research-manifest.json", manifest)
    (out_dir / "MODEL_CARD.md").write_text(_model_card(report), encoding="utf-8")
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
        with tracked_run(
            "paws-official",
            params={
                "seed": seed,
                "datasetId": manifest.datasetId,
                "datasetVersion": manifest.datasetVersion,
                "splitSha256": split.manifest["sha256"],
                "rankingBudgets": json.dumps(report["config"]["rankingBudgets"], sort_keys=True),
                "combinedWeights": json.dumps(COMBINED_WEIGHTS, sort_keys=True),
            },
            tags={"intendedUse": "PUBLIC_BENCHMARK", "dataset": PAWS_DATASET},
        ) as run_id:
            log_metrics({"methods": methods, "coverage": report["coverage"]})
            log_bundle(out_dir)
        tracking_path = out_dir.parent / f"{out_dir.name}.tracking.json"
        write_json(tracking_path, {"runId": run_id, "bundleSha256": bundle["sha256"]})

    return {
        "outDir": str(out_dir),
        "datasetVersion": manifest.datasetVersion,
        "bundleSha256": bundle["sha256"],
        "semanticState": semantic_state,
        "trackingFile": str(tracking_path) if tracking_path else None,
        "methods": methods,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a benchmark-only external pair evaluation")
    parser.add_argument("--dataset", choices=["paws", "semeval-sag"], default="paws")
    parser.add_argument("--split", choices=["official"], default="official")
    parser.add_argument("--data-dir", type=Path, default=Path("build/datasets/paws"))
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--track", action="store_true")
    parser.add_argument("--require-semantic", action="store_true")
    parser.add_argument("--bootstrap-iterations", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    if args.dataset == "semeval-sag":
        raise SystemExit("SemEval SAG is blocked pending explicit DbCL-1.0 licence review")
    if args.bootstrap_iterations < 0:
        raise SystemExit("bootstrap iterations must be non-negative")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out or Path("research/reports") / f"paws-{stamp}"
    result = run_paws_benchmark(
        args.data_dir,
        out_dir,
        seed=args.seed,
        bootstrap_iterations=args.bootstrap_iterations,
        track=args.track,
        require_semantic=args.require_semantic,
        download=args.download,
    )
    summary = {
        "dataset": "paws",
        "datasetVersion": result["datasetVersion"],
        "outDir": result["outDir"],
        "bundleSha256": result["bundleSha256"],
        "semanticState": result["semanticState"],
        "trackingFile": result["trackingFile"],
        "testAveragePrecision": {
            method: values["test"]["ranking"]["averagePrecision"]
            for method, values in result["methods"].items()
            if values["status"] == "EVALUATED"
        },
    }
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
