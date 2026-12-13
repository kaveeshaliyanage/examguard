from __future__ import annotations

import numpy as np
import pytest

from app.features.fusion import (
    INCIDENT_FEATURE_ORDER,
    PAIR_FEATURE_ORDER,
    fuse_incident,
    fuse_pair,
)
from app.research.fairness import subgroup_report
from app.research.metrics import evaluate_scores
from app.research.scoring import (
    apply_review_policy,
    baseline_scores,
    coverage_report,
    score_incident_rows,
    score_pair_rows,
)


class ConstantModel:
    classes_ = np.array([0, 1])

    def predict_proba(self, matrix):
        return np.tile([0.05, 0.95], (len(matrix), 1))


def pair_row(identifier: str, **overrides):
    row = {
        "unitId": identifier,
        "kind": "PAIR",
        "cohort": "c1",
        "candidateA": "a",
        "candidateB": "b",
        "label": 1,
        "semanticAvailable": True,
        "coverageWarning": True,
        "features": {name: 1.0 for name in PAIR_FEATURE_ORDER},
    }
    row.update(overrides)
    return row


def incident_row(identifier: str, **overrides):
    row = {
        "unitId": identifier,
        "kind": "INCIDENT",
        "cohort": "c1",
        "candidate": identifier,
        "label": 1,
        "features": {name: 1.0 for name in INCIDENT_FEATURE_ORDER},
    }
    row.update(overrides)
    return row


def test_pair_rules_learned_scores_and_caps_match_shared_fusion():
    row = pair_row("pair-1")
    expected = fuse_pair(
        row["features"],
        semantic_available=True,
        completeness_warning=True,
        coverage_warning=True,
        use_learned=False,
    )
    rules = score_pair_rows([row])
    assert rules.scores == [expected.score] == [35.0]
    assert rules.capped == [True]
    assert score_pair_rows([row], mode="lexical").scores == [35.0]
    assert score_pair_rows([row], mode="semantic").scores == [35.0]

    learned = score_pair_rows([row], mode="learned", model=ConstantModel())
    assert learned.scores == [35.0]
    assert learned.probabilities == pytest.approx([0.95])


def test_pair_ablations_handle_semantic_availability_per_row():
    available = pair_row("available", coverageWarning=False, features={
        "lexical": 0.2,
        "semantic": 0.8,
        "rare": 0.0,
        "cross": 0.0,
        "timing": 0.0,
        "coverageWarning": 0.0,
    })
    unavailable = pair_row(
        "unavailable",
        candidateA="c",
        candidateB="d",
        semanticAvailable=False,
        coverageWarning=False,
        features=available["features"],
    )
    semantic = score_pair_rows([available, unavailable], mode="semantic")
    assert semantic.scores == [80.0, 0.0]
    no_semantic = score_pair_rows([available], mode="no_semantic")
    direct = fuse_pair(
        {**available["features"], "semantic": 0.0},
        semantic_available=False,
        completeness_warning=False,
        coverage_warning=False,
        use_learned=False,
    )
    assert no_semantic.scores == [direct.score]


def test_incident_rules_and_learned_scores_preserve_coverage_caps():
    low_coverage = incident_row("low", features={
        "prohibited": 1.0,
        "correlated": 1.0,
        "repeat": 1.0,
        "unclassified": 1.0,
        "coverage": 0.2,
        "extensionConnected": 1.0,
    })
    expected = fuse_incident(
        low_coverage["features"], low_coverage=True, only_unclassified=False, use_learned=False
    )
    assert score_incident_rows([low_coverage]).scores == [expected.score] == [45.0]
    assert score_incident_rows([low_coverage], mode="learned", model=ConstantModel()).scores == [45.0]

    unclassified = incident_row("unclassified", features={
        "prohibited": 0.0,
        "correlated": 0.0,
        "repeat": 0.0,
        "unclassified": 1.0,
        "coverage": 1.0,
        "extensionConnected": 1.0,
    })
    assert score_incident_rows([unclassified]).scores == [15.0]
    assert score_incident_rows([unclassified], mode="learned", model=ConstantModel()).scores == [40.0]


def test_review_policy_applies_minimum_and_per_cohort_caps_with_stable_ties():
    rows = [
        pair_row("z", cohort="c1"),
        pair_row("a", cohort="c1"),
        pair_row("m", cohort="c1"),
        pair_row("other", cohort="c2"),
        pair_row("excluded", cohort="c2", scorable=False, exclusionReason="NO_SUBSTANTIVE_ANSWER"),
    ]
    policy = apply_review_policy(
        rows,
        [80.0, 80.0, 70.0, 90.0, 100.0],
        min_priority=75.0,
        max_findings=1,
    )
    assert policy["selectable"] == [False, True, False, True, False]
    assert policy["exclusionReasons"] == [
        "MAX_FINDINGS", None, "BELOW_MIN_PRIORITY", None, "UNSCORABLE"
    ]
    report = evaluate_scores(
        rows[:4],
        [80.0, 80.0, 70.0, 90.0],
        budgets=((2, "cases"),),
        selectable=policy["selectable"][:4],
    )
    assert report["budgets"][0]["reviewed"] == 2


def test_baselines_are_deterministic_and_coverage_retains_unscorable_units():
    rows = [pair_row("b"), pair_row("a", candidateA="c", candidateB="d")]
    assert baseline_scores(rows, method="random", seed=7) == baseline_scores(rows, method="random", seed=7)
    assert baseline_scores(rows, method="random", seed=8).scores != baseline_scores(rows, method="random", seed=7).scores
    prevalence = baseline_scores(rows, prevalence=0.2)
    assert prevalence.scores == [20.0, 20.0]
    assert prevalence.probabilities == [0.2, 0.2]
    rows[0]["scorable"] = False
    rows[0]["exclusionReason"] = "NO_SUBSTANTIVE_ANSWER"
    coverage = coverage_report(rows)
    assert coverage["scorable"] == coverage["unscorable"] == 1
    assert coverage["exclusionReasons"] == {"NO_SUBSTANTIVE_ANSWER": 1}


def test_subgroup_report_measures_global_workload_and_suppresses_small_cells():
    rows = []
    for index in range(20):
        rows.append({
            "unitId": f"a-{index:02d}",
            "label": index % 2,
            "answerLengthBand": "long",
            "coverageBand": "high",
        })
    for index in range(20):
        rows.append({
            "unitId": f"b-{index:02d}",
            "label": index % 2,
            "answerLengthBand": "short",
            "coverageBand": "high",
        })
    rows.append({
        "unitId": "small",
        "label": 1,
        "answerLengthBand": "rare",
        "coverageBand": "high",
    })
    scores = [90.0] * 20 + [10.0] * 20 + [0.0]
    report = subgroup_report(rows, scores, budgets=((10, "cases"),), group_fields=("answerLengthBand",))
    groups = {entry["value"]: entry for entry in report["fields"]["answerLengthBand"]}
    assert groups["rare"]["status"] == "SUPPRESSED"
    assert "eligible" not in groups["rare"]
    assert groups["long"]["globalQueueAllocation"]["10-cases"]["reviewed"] == 10
    assert groups["long"]["globalQueueAllocation"]["10-cases"]["selectionRate"] == 0.5
    assert groups["long"]["globalQueueAllocation"]["10-cases"]["precision"] == 0.5
    assert groups["short"]["globalQueueAllocation"]["10-cases"]["reviewed"] == 0
    assert report["eligible"] == 41
    with pytest.raises(ValueError, match="unsupported subgroup"):
        subgroup_report(rows, scores, group_fields=("ethnicity",))
