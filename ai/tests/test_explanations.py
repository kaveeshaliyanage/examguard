from __future__ import annotations

import dataclasses
import json
import math

import joblib
import numpy as np
import pytest
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app import model_identity
from app.explain import explain_linear, linear_parameters
from app.features import fusion
from app.features.fusion import PAIR_FEATURE_ORDER, fuse_pair
from app.schemas import PairAnalysisRequest
from app.services.pair_analysis import analyze_pairs
from app.services.pair_evidence import pair_evidence
from app.features.timing import TimingPair


def _data(columns: int, seed: int = 0):
    rng = np.random.default_rng(seed)
    x = rng.uniform(0.0, 1.0, size=(400, columns))
    y = (x[:, 0] + 0.6 * x[:, 1] + rng.normal(0, 0.3, size=400) > 0.9).astype(int)
    return x, y


def _model(columns: int, *, ensemble: bool = False):
    x, y = _data(columns)
    estimator = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    return CalibratedClassifierCV(estimator, method="sigmoid", cv=3, ensemble=ensemble).fit(x, y)


def test_contributions_plus_baseline_reconstruct_calibrated_log_odds():
    model = _model(len(PAIR_FEATURE_ORDER))
    x, _ = _data(len(PAIR_FEATURE_ORDER), seed=1)
    for vector in x[:25]:
        explanation = explain_linear(model, PAIR_FEATURE_ORDER, vector.tolist())
        probability = float(model.predict_proba([vector])[0, 1])
        assert explanation is not None
        assert explanation.probability == pytest.approx(probability, abs=1e-9)
        assert explanation.baseline_log_odds + sum(explanation.contributions.values()) == pytest.approx(
            math.log(probability / (1 - probability)), abs=1e-9
        )


def test_averaged_legacy_models_are_not_explained():
    assert linear_parameters(_model(4, ensemble=True)) is None
    assert explain_linear(_model(4, ensemble=True), ["a", "b", "c", "d"], [0.1, 0.2, 0.3, 0.4]) is None


def test_drivers_are_signed_and_ordered_by_magnitude():
    model = _model(len(PAIR_FEATURE_ORDER))
    explanation = explain_linear(model, PAIR_FEATURE_ORDER, [0.95, 0.9, 0.1, 0.0, 0.0, 0.0]).as_dict(limit=3)
    magnitudes = [abs(driver["logOdds"]) for driver in explanation["drivers"]]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert explanation["omittedFeatures"] == len(PAIR_FEATURE_ORDER) - 3
    assert {driver["direction"] for driver in explanation["drivers"]} <= {"raises", "lowers", "neutral"}
    assert explanation["method"] == "EXACT_LOG_ODDS"


def test_cap_is_reported_separately_and_rule_weights_are_hidden(monkeypatch):
    explanation = {"method": "EXACT_LOG_ODDS", "drivers": [{"feature": "lexical", "logOdds": 2.0}]}
    monkeypatch.setattr(fusion, "_learned", lambda kind, vector, order: (99.0, explanation))
    features = {"lexical": 0.9, "semantic": 0.9, "rare": 0.8, "cross": 0.5, "timing": 0.0}
    result = fuse_pair(features, semantic_available=True, completeness_warning=True, coverage_warning=True)
    assert result.score == fusion.PAIR_CAP_INCOMPLETE
    assert result.explanation["policyCap"] == {"applied": True, "cap": fusion.PAIR_CAP_INCOMPLETE}
    assert result.explanation["drivers"] == explanation["drivers"]
    assert result.rule_weight("lexical") == 0.0
    assert result.contributions["lexical"] > 0
    items = pair_evidence(
        result,
        [{"questionId": 1, "rawCosine": 0.9, "cohortMean": 0.2, "normalizedExcess": 0.9}],
        [],
        None,
        TimingPair(),
        True,
        1,
    )
    assert items and all(item.weight == 0.0 for item in items)


def _settings(tmp_path, monkeypatch, *, learned=True):
    patched = dataclasses.replace(model_identity.settings, model_dir=tmp_path, use_learned_fusion=learned)
    for module in (model_identity, fusion):
        monkeypatch.setattr(module, "settings", patched)
    model_identity.current_identity.cache_clear()
    fusion._load_model.cache_clear()


def _write_pair_model(tmp_path, *, order=None, digest=None):
    artifact = tmp_path / "pair_fusion.joblib"
    joblib.dump(_model(len(PAIR_FEATURE_ORDER)), artifact)
    meta = {
        "featureOrder": order or PAIR_FEATURE_ORDER,
        "artifactSha256": digest or model_identity.sha256_file(artifact),
        "explanation": "EXACT_LOG_ODDS",
        "synthetic": True,
    }
    (tmp_path / "pair_fusion.meta.json").write_text(json.dumps(meta), encoding="utf-8")


@pytest.fixture(autouse=True)
def _reset_caches():
    yield
    model_identity.current_identity.cache_clear()
    fusion._load_model.cache_clear()


def test_feature_order_or_digest_mismatch_prevents_loading(tmp_path, monkeypatch):
    _write_pair_model(tmp_path, order=list(reversed(PAIR_FEATURE_ORDER)))
    _settings(tmp_path, monkeypatch)
    identity = model_identity.current_identity()
    assert identity["modelVersion"] == "rules-1.0"
    assert identity["rejected"]["pair"].startswith("feature order")
    assert fusion._load_model("pair") is None

    _write_pair_model(tmp_path, digest="0" * 64)
    _settings(tmp_path, monkeypatch)
    assert model_identity.current_identity()["rejected"]["pair"].startswith("artifact digest")
    assert fusion._load_model("pair") is None


def test_responses_report_the_served_bundle_not_the_requested_version(tmp_path, monkeypatch):
    _write_pair_model(tmp_path)
    _settings(tmp_path, monkeypatch)
    identity = model_identity.current_identity()
    assert identity["modelVersion"].startswith("learned-")
    assert identity["models"][0]["digestVerified"] is True
    request = PairAnalysisRequest.model_validate(
        {
            "examId": 1,
            "modelVersion": "client-claimed-9.9",
            "questions": [{"id": 1, "prompt": "Explain"}, {"id": 2, "prompt": "Describe"}],
            "candidates": [
                {
                    "candidateCode": code,
                    "answers": [
                        {"questionId": 1, "text": "A write ahead log records every committed change first."},
                        {"questionId": 2, "text": "Checkpoints flush dirty pages and truncate the old log."},
                    ],
                }
                for code in ("A", "B", "C")
            ],
        }
    )
    response = analyze_pairs(request)
    assert response.modelVersion == identity["modelVersion"]
    assert response.stats["requestedModelVersion"] == "client-claimed-9.9"
    assert response.stats["modelIdentity"]["bundleSha256"] == identity["bundleSha256"]
    for finding in response.findings:
        assert finding.explanation is not None
        assert finding.explanation["method"] == "EXACT_LOG_ODDS"


def test_rules_mode_reports_rules_version(tmp_path, monkeypatch):
    _write_pair_model(tmp_path)
    _settings(tmp_path, monkeypatch, learned=False)
    assert model_identity.current_identity()["modelVersion"] == "rules-1.0"
    assert model_identity.current_identity()["bundleSha256"] is None
