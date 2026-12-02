from __future__ import annotations

import math

import pytest

from app.research.metrics import (
    budget_count,
    calibration_metrics,
    clustered_bootstrap_ci,
    evaluate_scores,
    ranking_metrics,
    select_threshold,
    threshold_metrics,
)


def test_budget_units_and_validation():
    assert budget_count(1000, 0.01) == 10
    assert budget_count(10, 0.01) == 1
    assert budget_count(10, 3, unit="cases") == 3
    assert budget_count(10, 100, unit="cases") == 10
    assert budget_count(100, 20, unit="minutes", minutes_per_case=5) == 4
    assert budget_count(0, 1, unit="cases") == 0
    for budget, unit in ((0, "cases"), (1.5, "cases"), (0, "fraction"), (1.1, "fraction")):
        with pytest.raises(ValueError):
            budget_count(10, budget, unit=unit)
    with pytest.raises(ValueError, match="minutes_per_case"):
        budget_count(10, 10, unit="minutes", minutes_per_case=0)


def test_ranking_uses_stable_id_ties_and_reports_workload():
    report = ranking_metrics(
        [0, 1, 0, 1],
        [0.5, 0.5, 0.5, 0.5],
        ["d", "b", "a", "c"],
        budgets=((2, "cases"), (0.5, "fraction")),
    )
    first, second = report["budgets"]
    assert (first["reviewed"], first["truePositives"], first["falsePositives"]) == (2, 1, 1)
    assert first["precision"] == first["recall"] == first["f1"] == 0.5
    assert first["falseAlarmsPerReviewed"] == 0.5
    assert first["falseAlarmsPer1000Eligible"] == 250.0
    assert first["selectionRate"] == 0.5
    assert first["positivesRemaining"] == first["missedPositives"] == 1
    assert second["reviewed"] == 2
    assert report["averagePrecision"] == pytest.approx(0.5)
    assert report["rocAuc"] == pytest.approx(0.5)


def test_ranking_handles_empty_and_single_class_data():
    assert ranking_metrics([], [], [])["rows"] == 0
    report = ranking_metrics([0, 0, 0], [0.1, 0.2, 0.3], ["a", "b", "c"])
    assert report["averagePrecision"] is None
    assert report["rocAuc"] is None
    assert report["budgets"][0]["recall"] is None


def test_ranking_respects_policy_selectable_queue():
    report = ranking_metrics(
        [1, 0],
        [100.0, 90.0],
        ["a", "b"],
        budgets=((1, "cases"),),
        selectable=[False, False],
    )
    assert report["selectable"] == 0
    assert report["policyExcluded"] == 2
    result = report["budgets"][0]
    assert result["reviewed"] == 0
    assert result["precision"] is None
    assert result["falseAlarmsPerReviewed"] is None
    assert result["missedPositives"] == 1


def test_threshold_metrics_and_validation_only_selection():
    labels = [0, 0, 1, 1]
    scores = [0.1, 0.4, 0.6, 0.9]
    metrics = threshold_metrics(labels, scores, 0.5)
    assert metrics["truePositives"] == 2
    assert metrics["falsePositives"] == metrics["falseNegatives"] == 0
    assert metrics["f1"] == 1.0
    higher = threshold_metrics(labels, scores, 0.7)
    assert higher["truePositives"] == higher["falseNegatives"] == 1
    threshold, f1 = select_threshold(labels, scores)
    assert threshold == 0.5
    assert f1 == 1.0
    assert threshold_metrics(labels, scores, threshold)["accuracy"] == 1.0


def test_metrics_reject_ambiguous_or_invalid_inputs():
    with pytest.raises(ValueError, match="unique"):
        ranking_metrics([0, 1], [0.1, 0.2], ["same", "same"])
    with pytest.raises(ValueError, match="binary"):
        ranking_metrics([0, 2], [0.1, 0.2], ["a", "b"])
    with pytest.raises(ValueError, match="finite"):
        ranking_metrics([0, 1], [0.1, math.nan], ["a", "b"])
    with pytest.raises(ValueError, match="probabilities"):
        calibration_metrics([0, 1], [0.0, 1.1])


def test_calibration_reliability_and_single_class_fallback():
    report = calibration_metrics([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9], bins=2)
    assert report["brier"] == pytest.approx(0.025)
    assert report["ece"] == pytest.approx(0.15)
    assert report["slope"] is not None and report["slope"] > 0
    assert report["intercept"] is not None
    assert [bin_["count"] for bin_ in report["bins"]] == [2, 2]
    single = calibration_metrics([1, 1], [0.2, 0.8])
    assert single["slope"] is None and single["intercept"] is None
    assert single["brier"] == pytest.approx(0.34)


def test_cluster_bootstrap_preserves_sampled_group_multiplicity():
    interval = clustered_bootstrap_ci(
        [0, 1, 0, 0, 1],
        [0.2, 0.8, 0.3, 0.1, 0.9],
        ["cohort-a", "cohort-a", "cohort-a", "cohort-b", "cohort-b"],
        lambda labels, scores: len(scores),
        iterations=500,
        seed=7,
    )
    assert interval is not None
    assert interval["lower"] == 4
    assert interval["upper"] == 6
    assert interval["method"] == "cluster-bootstrap"
    assert interval["groups"] == 2


def test_cluster_bootstrap_is_deterministic_and_skips_single_class_draws():
    arguments = dict(
        labels=[0, 0, 1, 1],
        scores=[0.1, 0.2, 0.8, 0.9],
        groups=["a", "a", "b", "b"],
        metric=lambda labels, scores: sum(labels) / len(labels),
        iterations=100,
        seed=11,
    )
    assert clustered_bootstrap_ci(**arguments) == clustered_bootstrap_ci(**arguments)
    assert clustered_bootstrap_ci([0, 1], [0.1, 0.9], ["only", "only"], sum) is None


def test_evaluate_scores_calibrates_only_explicit_probabilities():
    rows = [
        {"unitId": "a", "label": 0, "cohort": "c1"},
        {"unitId": "b", "label": 1, "cohort": "c2"},
    ]
    priorities = evaluate_scores(rows, [35.0, 80.0])
    assert priorities["calibration"]["status"] == "NOT_APPLICABLE"
    calibrated = evaluate_scores(rows, [35.0, 80.0], probabilities=[0.2, 0.9])
    assert calibrated["calibration"]["brier"] == pytest.approx(0.025)
    with pytest.raises(ValueError, match="probabilities"):
        evaluate_scores(rows, [35.0, 80.0], probabilities=[0.2])
