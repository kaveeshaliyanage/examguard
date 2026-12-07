"""Rule vs learned vs baseline comparison on held-out simulator cohorts."""

from __future__ import annotations

import json

from app.research import synthetic_compare
from app.research.tracking import verify_bundle
from app.training.export import export_dataset


def test_per_cohort_budget_counts_top_k_per_cohort():
    rows = [
        {"cohort": "a", "unitId": "a1", "label": 1},
        {"cohort": "a", "unitId": "a2", "label": 0},
        {"cohort": "b", "unitId": "b1", "label": 0},
        {"cohort": "b", "unitId": "b2", "label": 1},
    ]
    [budget] = synthetic_compare.per_cohort_budget(rows, [90.0, 10.0, 80.0, 20.0], ks=(1,))
    assert budget["reviewed"] == 2
    assert budget["truePositives"] == 1
    assert budget["recall"] == 0.5
    assert budget["cohortsBelowAttainableRecall"] == 1


def test_comparison_bundle_is_verified_and_post_cap(tmp_path):
    export_dataset(tmp_path / "data", pair_cohorts=12, incident_cohorts=12, seed=5)
    synthetic_compare.run(tmp_path / "data", tmp_path / "out", seed=5, bootstrap_iterations=0, track=False)
    verify_bundle(tmp_path / "out")
    report = json.loads((tmp_path / "out" / "metrics.json").read_text(encoding="utf-8"))
    splits = json.loads((tmp_path / "out" / "split.json").read_text(encoding="utf-8"))
    for kind in ("pair", "incident"):
        assert set(report["methods"][kind]) == set(synthetic_compare.METHODS[kind])
        assert not set(splits[kind]["trainCohorts"]) & set(splits[kind]["testCohorts"])
        rules = report["methods"][kind]["rules"]
        assert rules["ranking"]["calibration"]["status"] == "NOT_APPLICABLE"
        assert report["methods"][kind]["logistic"]["ranking"]["calibration"]["brier"] is not None
