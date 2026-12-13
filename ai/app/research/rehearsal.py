"""Simulated end-to-end rehearsal of the labelling, agreement and shadow-pilot analysis.

    python -m app.training.export --out data
    python -m app.research.rehearsal --data data --out reports/rehearsal

**Everything this produces is simulated. Nothing here is evidence about reviewers, students or
ExamGuard's usefulness.** The purpose is the one Stage A gives the real pipeline: prove that
labels, adjudications, the agreement gate and the two-arm pilot report fit together before
anyone's time or data is spent, and show how the gate behaves when agreement is poor.

Simulation model (deliberately simple and stated in the report):

* Units are every scorable unit in the held-out simulator cohorts.
* What a careful reviewer would conclude from the evidence (``observable``): pairs follow the
  simulator label; an incident is POSITIVE only if a prohibited visit is visible, INSUFFICIENT if
  misuse happened but is not visible, otherwise NEGATIVE.
* Each simulated reviewer reports ``observable`` with probability ``accuracy`` and otherwise a
  different category at random. Two reviewers per unit; a third adjudicates disagreements.
* Pilot: every cohort is reviewed in both arms by different reviewers (counterbalanced). MODEL
  is the production queue (post-cap rule priority, default minimum priority); BASELINE is a
  seeded random order. Each reviewer reviews the first ``k`` units of their queue.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import settings
from ..training.train import _load_rows, _split_by_cohort
from .agreement import agreement_report
from .pair_benchmark import prepare_out_dir, write_benchmark_bundle
from .pilot import ReviewEvent, agreement_gate, pilot_report
from .schema import Adjudication, ResearchManifest, ReviewerLabel
from .scoring import apply_review_policy, baseline_scores, score_incident_rows, score_pair_rows

CATEGORIES = ("POSITIVE", "NEGATIVE", "INSUFFICIENT")
DECISION = {"POSITIVE": "FOLLOW_UP", "NEGATIVE": "NO_ACTION", "INSUFFICIENT": "INSUFFICIENT_EVIDENCE"}
REVIEWERS = ("RV1", "RV2", "RV3", "RV4")
EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def observable(row: dict) -> str:
    if row["kind"] == "pair":
        return "POSITIVE" if row["label"] else "NEGATIVE"
    if row["features"].get("prohibited", 0.0) > 0.0:
        return "POSITIVE"
    return "INSUFFICIENT" if row["label"] else "NEGATIVE"


def _judge(truth: str, accuracy: float, rng: random.Random) -> str:
    if rng.random() < accuracy:
        return truth
    return rng.choice([category for category in CATEGORIES if category != truth])


def simulate_labels(
    rows: list[dict], *, accuracy: float, seed: int, agreement_units: set[str] | None = None
) -> tuple[list[ReviewerLabel], list[Adjudication], dict]:
    """Double-label ``rows``; agreement is computed on ``agreement_units`` (default: all)."""
    rng = random.Random(f"{seed}-labels-{accuracy}")
    labels: list[ReviewerLabel] = []
    adjudications: list[Adjudication] = []
    ratings: list[list[str]] = []
    for index, row in enumerate(rows):
        truth = observable(row)
        first, second = rng.sample(REVIEWERS, 2)
        given = [_judge(truth, accuracy, rng), _judge(truth, accuracy, rng)]
        if agreement_units is None or row["unitId"] in agreement_units:
            ratings.append(given)
        for reviewer, label in zip((first, second), given):
            labels.append(ReviewerLabel(
                labelId=f"L{len(labels):06d}", unitId=row["unitId"], reviewerId=reviewer,
                codebookVersion="1.0", label=label, ratedAt=EPOCH + timedelta(minutes=index),
            ))
        if given[0] == given[1]:
            final, method, adjudicators = given[0], "AGREEMENT", [first, second]
        else:
            third = next(reviewer for reviewer in REVIEWERS if reviewer not in (first, second))
            tie_break = _judge(truth, accuracy, rng)
            final = tie_break if tie_break in given else "UNRESOLVED"
            method, adjudicators = "THIRD_REVIEWER", [third]
        adjudications.append(Adjudication(
            unitId=row["unitId"], finalLabel=final, adjudicatorIds=adjudicators,
            method=method, adjudicatedAt=EPOCH + timedelta(minutes=index, seconds=30),
        ))
    report = agreement_report(ratings, category_order=["NEGATIVE", "INSUFFICIENT", "POSITIVE"])
    return labels, adjudications, report


def _priorities(rows: list[dict]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for kind, scorer in (("pair", score_pair_rows), ("incident", score_incident_rows)):
        members = [row for row in rows if row["kind"] == kind]
        if members:
            scores.update(zip((row["unitId"] for row in members), scorer(members, mode="rules").scores))
    return scores


def stratified_sample(rows: list[dict], *, size: int, seed: int) -> set[str]:
    """Protocol section 4: equal draws from each priority decile, per unit kind."""
    rng = random.Random(f"{seed}-sample")
    priorities = _priorities(rows)
    chosen: set[str] = set()
    kinds = sorted({row["kind"] for row in rows})
    for kind in kinds:
        ordered = sorted((row["unitId"] for row in rows if row["kind"] == kind), key=lambda u: (priorities[u], u))
        per_decile = max(1, size // (10 * len(kinds)))
        for decile in range(10):
            bucket = ordered[len(ordered) * decile // 10: len(ordered) * (decile + 1) // 10]
            chosen.update(rng.sample(bucket, min(per_decile, len(bucket))))
    return chosen


def _queues(rows: list[dict], seed: int) -> dict[str, dict[str, list[str]]]:
    """Per cohort: MODEL (production policy order) and BASELINE (random order) unit queues."""
    by_cohort: dict[str, list[dict]] = {}
    for row in rows:
        by_cohort.setdefault(row["cohort"], []).append(row)
    queues = {}
    for cohort, members in sorted(by_cohort.items()):
        kind = members[0]["kind"]
        scores = (score_pair_rows if kind == "pair" else score_incident_rows)(members, mode="rules").scores
        minimum = settings.min_pair_priority if kind == "pair" else settings.min_incident_priority
        policy = apply_review_policy(members, scores, min_priority=minimum)
        model = sorted(
            (i for i, chosen in enumerate(policy["selectable"]) if chosen),
            key=lambda i: (-scores[i], members[i]["unitId"]),
        )
        random_scores = baseline_scores(members, method="random", seed=seed).scores
        baseline = sorted(range(len(members)), key=lambda i: (-random_scores[i], members[i]["unitId"]))
        queues[cohort] = {
            "MODEL": [members[i]["unitId"] for i in model],
            "BASELINE": [members[i]["unitId"] for i in baseline],
        }
    return queues


def simulate_pilot(rows: list[dict], *, accuracy: float, k: int, seed: int) -> tuple[list[ReviewEvent], dict[str, set[str]]]:
    rng = random.Random(f"{seed}-pilot")
    truth = {row["unitId"]: observable(row) for row in rows}
    events: list[ReviewEvent] = []
    for position, (cohort, arms) in enumerate(_queues(rows, seed).items()):
        assignment = {"MODEL": REVIEWERS[position % 4], "BASELINE": REVIEWERS[(position + 1) % 4]}
        for arm, queue in arms.items():
            for rank, unit in enumerate(queue[:k], start=1):
                final = _judge(truth[unit], accuracy, rng)
                initial = final if rng.random() > 0.08 else _judge(truth[unit], 0.5, rng)
                minutes = max(0.5, rng.lognormvariate(math.log(4.0), 0.5))
                events.append(ReviewEvent(
                    unitId=unit, cohortId=cohort, reviewerId=assignment[arm], arm=arm,
                    queuePosition=rank, reviewMinutes=round(minutes, 2),
                    initialDecision=DECISION[initial], finalDecision=DECISION[final],
                    abandoned=rng.random() < 0.02, decidedAt=EPOCH + timedelta(hours=position, minutes=rank),
                ))
    eligible: dict[str, set[str]] = {}
    for row in rows:
        eligible.setdefault(row["cohort"], set()).add(row["unitId"])
    return events, eligible


def rehearse(
    rows: list[dict], *, seed: int, k: int = 10, bootstrap_iterations: int = 500, sample_size: int = 300
) -> dict:
    scenarios = {}
    sample = stratified_sample(rows, size=sample_size, seed=seed)
    for name, accuracy in (("goodAgreement", 0.92), ("poorAgreement", 0.60)):
        events, eligible = simulate_pilot(rows, accuracy=accuracy, k=k, seed=seed)
        labelled = sample | {event.unitId for event in events}
        labels, adjudications, agreement = simulate_labels(
            [row for row in rows if row["unitId"] in labelled],
            accuracy=accuracy, seed=seed, agreement_units=sample,
        )
        scenarios[name] = {
            "reviewerAccuracy": accuracy,
            "labels": len(labels),
            "agreementSampleUnits": len(sample),
            "adjudicatedUnits": len(adjudications),
            "adjudications": {
                method: sum(item.method == method for item in adjudications)
                for method in ("AGREEMENT", "THIRD_REVIEWER")
            },
            "unresolved": sum(item.finalLabel == "UNRESOLVED" for item in adjudications),
            "agreement": agreement,
            "gate": agreement_gate(agreement),
            "pilot": pilot_report(
                events, adjudications, agreement=agreement, eligible_units_by_cohort=eligible,
                bootstrap_iterations=bootstrap_iterations, seed=seed,
            ),
        }
    return {
        "schemaVersion": "1.0",
        "study": "simulated-rehearsal",
        "SIMULATED": True,
        "claim": "Simulated reviewers on simulator cohorts. Tests the analysis pipeline only; no evidence.",
        "units": len(rows),
        "cohorts": len({row["cohort"] for row in rows}),
        "reviewBudgetPerArm": k,
        "labellingDesign": (
            "Agreement on a stratified sample (equal draws per priority decile and unit kind); "
            "adjudicated labels for that sample plus every unit reviewed in either arm. Misses "
            "count adjudicated positives only."
        ),
        "scenarios": scenarios,
    }


def _summary(report: dict) -> str:
    lines = [
        "| Scenario | Reviewer accuracy | Cohen kappa | Krippendorff alpha | Gate | MODEL recall | BASELINE recall | MODEL minus BASELINE 95% CI |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    fmt = lambda v: "n/a" if v is None else f"{v:.3f}"  # noqa: E731
    for name, values in report["scenarios"].items():
        pilot = values["pilot"]
        arms = pilot.get("arms", {})
        ci = pilot.get("modelMinusBaselineRecallCi")
        lines.append(
            f"| {name} | {values['reviewerAccuracy']:.2f} | {fmt(values['agreement']['cohenKappa'])} "
            f"| {fmt(values['agreement']['krippendorffAlphaNominal'])} | {pilot['status']} "
            f"| {fmt(arms.get('MODEL', {}).get('recallOfConfirmedPositives'))} "
            f"| {fmt(arms.get('BASELINE', {}).get('recallOfConfirmedPositives'))} "
            f"| {'n/a' if not ci else f'{ci['lower']:.3f} to {ci['upper']:.3f}'} |"
        )
    return "\n".join(lines)


def run(data_dir: Path, out_dir: Path, *, seed: int, k: int, bootstrap_iterations: int, track: bool) -> dict:
    manifest = ResearchManifest.model_validate(
        json.loads((data_dir / "research-manifest.json").read_text(encoding="utf-8"))
    )
    if manifest.source != "examguard-simulator":
        raise SystemExit("the rehearsal runs on simulator exports only")
    prepare_out_dir(out_dir)
    rows = []
    for file in ("pairs.jsonl", "incidents.jsonl"):
        scorable = [row for row in _load_rows(data_dir / file) if row.get("scorable", True)]
        rows += _split_by_cohort(scorable, seed)[2]
    report = rehearse(rows, seed=seed, k=k, bootstrap_iterations=bootstrap_iterations)
    table = _summary(report)
    card = (
        "# SIMULATED rehearsal of labelling, agreement and the shadow pilot\n\n"
        "**Simulated reviewers on simulator cohorts. This is a pipeline test, not evidence.**\n\n"
        + table
        + "\n\nThe poor-agreement scenario must be BLOCKED_BY_AGREEMENT_GATE: performance is never "
        "reported when reviewers do not agree.\n"
    )
    write_benchmark_bundle(
        out_dir, report=report, split_manifest={"testCohorts": sorted({row["cohort"] for row in rows})},
        manifest=manifest, model_card=card, track=track, run_name="simulated-rehearsal",
        params={"seed": seed, "k": k}, tags={"study": "rehearsal", "simulated": "true"},
    )
    print(table)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--bootstrap-iterations", type=int, default=500)
    parser.add_argument("--track", action="store_true")
    args = parser.parse_args()
    run(args.data, args.out, seed=args.seed, k=args.k, bootstrap_iterations=args.bootstrap_iterations, track=args.track)


if __name__ == "__main__":
    main()
