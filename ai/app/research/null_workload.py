"""False-alarm workload and injected-copy recall on real, independently written answers.

SemEval-2013 Task 7 (SciEntsBank) student-answer IDs encode ``module.question.student.n``.
Students of one module who answered several questions form a pseudo-exam. Their pairs are
*presumed* independent (classroom answers collected for grading research), so every production
pair finding on the untouched cohort is treated as a false alarm caused by convergent, legitimate
answers. That presumption is unverified and is stated in every report.

Two measurements run through the production pair pipeline (``build_pair_rows`` + ``fuse_pair``
+ ``MIN_PAIR_PRIORITY`` + ``maxFindings``), with and without semantic evidence:

1. Null workload: findings per exam, per candidate and per 1,000 eligible pairs.
2. Semi-synthetic injection: a few recipients receive a donor's answers (verbatim or lightly
   edited). Positives are synthetic, the background is real. Reported as recall at review
   budgets and production-policy detection, never as real-world copying accuracy.

Answer text is held in memory only. Reports contain counts, scores and pseudonymous IDs.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ..config import settings
from ..features.pair_rows import build_pair_rows
from ..schemas import Answer, PairAnalysisRequest, PairCandidate, PairConfig, Question
from .adapters.semeval import (
    SEMEVAL_DATASET,
    SEMEVAL_EXPECTED_SHA256,
    SemevalAnswer,
    load_semeval,
)
from .pair_benchmark import prepare_out_dir, write_benchmark_bundle
from .provenance import build_manifest, sha256_value
from .scoring import apply_review_policy, baseline_scores, score_pair_rows

MIN_CANDIDATES = 30
MIN_MULTI_ANSWER_CANDIDATES = 10
INJECTION_LEVELS = ("verbatim", "light_edit")
REVIEW_BUDGETS = (5, 10, 25)
PRIORITY_SWEEP = (20, 30, 45, 55, 75)
MODES = ("rules", "no_semantic", "lexical", "random")
WARNING = (
    "Background pairs come from real SciEntsBank answers presumed to be written independently; "
    "that presumption is unverified. Injected copies are synthetic. These results estimate the "
    "false-alarm workload and copy-ranking behaviour of the pair pipeline on convergent short "
    "science answers. They are not evidence of real misconduct prevalence or detection accuracy."
)


def cohorts_from_answers(answers: list[SemevalAnswer]) -> dict[str, dict[str, dict[str, str]]]:
    """Group answers into pseudo-exams keyed by ``split:module`` → student → question → text."""
    cohorts: dict[str, dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    for answer in answers:
        cohorts[f"{answer.split}:{answer.module}"][answer.student][answer.question_id] = answer.sentence_b
    eligible = {}
    for key, students in sorted(cohorts.items()):
        multi = sum(len(questions) >= 2 for questions in students.values())
        if len(students) >= MIN_CANDIDATES and multi >= MIN_MULTI_ANSWER_CANDIDATES:
            eligible[key] = {student: dict(questions) for student, questions in students.items()}
    return eligible


def _request(cohort_key: str, students: dict[str, dict[str, str]]) -> PairAnalysisRequest:
    question_ids = sorted({question for answers in students.values() for question in answers})
    numeric = {question: index + 1 for index, question in enumerate(question_ids)}
    return PairAnalysisRequest(
        examId=int(sha256_value(cohort_key)[:8], 16),
        questions=[Question(id=numeric[question], prompt=question) for question in question_ids],
        candidates=[
            PairCandidate(
                candidateCode=f"S{student}",
                answers=[
                    Answer(questionId=numeric[question], text=text)
                    for question, text in sorted(answers.items())
                ],
            )
            for student, answers in sorted(students.items())
        ],
        config=PairConfig(),
    )


def _light_edit(text: str, rng: random.Random) -> str:
    """Deterministic surface edit: drop ~15% of non-initial words and swap one adjacent pair."""
    words = text.split()
    if len(words) < 4:
        return text
    kept = [words[0]] + [word for word in words[1:] if rng.random() >= 0.15]
    if len(kept) >= 3:
        index = rng.randrange(1, len(kept) - 1)
        kept[index], kept[index + 1] = kept[index + 1], kept[index]
    return " ".join(kept)


def inject(
    students: dict[str, dict[str, str]], *, level: str, seed: int, cohort_key: str, count: int
) -> tuple[dict[str, dict[str, str]], set[tuple[str, str]]]:
    """Return a copy of the cohort with ``count`` recipient←donor copies, and positive pairs."""
    rng = random.Random(f"{seed}:{cohort_key}:{level}")
    donors_pool = sorted(student for student, answers in students.items() if len(answers) >= 2)
    rng.shuffle(donors_pool)
    pairs = []
    while len(donors_pool) >= 2 and len(pairs) < count:
        donor, recipient = donors_pool.pop(), donors_pool.pop()
        pairs.append((donor, recipient))
    modified = {student: dict(answers) for student, answers in students.items()}
    positives = set()
    for donor, recipient in pairs:
        copied = {}
        for question, text in students[donor].items():
            copied[question] = text if level == "verbatim" else _light_edit(text, rng)
        modified[recipient] = copied
        positives.add(tuple(sorted((f"S{donor}", f"S{recipient}"))))
    return modified, positives


def _rows(cohort_key: str, request: PairAnalysisRequest, positives: set[tuple[str, str]]) -> list[dict]:
    row_set = build_pair_rows(request)
    rows = []
    for row in row_set.rows:
        key = tuple(sorted((row.candidate_a, row.candidate_b)))
        rows.append(
            {
                "unitId": f"pair:{cohort_key}:{key[0]}:{key[1]}",
                "kind": "PAIR",
                "cohort": cohort_key,
                "label": int(key in positives),
                "features": dict(row.features),
                "semanticAvailable": row.semantic_available,
                "coverageWarning": row.coverage_warning,
                "substantive": row.substantive,
                "scorable": True,
                "topLexicalRaw": max((item["rawCosine"] for item in row.lexical_details), default=0.0),
            }
        )
    return rows


def _mode_scores(rows: list[dict], mode: str, seed: int) -> list[float]:
    if mode == "random":
        return baseline_scores(rows, method="random", seed=seed).scores
    return score_pair_rows(rows, mode=mode).scores


def _quantiles(values: list[float]) -> dict:
    if not values:
        return {}
    array = np.asarray(values, dtype=float)
    return {
        f"p{int(q * 100)}": float(np.quantile(array, q)) for q in (0.5, 0.9, 0.99)
    } | {"max": float(array.max())}


def null_workload(cohort_key: str, students: dict[str, dict[str, str]], *, seed: int) -> dict:
    request = _request(cohort_key, students)
    rows = _rows(cohort_key, request, set())
    candidates = len(request.candidates)
    result = {
        "cohort": cohort_key,
        "candidates": candidates,
        "questions": len(request.questions),
        "pairsTotal": candidates * (candidates - 1) // 2,
        "pairsWithSharedSubstantiveAnswer": len(rows),
        "semanticAvailable": bool(rows and rows[0]["semanticAvailable"]),
        "exactDuplicateTopAnswerPairs": sum(row["topLexicalRaw"] >= 0.999 for row in rows),
        "modes": {},
    }
    for mode in MODES:
        if mode == "random":
            continue
        scores = _mode_scores(rows, mode, seed)
        policy = apply_review_policy(
            rows,
            scores,
            min_priority=settings.min_pair_priority,
            max_findings=request.config.maxFindings,
        )
        findings = [index for index, chosen in enumerate(policy["selectable"]) if chosen]
        bands = Counter(
            "CRITICAL" if scores[i] >= 75 else "HIGH" if scores[i] >= 55 else "MEDIUM" if scores[i] >= 30 else "LOW"
            for i in findings
        )
        eligible = max(1, len(rows))
        result["modes"][mode] = {
            "findings": len(findings),
            "findingsPer1000EligiblePairs": len(findings) / eligible * 1000.0,
            "findingsPerCandidate": len(findings) / candidates,
            "bands": dict(sorted(bands.items())),
            "coverageCappedFindings": sum(bool(rows[i]["coverageWarning"]) for i in findings),
            "exactDuplicateFindings": sum(rows[i]["topLexicalRaw"] >= 0.999 for i in findings),
            "scoreQuantiles": _quantiles(scores),
            "minPriority": settings.min_pair_priority,
            "findingsAtMinPriority": {
                str(threshold): sum(score >= threshold for score in scores) for threshold in PRIORITY_SWEEP
            },
        }
    return result


def injection(
    cohort_key: str, students: dict[str, dict[str, str]], *, level: str, seed: int, count: int
) -> dict:
    modified, positives = inject(students, level=level, seed=seed, cohort_key=cohort_key, count=count)
    request = _request(cohort_key, modified)
    rows = _rows(cohort_key, request, positives)
    found = sum(row["label"] for row in rows)
    output = {"cohort": cohort_key, "level": level, "injected": len(positives), "positiveRows": found, "modes": {}}
    for mode in MODES:
        scores = _mode_scores(rows, mode, seed)
        order = sorted(range(len(rows)), key=lambda i: (-scores[i], rows[i]["unitId"]))
        ranks = [position + 1 for position, index in enumerate(order) if rows[index]["label"]]
        policy = apply_review_policy(
            rows, scores, min_priority=settings.min_pair_priority, max_findings=request.config.maxFindings
        )
        detected = sum(1 for index, chosen in enumerate(policy["selectable"]) if chosen and rows[index]["label"])
        queue = sum(policy["selectable"])
        output["modes"][mode] = {
            "ranks": ranks,
            "recallAtBudget": {
                str(k): (sum(rank <= k for rank in ranks) / len(ranks) if ranks else None)
                for k in REVIEW_BUDGETS
            },
            "detectedByProductionPolicy": detected,
            "productionQueueLength": queue,
            "falseFindingsInProductionQueue": queue - detected if mode != "random" else None,
            "detectedAtMinPriority": {
                str(threshold): sum(
                    1 for index, row in enumerate(rows) if row["label"] and scores[index] >= threshold
                )
                for threshold in PRIORITY_SWEEP
            },
        }
    return output


def _summarise_injection(results: list[dict]) -> dict:
    summary = {}
    for level in INJECTION_LEVELS:
        level_results = [item for item in results if item["level"] == level]
        injected = sum(item["positiveRows"] for item in level_results)
        modes = {}
        for mode in MODES:
            ranks = [rank for item in level_results for rank in item["modes"][mode]["ranks"]]
            detected = sum(item["modes"][mode]["detectedByProductionPolicy"] for item in level_results)
            modes[mode] = {
                "recallAtBudget": {
                    str(k): (sum(rank <= k for rank in ranks) / injected if injected else None)
                    for k in REVIEW_BUDGETS
                },
                "medianRank": statistics.median(ranks) if ranks else None,
                "productionPolicyRecall": detected / injected if injected and mode != "random" else None,
                "productionQueueLength": sum(item["modes"][mode]["productionQueueLength"] for item in level_results),
                "recallAtMinPriority": {
                    str(threshold): (
                        sum(item["modes"][mode]["detectedAtMinPriority"][str(threshold)] for item in level_results)
                        / injected
                        if injected and mode != "random"
                        else None
                    )
                    for threshold in PRIORITY_SWEEP
                },
            }
        summary[level] = {"cohorts": len(level_results), "injectedPairs": injected, "modes": modes}
    return summary


def _sweep_table(report: dict, mode: str = "rules") -> str:
    lines = [
        "| Min priority | Mean false alarms per exam | Per 1,000 pairs | Recall (verbatim) | Recall (light edit) |",
        "| --- | --- | --- | --- | --- |",
    ]
    pooled = report["null"]["pooled"][mode]["findingsPerExamAtMinPriority"]
    summary = report["injection"]["summary"]
    for threshold in PRIORITY_SWEEP:
        key = str(threshold)
        verbatim = summary["verbatim"]["modes"][mode]["recallAtMinPriority"][key]
        light = summary["light_edit"]["modes"][mode]["recallAtMinPriority"][key]
        lines.append(
            f"| {threshold} | {pooled[key]['mean']:.2f} | {pooled[key]['per1000EligiblePairs']:.2f} | "
            f"{verbatim:.3f} | {light:.3f} |"
        )
    return "\n".join(lines)


def _model_card(report: dict) -> str:
    null_lines = [
        "| Cohort | Candidates | Eligible pairs | Findings (rules) | Per 1,000 pairs | Findings (no semantic) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in report["null"]["cohorts"]:
        rules = item["modes"]["rules"]
        lexical_only = item["modes"]["no_semantic"]
        null_lines.append(
            f"| {item['cohort']} | {item['candidates']} | {item['pairsWithSharedSubstantiveAnswer']} | "
            f"{rules['findings']} | {rules['findingsPer1000EligiblePairs']:.2f} | {lexical_only['findings']} |"
        )
    inj_lines = [
        "| Copy level | Mode | Recall@5 | Recall@10 | Recall@25 | Production-policy recall | Median rank |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for level, values in report["injection"]["summary"].items():
        for mode, metrics in values["modes"].items():
            recall = metrics["recallAtBudget"]
            policy = metrics["productionPolicyRecall"]
            inj_lines.append(
                f"| {level} | {mode} | {recall['5']:.3f} | {recall['10']:.3f} | {recall['25']:.3f} | "
                f"{'n/a' if policy is None else f'{policy:.3f}'} | {metrics['medianRank']} |"
            )
    return f"""# Null workload and injected-copy study (SemEval-2013 Task 7 / SciEntsBank)

## What this measures

1. **Null workload.** Real SciEntsBank answers grouped into module pseudo-exams. Every production
   pair finding is counted as a false alarm under the presumption of independent writing.
2. **Injected copies.** Synthetic donor→recipient copies placed into the same real background;
   recall at per-exam review budgets and under the production policy (`MIN_PAIR_PRIORITY` =
   {report['config']['minPairPriority']}, `maxFindings` = 500).

Semantic evidence: `{report['semantic']['state']}` (`{report['semantic']['model']}`).
Timing evidence is absent (no revision history), so the timing feature is 0 throughout.

## Null workload

{chr(10).join(null_lines)}

Pooled: {report['null']['pooled']['rules']['findings']} rule findings over
{report['null']['pooled']['eligiblePairs']} eligible pairs
({report['null']['pooled']['rules']['findingsPer1000EligiblePairs']:.2f} per 1,000).

## Injected copies

{chr(10).join(inj_lines)}

## Operating-point sweep (rules mode)

{_sweep_table(report)}

The sweep pairs the false-alarm cost on real independent answers with the recall on injected
copies at the same minimum priority. It is the evidence for choosing `MIN_PAIR_PRIORITY`; it does
not by itself justify any threshold for a real exam population.

## Limits

{WARNING}

Attribution: {report['dataset']['attribution']} Licence {report['dataset']['license']}; not redistributed.
"""


def run_null_workload(
    data_dir: Path,
    out_dir: Path,
    *,
    seed: int = 7,
    inject_per_cohort: int = 5,
    track: bool = False,
    splits: tuple[str, ...] = ("TEST_UNSEEN_DOMAINS", "TRAIN", "VALIDATION"),
) -> dict:
    dataset = load_semeval(data_dir, expected_hashes=SEMEVAL_EXPECTED_SHA256, seed=seed)
    prepare_out_dir(out_dir)
    answers = [answer for answer in dataset.answers if answer.split in splits]
    cohorts = cohorts_from_answers(answers)
    if not cohorts:
        raise SystemExit("no SemEval module cohort meets the minimum size")
    null_results = [null_workload(key, students, seed=seed) for key, students in cohorts.items()]
    injection_results = [
        injection(key, students, level=level, seed=seed, count=inject_per_cohort)
        for key, students in cohorts.items()
        for level in INJECTION_LEVELS
    ]
    eligible = sum(item["pairsWithSharedSubstantiveAnswer"] for item in null_results)
    pooled = {"eligiblePairs": eligible, "exams": len(null_results)}
    for mode in ("rules", "no_semantic", "lexical"):
        findings = sum(item["modes"][mode]["findings"] for item in null_results)
        pooled[mode] = {
            "findings": findings,
            "findingsPer1000EligiblePairs": findings / max(1, eligible) * 1000.0,
            "findingsPerExamMedian": statistics.median(item["modes"][mode]["findings"] for item in null_results),
            "findingsPerExamAtMinPriority": {
                str(threshold): {
                    "mean": statistics.fmean(
                        item["modes"][mode]["findingsAtMinPriority"][str(threshold)] for item in null_results
                    ),
                    "median": statistics.median(
                        item["modes"][mode]["findingsAtMinPriority"][str(threshold)] for item in null_results
                    ),
                    "per1000EligiblePairs": sum(
                        item["modes"][mode]["findingsAtMinPriority"][str(threshold)] for item in null_results
                    )
                    / max(1, eligible)
                    * 1000.0,
                }
                for threshold in PRIORITY_SWEEP
            },
        }
    semantic_state = "sbert" if any(item["semanticAvailable"] for item in null_results) else "unavailable"
    config = {
        "seed": seed,
        "minPairPriority": settings.min_pair_priority,
        "maxFindings": 500,
        "minAnswerChars": PairConfig().minAnswerChars,
        "minCandidates": MIN_CANDIDATES,
        "minMultiAnswerCandidates": MIN_MULTI_ANSWER_CANDIDATES,
        "injectPerCohort": inject_per_cohort,
        "injectionLevels": list(INJECTION_LEVELS),
        "reviewBudgetsPerExam": list(REVIEW_BUDGETS),
        "splits": list(splits),
        "scoreCaps": {"pairIncomplete": 35.0},
    }
    report = {
        "schemaVersion": "1.0",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset.provenance,
        "audit": dataset.audit,
        "semantic": {"state": semantic_state, "model": settings.semantic_model},
        "config": config,
        "null": {"cohorts": null_results, "pooled": pooled},
        "injection": {"summary": _summarise_injection(injection_results), "cohorts": injection_results},
        "warning": WARNING,
    }
    manifest_rows = [
        {
            "unitId": f"cohort:{item['cohort']}",
            "kind": "COHORT",
            "split": item["cohort"].split(":")[0],
            "label": 0,
            "scorable": True,
        }
        for item in null_results
    ]
    split_manifest = {
        "schemaVersion": "1.0",
        "splitBy": "module-cohorts",
        "cohorts": sorted(cohorts),
        "sha256": sha256_value(
            {key: sorted(students) for key, students in sorted(cohorts.items())}
        ),
    }
    manifest = build_manifest(
        dataset_id="semeval2013-task7-null-workload",
        intended_use="PUBLIC_BENCHMARK",
        source=SEMEVAL_DATASET,
        license=dataset.provenance["license"],
        dataset_version=dataset.provenance["datasetVersion"],
        rows=manifest_rows,
        feature_order=["lexical", "semantic", "rare", "cross", "timing", "coverageWarning"],
        code_commit=None,
        config=config,
        split_manifest=split_manifest,
        group_fields=["cohort"],
        semantic_backend=semantic_state,
        semantic_model=settings.semantic_model,
        score_caps=config["scoreCaps"],
        warning=WARNING,
    )
    written = write_benchmark_bundle(
        out_dir,
        report=report,
        split_manifest=split_manifest,
        manifest=manifest,
        model_card=_model_card(report),
        track=track,
        run_name="semeval-null-workload",
        params={
            "seed": seed,
            "datasetVersion": manifest.datasetVersion,
            "cohorts": len(cohorts),
            "minPairPriority": settings.min_pair_priority,
            "semanticModel": settings.semantic_model,
        },
        tags={"intendedUse": "PUBLIC_BENCHMARK", "dataset": SEMEVAL_DATASET, "study": "null-workload"},
    )
    return {
        "outDir": str(out_dir),
        "bundleSha256": written["bundle"]["sha256"],
        "trackingFile": written["trackingFile"],
        "semanticState": semantic_state,
        "pooled": pooled,
        "injection": report["injection"]["summary"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Null workload and injected-copy study on SemEval cohorts")
    parser.add_argument("--data-dir", type=Path, default=Path("build/datasets/semeval-sag"))
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--inject-per-cohort", type=int, default=5)
    parser.add_argument("--track", action="store_true")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out or Path("research/reports") / f"semeval-null-{stamp}"
    result = run_null_workload(
        args.data_dir, out_dir, seed=args.seed, inject_per_cohort=args.inject_per_cohort, track=args.track
    )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
