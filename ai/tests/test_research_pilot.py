from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.research.pilot import ReviewEvent, agreement_gate, pilot_report
from app.research.schema import Adjudication

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def _event(unit, cohort, arm, final, *, initial=None, minutes=4.0, abandoned=False):
    return ReviewEvent(
        unitId=unit,
        cohortId=cohort,
        reviewerId="r1",
        arm=arm,
        queuePosition=1,
        reviewMinutes=minutes,
        initialDecision=initial or final,
        finalDecision=final,
        abandoned=abandoned,
        decidedAt=NOW,
    )


def _adjudication(unit, label):
    return Adjudication(unitId=unit, finalLabel=label, adjudicatorIds=["a1"], method="majority", adjudicatedAt=NOW)


def _population():
    return {"c1": {"u1", "u2", "u3", "u4"}, "c2": {"u5", "u6", "u7"}}


def test_agreement_gate_blocks_reporting_below_threshold():
    assert agreement_gate({"fleissKappa": 0.55, "krippendorffAlpha": 0.70})["passed"] is False
    assert agreement_gate({"cohenKappa": 0.72})["passed"] is True
    report = pilot_report(
        [_event("u1", "c1", "MODEL", "FOLLOW_UP")],
        [_adjudication("u1", "POSITIVE")],
        agreement={"fleissKappa": 0.4},
        eligible_units_by_cohort=_population(),
    )
    assert report["status"] == "BLOCKED_BY_AGREEMENT_GATE"
    assert "arms" not in report


def test_pilot_report_counts_workload_false_alarms_misses_and_decision_changes():
    events = [
        _event("u1", "c1", "MODEL", "FOLLOW_UP", initial="NO_ACTION", minutes=6),
        _event("u2", "c1", "MODEL", "FOLLOW_UP", minutes=5),
        _event("u5", "c2", "MODEL", "NO_ACTION", minutes=3, abandoned=True),
        _event("u3", "c1", "BASELINE", "FOLLOW_UP", minutes=7),
        _event("u6", "c2", "BASELINE", "NO_ACTION", minutes=2),
    ]
    labels = [
        _adjudication("u1", "POSITIVE"),
        _adjudication("u2", "NEGATIVE"),
        _adjudication("u3", "NEGATIVE"),
        _adjudication("u5", "POSITIVE"),
        _adjudication("u6", "NEGATIVE"),
        _adjudication("u7", "POSITIVE"),
    ]
    report = pilot_report(
        events, labels, agreement={"cohenKappa": 0.8}, eligible_units_by_cohort=_population(), bootstrap_iterations=50
    )
    model, baseline = report["arms"]["MODEL"], report["arms"]["BASELINE"]
    assert report["adjudicatedPositives"] == 3
    assert model["confirmedPositivesFound"] == 1
    assert model["missedConfirmedPositives"] == 2
    assert model["falseAlarms"] == 1
    assert model["abandoned"] == 1 and model["abandonmentRate"] == pytest.approx(1 / 3)
    assert model["decisionChanges"] == 1 and model["decisionChangesTowardFollowUp"] == 1
    assert model["reviewMinutes"] == 14
    assert baseline["confirmedPositivesFound"] == 0 and baseline["falseAlarms"] == 1
    assert report["modelMinusBaselineRecallCi"]["clusters"] == 2


def test_reviewed_units_must_belong_to_the_eligible_population():
    with pytest.raises(ValueError, match="eligible population"):
        pilot_report(
            [_event("stranger", "c1", "MODEL", "FOLLOW_UP")],
            [],
            agreement={"cohenKappa": 0.9},
            eligible_units_by_cohort=_population(),
        )
