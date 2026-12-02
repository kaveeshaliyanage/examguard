from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.research.agreement import agreement_report, fleiss_kappa, krippendorff_alpha
from app.research.provenance import build_manifest, ensure_kaggle_allowed
from app.research.schema import ConsentRecord, ResearchUnit, validate_no_forbidden_fields
from app.research.splits import grouped_split, official_split


def test_consent_and_forbidden_field_validation():
    now = datetime.now(timezone.utc)
    consent = ConsentRecord(
        consentId="consent-1",
        studyId="study-1",
        scope="RESEARCH",
        ethicsApprovalId="ethics-1",
        grantedAt=now,
        retentionUntil=now + timedelta(days=30),
    )
    assert consent.withdrawnAt is None
    with pytest.raises(ValidationError):
        ConsentRecord(
            consentId="consent-1",
            studyId="study-1",
            scope="RESEARCH",
            ethicsApprovalId="ethics-1",
            grantedAt=now,
            retentionUntil=now,
        )
    with pytest.raises(ValueError, match="forbidden research field"):
        validate_no_forbidden_fields({"candidate": {"email": "hidden@example.invalid"}})


def test_unscorable_unit_requires_reason():
    with pytest.raises(ValidationError):
        ResearchUnit(
            unitId="u1",
            kind="PAIR",
            cohortId="c1",
            candidateGroupId="g1",
            source="public",
            license="cc0-1.0",
            scorable=False,
        )


def test_connected_group_split_prevents_shared_candidate_leakage():
    rows = []
    for cohort in range(6):
        rows.append(
            {
                "cohort": f"c{cohort}",
                "candidateA": f"a{cohort}",
                "candidateB": f"b{cohort}",
                "label": cohort % 2,
            }
        )
        rows.append(
            {
                "cohort": f"c{cohort}",
                "candidateA": f"a{cohort}",
                "candidateB": f"d{cohort}",
                "label": 1,
            }
        )
    result = grouped_split(
        rows, group_fields=["cohort", "candidateA", "candidateB"], seed=4
    )
    candidate_sets = [
        {row["candidateA"] for row in part} | {row["candidateB"] for row in part}
        for part in (result.train, result.validation, result.test)
    ]
    assert candidate_sets[0].isdisjoint(candidate_sets[1])
    assert candidate_sets[0].isdisjoint(candidate_sets[2])
    assert candidate_sets[1].isdisjoint(candidate_sets[2])
    assert sum(len(part) for part in (result.train, result.validation, result.test)) == len(rows)


def test_official_split_rejects_cross_boundary_groups():
    rows = [
        {"cohort": "c1", "candidateA": "a", "split": "TRAIN"},
        {"cohort": "c1", "candidateA": "a", "split": "TEST"},
    ]
    with pytest.raises(ValueError, match="crosses split"):
        official_split(rows, group_fields=["cohort", "candidateA"])


def test_official_split_preserves_external_rows_in_manifest():
    rows = [
        {"unitId": "train", "cohort": "c1", "split": "TRAIN"},
        {"unitId": "test", "cohort": "c2", "split": "TEST"},
        {"unitId": "external", "cohort": "c3", "split": "EXTERNAL"},
    ]
    result = official_split(rows, group_fields=["cohort"])
    assert [row["unitId"] for row in result.external] == ["external"]
    assert len(result.manifest["externalRowIds"]) == 1
    assert result.manifest["sha256"]


def test_agreement_metrics_have_known_extremes():
    perfect = [["POSITIVE", "POSITIVE"], ["NEGATIVE", "NEGATIVE"]]
    assert fleiss_kappa(perfect) == pytest.approx(1.0)
    assert krippendorff_alpha(perfect) == pytest.approx(1.0)
    report = agreement_report(perfect)
    assert report["observedAgreement"] == 1.0
    assert report["cohenKappa"] == pytest.approx(1.0)

    mixed = [["POSITIVE", "NEGATIVE"], ["NEGATIVE", "POSITIVE"]]
    assert fleiss_kappa(mixed) == pytest.approx(-1.0)
    assert krippendorff_alpha(mixed) == pytest.approx(-0.5)


def test_kaggle_provenance_rejects_pilot_data():
    manifest = build_manifest(
        dataset_id="pilot-1",
        intended_use="CONSENTED_PILOT",
        source="institution",
        license="consented-pilot",
        dataset_version="1",
        rows=[{"label": 1}],
        feature_order=[],
        warning="sensitive",
    )
    with pytest.raises(ValueError, match="must not be uploaded"):
        ensure_kaggle_allowed(manifest)
