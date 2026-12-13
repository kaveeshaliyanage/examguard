"""Shadow-mode pilot measurement: reviewer workload, false alarms, misses and decision changes.

Use only with data collected under an approved protocol (``docs/RESEARCH_PROTOCOL.md``):
consented candidates, ethics approval, no automatic sanctions. Inputs are pseudonymous review
events and adjudicated labels; free-text rationales and answer text never enter this module.

Design assumptions (predeclared in the protocol):

* Each unit is reviewed in one queue *arm* (``BASELINE`` = transparent rules or random order,
  ``MODEL`` = ExamGuard ranking), with counterbalanced order across reviewers.
* A reviewer records an *initial* decision before seeing the alternative queue or any model
  explanation, then a *final* decision. A change between them is a decision change.
* Adjudicated labels come from two blinded reviewers plus an adjudicator; agreement must meet the
  predeclared threshold before any performance number is reported.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Literal

import numpy as np
from pydantic import Field

from ..schemas import StrictModel
from .schema import Adjudication

Decision = Literal["NO_ACTION", "FOLLOW_UP", "INSUFFICIENT_EVIDENCE"]
Arm = Literal["BASELINE", "MODEL"]
AGREEMENT_THRESHOLD = 0.60


class ReviewEvent(StrictModel):
    unitId: str
    cohortId: str
    reviewerId: str
    arm: Arm
    queuePosition: int = Field(ge=1)
    reviewMinutes: float = Field(ge=0.0)
    initialDecision: Decision
    finalDecision: Decision
    abandoned: bool = False
    decidedAt: datetime


def agreement_gate(report: dict, *, threshold: float = AGREEMENT_THRESHOLD) -> dict:
    """Block performance reporting when inter-rater agreement is below the predeclared bar."""
    kappa = report.get("fleissKappa") if report.get("fleissKappa") is not None else report.get("cohenKappa")
    # agreement_report names it krippendorffAlphaNominal; accept the short name too.
    alpha = report.get("krippendorffAlphaNominal", report.get("krippendorffAlpha"))
    observed = [value for value in (kappa, alpha) if value is not None]
    if not observed:
        return {"passed": False, "threshold": threshold, "reason": "agreement could not be estimated"}
    worst = min(observed)
    return {
        "passed": worst >= threshold,
        "threshold": threshold,
        "observed": worst,
        "reason": "ok" if worst >= threshold else "revise the label manual and retrain reviewers",
    }


def _arm_metrics(events: list[ReviewEvent], labels: dict[str, str], eligible_positive: set[str]) -> dict:
    completed = [event for event in events if not event.abandoned]
    reviewed_units = {event.unitId for event in completed}
    flagged = [event for event in completed if event.finalDecision == "FOLLOW_UP"]
    confirmed = {event.unitId for event in flagged if labels.get(event.unitId) == "POSITIVE"}
    false_alarms = [event for event in flagged if labels.get(event.unitId) == "NEGATIVE"]
    insufficient = [event for event in completed if labels.get(event.unitId) == "INSUFFICIENT"]
    minutes = sum(event.reviewMinutes for event in events)
    changes = [event for event in completed if event.initialDecision != event.finalDecision]
    toward_follow_up = [e for e in changes if e.finalDecision == "FOLLOW_UP"]
    return {
        "reviews": len(events),
        "completed": len(completed),
        "abandoned": len(events) - len(completed),
        "abandonmentRate": (len(events) - len(completed)) / len(events) if events else None,
        "unitsReviewed": len(reviewed_units),
        "reviewMinutes": minutes,
        "minutesPerReview": minutes / len(events) if events else None,
        "followUps": len(flagged),
        "confirmedPositivesFound": len(confirmed),
        "falseAlarms": len(false_alarms),
        "falseAlarmsPerReview": len(false_alarms) / len(completed) if completed else None,
        "insufficientEvidenceUnits": len(insufficient),
        "missedConfirmedPositives": len(eligible_positive - confirmed),
        "recallOfConfirmedPositives": len(confirmed) / len(eligible_positive) if eligible_positive else None,
        "minutesPerConfirmedPositive": minutes / len(confirmed) if confirmed else None,
        "decisionChanges": len(changes),
        "decisionChangeRate": len(changes) / len(completed) if completed else None,
        "decisionChangesTowardFollowUp": len(toward_follow_up),
    }


def _bootstrap_difference(
    events: list[ReviewEvent], labels: dict[str, str], positives_by_cohort: dict[str, set[str]],
    *, iterations: int, seed: int,
) -> dict | None:
    """Cohort-clustered bootstrap of MODEL minus BASELINE confirmed-positive recall."""
    cohorts = sorted({event.cohortId for event in events})
    if len(cohorts) < 2 or iterations <= 0:
        return None
    by_cohort: dict[str, list[ReviewEvent]] = defaultdict(list)
    for event in events:
        by_cohort[event.cohortId].append(event)
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(iterations):
        sample = rng.choice(cohorts, size=len(cohorts), replace=True)
        recalls = {}
        for arm in ("MODEL", "BASELINE"):
            found = total = 0
            for cohort in sample:
                arm_events = [e for e in by_cohort[cohort] if e.arm == arm and not e.abandoned]
                confirmed = {
                    e.unitId for e in arm_events
                    if e.finalDecision == "FOLLOW_UP" and labels.get(e.unitId) == "POSITIVE"
                }
                found += len(confirmed)
                total += len(positives_by_cohort.get(cohort, set()))
            recalls[arm] = found / total if total else math.nan
        difference = recalls["MODEL"] - recalls["BASELINE"]
        if math.isfinite(difference):
            values.append(difference)
    if not values:
        return None
    lower, upper = np.quantile(values, [0.025, 0.975])
    return {"lower": float(lower), "upper": float(upper), "iterations": len(values), "clusters": len(cohorts)}


def pilot_report(
    events: list[ReviewEvent],
    adjudications: list[Adjudication],
    *,
    agreement: dict,
    eligible_units_by_cohort: dict[str, set[str]],
    bootstrap_iterations: int = 1000,
    seed: int = 7,
) -> dict:
    """Compare queue arms on reviewer workload and outcomes against adjudicated labels.

    ``eligible_units_by_cohort`` lists every eligible unit (sampled negatives and unscorable
    units included), so misses are counted against the full population, not only the queue.
    """
    gate = agreement_gate(agreement)
    labels = {item.unitId: item.finalLabel for item in adjudications}
    unknown = {event.unitId for event in events} - set().union(*eligible_units_by_cohort.values())
    if unknown:
        raise ValueError(f"{len(unknown)} reviewed unit(s) are not in the eligible population")
    positives_by_cohort = {
        cohort: {unit for unit in units if labels.get(unit) == "POSITIVE"}
        for cohort, units in eligible_units_by_cohort.items()
    }
    eligible_positive = set().union(*positives_by_cohort.values())
    report = {
        "agreementGate": gate,
        "eligibleUnits": sum(len(units) for units in eligible_units_by_cohort.values()),
        "adjudicatedPositives": len(eligible_positive),
        "unadjudicatedReviewedUnits": len({e.unitId for e in events} - set(labels)),
        "semantics": (
            "Reviewer-confirmed relevance under the study label manual. Not a finding of "
            "misconduct; no automatic sanction or grade effect is permitted."
        ),
    }
    if not gate["passed"]:
        report["status"] = "BLOCKED_BY_AGREEMENT_GATE"
        return report
    report["status"] = "REPORTED"
    report["arms"] = {
        arm: _arm_metrics([e for e in events if e.arm == arm], labels, eligible_positive)
        for arm in ("BASELINE", "MODEL")
    }
    report["modelMinusBaselineRecallCi"] = _bootstrap_difference(
        events, labels, positives_by_cohort, iterations=bootstrap_iterations, seed=seed
    )
    return report
