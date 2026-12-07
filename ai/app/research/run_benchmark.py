"""Run benchmark-only external pair evaluation without production fusion training."""

from __future__ import annotations

import argparse
import json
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
from .adapters.pawsx import (
    PAWSX_ATTRIBUTION,
    PAWSX_LANGUAGES,
    PAWSX_LICENSE,
    PAWSX_SOURCE,
    download_pawsx,
    load_pawsx,
    train_sample,
)
from .adapters.semeval import (
    SEMEVAL_DATASET,
    SEMEVAL_EXPECTED_SHA256,
    TEST_SPLITS,
    load_semeval,
    reference_rows,
)
from .pair_benchmark import (
    BENCHMARK_BUDGETS,
    COMBINED_WEIGHTS,
    LEARNED_METHODS,
    evaluate_methods,
    prepare_out_dir,
    results_table,
    write_benchmark_bundle,
)
from .provenance import build_manifest, sha256_value
from .scoring import coverage_report
from .splits import official_split

FEATURE_ORDER = ["lexical", "semantic"]
WARNING = (
    "PAWS measures paraphrase identification, not exam misconduct, AI use, or proctoring "
    "validity. Ranking budgets are evaluation analogues, not measured reviewer workload."
)
SEMEVAL_WARNING = (
    "SemEval-2013 Task 7 measures agreement between student and reference answers. It is not "
    "copying, collusion, misconduct, or AI-use data. Results describe whether similarity tracks "
    "meaning on real short answers, including contradictory hard negatives."
)
PAWSX_WARNING = (
    "PAWS-X measures cross-lingual paraphrase identification on translated Wikipedia sentences. "
    "It is not exam data. Per-language differences describe feature behaviour, not student groups."
)


def _config(seed: int, bootstrap_iterations: int, lexical_backend: str, reference: str) -> dict:
    return {
        "seed": seed,
        "featureOrder": FEATURE_ORDER,
        "lexicalBackend": lexical_backend,
        "lexicalReference": reference,
        "combinedWeights": COMBINED_WEIGHTS,
        "learnedMethods": LEARNED_METHODS,
        "thresholdGridSteps": 100,
        "thresholdTieBreak": "closest to 0.5, then higher threshold",
        "rankingBudgets": [{"budget": budget, "unit": unit} for budget, unit in BENCHMARK_BUDGETS],
        "bootstrapIterations": bootstrap_iterations,
        "scoreCaps": {},
    }


def _semantic_block(state: str, required: bool) -> dict:
    return {"state": state, "model": settings.semantic_model, "required": required}


def _tracking_params(seed: int, manifest, split_sha: str, report: dict) -> dict:
    return {
        "seed": seed,
        "datasetId": manifest.datasetId,
        "datasetVersion": manifest.datasetVersion,
        "splitSha256": split_sha,
        "rankingBudgets": json.dumps(report["config"]["rankingBudgets"], sort_keys=True),
        "combinedWeights": json.dumps(COMBINED_WEIGHTS, sort_keys=True),
        "semanticModel": settings.semantic_model,
    }


def _paws_model_card(report: dict) -> str:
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
Semantic model: `{report['semantic']['model']}` (state `{report['semantic']['state']}`)

## Official test results

{results_table(report['methods'], 'TEST')}

Thresholds were selected on the official validation split using a predeclared 0.01 grid and
never on test rows. Lexical IDF was fit on unique official-training sentences only. Semantic
scores use the configured pretrained model without fitting on PAWS. The combined method is a
fixed 50/50 mean. The logistic methods are fitted on official training rows only and are the
learned-fusion comparison; neither is the production exam fusion policy.

## Limits

{WARNING}

Conflicting duplicate labels, short sentences, and any cross-split sentence groups are excluded and
counted in `metrics.json`. Scores are similarities or benchmark-label probabilities, not
probabilities of misconduct.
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
    prepare_out_dir(out_dir)

    train_pairs = [pair for pair in dataset.pairs if pair.split == "TRAIN"]
    lexical, lexical_backend = lexical_scores(dataset.pairs, train_pairs)
    semantic, semantic_state = semantic_scores(dataset.pairs)
    if require_semantic and semantic is None:
        raise SystemExit("semantic scoring is required but unavailable; install requirements-semantic.txt")
    rows = benchmark_rows(dataset.pairs, lexical, semantic)
    split = official_split(rows, group_fields=["sourceGroupId"], split_field="split")
    if split.external:
        raise SystemExit("PAWS official benchmark unexpectedly contains EXTERNAL rows")

    methods = evaluate_methods(
        split.train,
        split.validation,
        {"TEST": split.test},
        seed=seed,
        bootstrap_iterations=bootstrap_iterations,
        subgroup_fields=("answerLengthBand",),
    )
    report = {
        "schemaVersion": "1.1",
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
        "semantic": _semantic_block(semantic_state, require_semantic),
        "config": _config(seed, bootstrap_iterations, lexical_backend, "unique official-training sentences"),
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
    written = write_benchmark_bundle(
        out_dir,
        report=report,
        split_manifest=split.manifest,
        manifest=manifest,
        model_card=_paws_model_card(report),
        track=track,
        run_name="paws-official",
        params=_tracking_params(seed, manifest, split.manifest["sha256"], report),
        tags={"intendedUse": "PUBLIC_BENCHMARK", "dataset": PAWS_DATASET},
    )
    return {
        "outDir": str(out_dir),
        "datasetVersion": manifest.datasetVersion,
        "bundleSha256": written["bundle"]["sha256"],
        "semanticState": semantic_state,
        "trackingFile": written["trackingFile"],
        "methods": methods,
    }


def _split_manifest(rows: list[dict], split_names: list[str], rule: str) -> dict:
    membership = {
        name: sorted(row["unitId"] for row in rows if row["split"] == name) for name in split_names
    }
    return {
        "schemaVersion": "1.0",
        "splitBy": rule,
        "rowCounts": {name: len(ids) for name, ids in membership.items()},
        "membershipSha256": {name: sha256_value(ids) for name, ids in membership.items()},
        "sha256": sha256_value(membership),
    }


def _semeval_model_card(report: dict) -> str:
    tables = "\n\n".join(
        f"### {name}\n\n{results_table(report['methods'], name)}" for name in TEST_SPLITS
    )
    files = "\n".join(
        f"- {split}: `{values['file']}` SHA-256 `{values['sha256']}`"
        for split, values in report["dataset"]["files"].items()
    )
    return f"""# SemEval-2013 Task 7 (SciEntsBank) reference-agreement benchmark

## Intended use

Private, benchmark-only evaluation of whether ExamGuard's lexical and semantic similarity
features track the meaning of real student short answers. Positive = the official
`correct` label; every other category is negative. Not misconduct data.

Attribution: {report['dataset']['attribution']}
Licence: {report['dataset']['license']} (Kaggle copy `{SEMEVAL_DATASET}`); not redistributed.

## Source files

{files}

## Splits

- TRAIN / VALIDATION: official training questions, 20% of whole questions held out for
  validation by seeded hash (no question spans both).
- TEST_UNSEEN_ANSWERS: new answers to training questions (official).
- TEST_UNSEEN_QUESTIONS: new questions from training modules (official).
- TEST_UNSEEN_DOMAINS: modules never seen in training (official).

Thresholds come from VALIDATION only; logistic models are fitted on TRAIN only.

## Results

{tables}

`metrics.json` also reports, per label category, how often each method accepts an answer at its
validation threshold. Acceptance of `contradictory` answers is the hard-negative failure mode.

## Limits

{SEMEVAL_WARNING}
"""


def run_semeval_benchmark(
    data_dir: Path,
    out_dir: Path,
    *,
    seed: int = 7,
    bootstrap_iterations: int = 200,
    track: bool = False,
    require_semantic: bool = False,
) -> dict:
    dataset = load_semeval(data_dir, expected_hashes=SEMEVAL_EXPECTED_SHA256, seed=seed)
    prepare_out_dir(out_dir)
    answers = dataset.answers
    train_answers = [answer for answer in answers if answer.split == "TRAIN"]
    lexical, lexical_backend = lexical_scores(answers, train_answers)
    semantic, semantic_state = semantic_scores(answers)
    if require_semantic and semantic is None:
        raise SystemExit("semantic scoring is required but unavailable; install requirements-semantic.txt")
    rows = reference_rows(answers, lexical, semantic)
    by_split = {name: [row for row in rows if row["split"] == name] for name in ("TRAIN", "VALIDATION", *TEST_SPLITS)}
    tests = {name: by_split[name] for name in TEST_SPLITS}
    methods = evaluate_methods(
        by_split["TRAIN"],
        by_split["VALIDATION"],
        tests,
        seed=seed,
        bootstrap_iterations=bootstrap_iterations,
        subgroup_fields=("subject", "answerLengthBand"),
        primary_test="TEST_UNSEEN_DOMAINS",
        category_field="labelCategory",
    )
    hard_negatives = {
        method: {name: result["acceptanceByCategory"] for name, result in values["tests"].items()}
        for method, values in methods.items()
        if values["status"] == "EVALUATED"
    }
    split_manifest = _split_manifest(rows, ["TRAIN", "VALIDATION", *TEST_SPLITS], "official+question-grouped-validation")
    report = {
        "schemaVersion": "1.1",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset.provenance,
        "split": {"sha256": split_manifest["sha256"], "rowCounts": split_manifest["rowCounts"]},
        "audit": dataset.audit,
        "coverage": coverage_report(rows),
        "semantic": _semantic_block(semantic_state, require_semantic),
        "config": _config(seed, bootstrap_iterations, lexical_backend, "official training-split reference and student answers"),
        "methods": methods,
        "hardNegativeAcceptance": hard_negatives,
        "warning": SEMEVAL_WARNING,
    }
    manifest_rows = rows + [
        {
            "unitId": item["unitId"],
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
        source=SEMEVAL_DATASET,
        license=dataset.provenance["license"],
        dataset_version=dataset.provenance["datasetVersion"],
        rows=manifest_rows,
        feature_order=FEATURE_ORDER,
        code_commit=None,
        config=report["config"],
        split_manifest=split_manifest,
        group_fields=["cohort"],
        semantic_backend=semantic_state,
        semantic_model=settings.semantic_model,
        score_caps={},
        warning=SEMEVAL_WARNING,
    )
    written = write_benchmark_bundle(
        out_dir,
        report=report,
        split_manifest=split_manifest,
        manifest=manifest,
        model_card=_semeval_model_card(report),
        track=track,
        run_name="semeval-sag-official",
        params=_tracking_params(seed, manifest, split_manifest["sha256"], report),
        tags={"intendedUse": "PUBLIC_BENCHMARK", "dataset": SEMEVAL_DATASET},
    )
    return {
        "outDir": str(out_dir),
        "datasetVersion": manifest.datasetVersion,
        "bundleSha256": written["bundle"]["sha256"],
        "semanticState": semantic_state,
        "trackingFile": written["trackingFile"],
        "methods": methods,
    }


def _pawsx_model_card(report: dict) -> str:
    per_language = "\n\n".join(
        f"### {language}\n\n{results_table(values['methods'], 'TEST')}"
        for language, values in report["languages"].items()
    )
    return f"""# PAWS-X cross-lingual paraphrase benchmark

## Intended use

Benchmark-only evidence for the "subgroup by language" question: does ExamGuard's lexical and
semantic similarity rank paraphrases equally well across languages? Not exam data.

Attribution: {PAWSX_ATTRIBUTION}
Source: `{PAWSX_SOURCE}`; licence: {PAWSX_LICENSE}.
Semantic model: `{report['semantic']['model']}` (state `{report['semantic']['state']}`).

## Protocol

- Official per-language train/validation/test files, each pinned by SHA-256.
- Lexical IDF per language from that language's training sentences only.
- Logistic baselines fitted on a deterministic {report['config']['trainSample']}-pair training sample per
  language; thresholds from validation only; test scored once.
- The pooled run fits one model across languages and reports a global review queue with a
  language subgroup breakdown (`metrics.json` → `pooled`).

## Per-language official test results

{per_language}

## Pooled (all languages, one global queue)

{results_table(report['pooled']['methods'], 'TEST')}

## Limits

{PAWSX_WARNING} The training split is machine-translated. Character counts used for length bands
are not comparable across scripts.
"""


def run_pawsx_benchmark(
    data_dir: Path,
    out_dir: Path,
    *,
    languages=PAWSX_LANGUAGES,
    seed: int = 7,
    bootstrap_iterations: int = 200,
    track: bool = False,
    require_semantic: bool = False,
    download: bool = False,
    sample_size: int = 10000,
    expected_hashes: dict | None = None,
) -> dict:
    if download:
        download_pawsx(data_dir, languages=languages)
    dataset = load_pawsx(data_dir, languages=languages, expected_hashes=expected_hashes)
    prepare_out_dir(out_dir)
    languages_report = {}
    pooled = {"TRAIN": [], "VALIDATION": [], "TEST": []}
    all_rows: list[dict] = []
    excluded: list[dict] = []
    semantic_state = "unavailable"
    lexical_backend = "empty"
    for language, data in dataset.languages.items():
        train_all = [pair for pair in data.pairs if pair.split == "TRAIN"]
        train = train_sample(train_all, sample_size, seed)
        scored = train + [pair for pair in data.pairs if pair.split != "TRAIN"]
        lexical, lexical_backend = lexical_scores(scored, train_all)
        semantic, semantic_state = semantic_scores(scored)
        if require_semantic and semantic is None:
            raise SystemExit("semantic scoring is required but unavailable; install requirements-semantic.txt")
        rows = benchmark_rows(scored, lexical, semantic, source=PAWSX_SOURCE, license=PAWSX_LICENSE)
        split = official_split(rows, group_fields=["sourceGroupId"], split_field="split")
        methods = evaluate_methods(
            split.train,
            split.validation,
            {"TEST": split.test},
            seed=seed,
            bootstrap_iterations=bootstrap_iterations,
            subgroup_fields=("answerLengthBand",),
        )
        languages_report[language] = {
            "dataset": data.provenance,
            "audit": data.audit,
            "trainRowsAvailable": len(train_all),
            "trainRowsUsed": len(split.train),
            "split": {"sha256": split.manifest["sha256"]},
            "methods": methods,
        }
        pooled["TRAIN"].extend(split.train)
        pooled["VALIDATION"].extend(split.validation)
        pooled["TEST"].extend(split.test)
        all_rows.extend(rows)
        excluded.extend(
            {
                "unitId": f"pawsx-{language}-excluded:{item['sourceId']}:{item['pairSha256'][:20]}",
                "kind": "PAIR",
                "split": item["split"],
                "label": item["label"],
                "scorable": False,
                "exclusionReason": item["reason"],
            }
            for item in data.excluded
        )

    pooled_methods = evaluate_methods(
        pooled["TRAIN"],
        pooled["VALIDATION"],
        {"TEST": pooled["TEST"]},
        seed=seed,
        bootstrap_iterations=bootstrap_iterations,
        subgroup_fields=("language", "answerLengthBand"),
    )
    config = _config(seed, bootstrap_iterations, lexical_backend, "per-language official-training sentences")
    config["trainSample"] = sample_size
    split_manifest = _split_manifest(all_rows, ["TRAIN", "VALIDATION", "TEST"], "official-per-language")
    report = {
        "schemaVersion": "1.1",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset.provenance,
        "split": {"sha256": split_manifest["sha256"], "rowCounts": split_manifest["rowCounts"]},
        "coverage": coverage_report(all_rows),
        "semantic": _semantic_block(semantic_state, require_semantic),
        "config": config,
        "languages": languages_report,
        "pooled": {"methods": pooled_methods},
        "methods": pooled_methods,
        "warning": PAWSX_WARNING,
    }
    manifest = build_manifest(
        dataset_id=dataset.provenance["datasetId"],
        intended_use="PUBLIC_BENCHMARK",
        source=PAWSX_SOURCE,
        license=PAWSX_LICENSE,
        dataset_version=dataset.provenance["datasetVersion"],
        rows=all_rows + excluded,
        feature_order=FEATURE_ORDER,
        code_commit=None,
        config=config,
        split_manifest=split_manifest,
        group_fields=["sourceGroupId"],
        semantic_backend=semantic_state,
        semantic_model=settings.semantic_model,
        score_caps={},
        warning=PAWSX_WARNING,
    )
    written = write_benchmark_bundle(
        out_dir,
        report=report,
        split_manifest=split_manifest,
        manifest=manifest,
        model_card=_pawsx_model_card(report),
        track=track,
        run_name="paws-x-official",
        params=_tracking_params(seed, manifest, split_manifest["sha256"], report),
        tags={"intendedUse": "PUBLIC_BENCHMARK", "dataset": PAWSX_SOURCE},
    )
    return {
        "outDir": str(out_dir),
        "datasetVersion": manifest.datasetVersion,
        "bundleSha256": written["bundle"]["sha256"],
        "semanticState": semantic_state,
        "trackingFile": written["trackingFile"],
        "methods": pooled_methods,
    }


DEFAULT_DATA_DIRS = {
    "paws": Path("build/datasets/paws"),
    "paws-x": Path("build/datasets/paws-x"),
    "semeval-sag": Path("build/datasets/semeval-sag"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a benchmark-only external pair evaluation")
    parser.add_argument("--dataset", choices=sorted(DEFAULT_DATA_DIRS), default="paws")
    parser.add_argument("--split", choices=["official"], default="official")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--track", action="store_true")
    parser.add_argument("--require-semantic", action="store_true")
    parser.add_argument("--bootstrap-iterations", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--languages", default=",".join(PAWSX_LANGUAGES), help="PAWS-X languages")
    parser.add_argument("--train-sample", type=int, default=10000, help="PAWS-X training pairs per language")
    args = parser.parse_args()
    if args.bootstrap_iterations < 0:
        raise SystemExit("bootstrap iterations must be non-negative")
    data_dir = args.data_dir or DEFAULT_DATA_DIRS[args.dataset]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out or Path("research/reports") / f"{args.dataset}-{stamp}"
    common = {
        "seed": args.seed,
        "bootstrap_iterations": args.bootstrap_iterations,
        "track": args.track,
        "require_semantic": args.require_semantic,
    }
    if args.dataset == "paws":
        result = run_paws_benchmark(data_dir, out_dir, download=args.download, **common)
    elif args.dataset == "semeval-sag":
        if args.download:
            raise SystemExit("download SemEval with the Kaggle CLI; see kaggle/README.md")
        result = run_semeval_benchmark(data_dir, out_dir, **common)
    else:
        languages = tuple(language.strip() for language in args.languages.split(",") if language.strip())
        unknown = set(languages) - set(PAWSX_LANGUAGES)
        if unknown:
            raise SystemExit(f"unknown PAWS-X languages: {sorted(unknown)}")
        result = run_pawsx_benchmark(
            data_dir,
            out_dir,
            languages=languages,
            download=args.download,
            sample_size=args.train_sample,
            **common,
        )
    summary = {
        "dataset": args.dataset,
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
