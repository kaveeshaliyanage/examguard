"""Calibration set, Stage A allocation, agreement gate and the simulated rehearsal."""

from __future__ import annotations

import csv
import json

import pytest

from app.research import calibration_set, mock_study, rehearsal
from app.research.pilot import agreement_gate
from app.research.tracking import verify_bundle
from app.training.export import export_dataset


def test_gate_uses_the_alpha_key_agreement_report_produces():
    report = {"cohenKappa": 0.9, "fleissKappa": 0.9, "krippendorffAlphaNominal": 0.3}
    gate = agreement_gate(report)
    assert gate["passed"] is False
    assert gate["observed"] == pytest.approx(0.3)


def test_calibration_set_is_blinded_balanced_and_scorable(tmp_path):
    payload = calibration_set.write(tmp_path, seed=11)
    units = payload["units"]
    assert len(units) == calibration_set.PAIR_UNITS + calibration_set.INCIDENT_UNITS
    assert {unit["category"] for unit in units} >= {"OBSERVED_OVERLAP", "NO_CONCERN", "RESOURCE_POLICY_DEVIATION"}
    packets = (tmp_path / "packets.md").read_text(encoding="utf-8")
    for unit in units:
        assert unit["unitId"] in packets
        assert unit["category"] not in packets
    sheet = tmp_path / "answer-sheet.csv"
    with sheet.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["unitId", "category", "rationaleCode", "flagForDiscussion"])
        for unit in units:
            writer.writerow([unit["unitId"], unit["category"], unit["rationaleCode"], ""])
    result = calibration_set.score(sheet, tmp_path / "reference-key.json")
    assert result["passed"] and result["kappa"] == pytest.approx(1.0)


def test_incident_key_follows_the_codebook():
    class Evidence:
        prohibited = []
        correlated = []
        unclassified = []
        permitted = []
        coverageWarning = False

    assert calibration_set.incident_key(None, False)[0] == "INSUFFICIENT_EVIDENCE"
    assert calibration_set.incident_key(None, True, coverage=30.0)[0] == "INSUFFICIENT_EVIDENCE"
    assert calibration_set.incident_key(None, True)[0] == "NO_CONCERN"
    evidence = Evidence()
    evidence.unclassified = ["wikipedia.org"]
    assert calibration_set.incident_key(evidence, True) == ("INSUFFICIENT_EVIDENCE", "I4_UNCLASSIFIED_RESOURCE")
    evidence.prohibited = ["chegg.com"]
    evidence.coverageWarning = True
    assert calibration_set.incident_key(evidence, True)[0] == "RESOURCE_POLICY_DEVIATION"


def test_stage_a_allocation_is_balanced_paired_and_pseudonymous(tmp_path):
    participants = mock_study.expand("P001..P024")
    allocation = mock_study.write(tmp_path, participants, seed="secret")
    conditions = [entry["condition"] for entry in allocation["allocation"].values()]
    assert conditions.count("PROHIBITED_SITE") == 4
    for participant, entry in allocation["allocation"].items():
        if entry["condition"] == "INSTRUCTED_PARAPHRASE":
            partner = allocation["allocation"][entry["partner"]]
            assert partner["partner"] == participant and partner["question"] == entry["question"]
    assert len(list((tmp_path / "cards").glob("*.md"))) == 24
    assert "secret" not in (tmp_path / "allocation.json").read_text(encoding="utf-8")
    labels = json.loads((tmp_path / "reference-labels.json").read_text(encoding="utf-8"))
    assert len(labels["positivePairs"]) == 4
    with pytest.raises(ValueError):
        mock_study.expand("alice@example.com")


def test_rehearsal_reports_good_agreement_and_blocks_poor_agreement(tmp_path):
    export_dataset(tmp_path / "data", pair_cohorts=20, incident_cohorts=20, seed=3)
    report = rehearsal.run(tmp_path / "data", tmp_path / "out", seed=3, k=10, bootstrap_iterations=50, track=False)
    verify_bundle(tmp_path / "out")
    assert report["SIMULATED"] is True
    assert report["scenarios"]["poorAgreement"]["pilot"]["status"] == "BLOCKED_BY_AGREEMENT_GATE"
    assert "arms" not in report["scenarios"]["poorAgreement"]["pilot"]
    good = report["scenarios"]["goodAgreement"]
    assert good["agreementSampleUnits"] <= good["adjudicatedUnits"]
