"""Review-priority fusion. Scores are priorities, never probabilities of misconduct."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ..config import settings

logger = logging.getLogger(__name__)

PAIR_WEIGHTS = {
    "lexical": 0.28,
    "semantic": 0.22,
    "rare": 0.28,
    "cross": 0.10,
    "timing": 0.12,
}

INCIDENT_WEIGHTS = {
    "prohibited": 0.45,
    "correlated": 0.25,
    "repeat": 0.15,
    "unclassified": 0.15,
}

PAIR_FEATURE_ORDER = ["lexical", "semantic", "rare", "cross", "timing", "coverageWarning"]
INCIDENT_FEATURE_ORDER = [
    "prohibited", "correlated", "repeat", "unclassified", "coverage", "extensionConnected"
]

PAIR_CAP_INCOMPLETE = 35.0
INCIDENT_CAP_LOW_COVERAGE = 45.0
INCIDENT_CAP_UNCLASSIFIED_ONLY = 40.0


@dataclass
class FusionResult:
    score: float
    band: str
    weights: dict[str, float]
    contributions: dict[str, float]
    capped: bool = False
    learned: bool = False


def priority_band(score: float) -> str:
    if score >= 75:
        return "CRITICAL"
    if score >= 55:
        return "HIGH"
    if score >= 30:
        return "MEDIUM"
    return "LOW"


def pair_weights(semantic_available: bool) -> dict[str, float]:
    if semantic_available:
        return dict(PAIR_WEIGHTS)
    remaining = {k: v for k, v in PAIR_WEIGHTS.items() if k != "semantic"}
    total = sum(remaining.values())
    return {k: v / total for k, v in remaining.items()}


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def apply_learned_priority(
    result: FusionResult,
    learned_score: float | None,
    *,
    cap: float | None = None,
) -> FusionResult:
    if learned_score is None or result.score <= 0:
        return result
    learned_score = round(_clamp(learned_score, 0.0, 100.0), 2)
    scale = learned_score / result.score
    contributions = {key: round(value * scale, 2) for key, value in result.contributions.items()}
    score = learned_score
    capped = result.capped
    if cap is not None:
        score = min(score, cap)
        capped = True
    return FusionResult(
        score=max(0.0, min(100.0, round(score, 2))),
        band=priority_band(score),
        weights=result.weights,
        contributions=contributions,
        capped=capped,
        learned=True,
    )


def _learned(kind: str, vector: list[float]) -> float | None:
    if not settings.use_learned_fusion:
        return None
    model = _load_model(kind)
    if model is None:
        return None
    try:
        probability = float(model.predict_proba([vector])[0][1])
        return round(_clamp(probability) * 100.0, 2)
    except Exception:
        return None


@lru_cache(maxsize=4)
def _load_model(kind: str) -> Any | None:
    path = settings.model_dir / f"{kind}_fusion.joblib"
    if not path.exists():
        return None
    _warn_on_version_skew(kind)
    try:
        import joblib

        return joblib.load(path)
    except Exception:
        return None


def _warn_on_version_skew(kind: str) -> None:
    """Pickled estimators expect the training library versions; surface drift once."""
    meta_path = settings.model_dir / f"{kind}_fusion.meta.json"
    try:
        import sklearn

        trained = json.loads(meta_path.read_text(encoding="utf-8")).get("sklearnVersion")
        if trained and trained != sklearn.__version__:
            logger.warning(
                "%s fusion model was trained with scikit-learn %s but %s is installed; "
                "re-run training in this environment before enabling learned fusion",
                kind,
                trained,
                sklearn.__version__,
            )
    except Exception:
        return


def fuse_pair(
    features: dict[str, float],
    *,
    semantic_available: bool,
    completeness_warning: bool,
    coverage_warning: bool,
    use_learned: bool = True,
) -> FusionResult:
    weights = pair_weights(semantic_available)
    contributions = {
        name: round(weight * _clamp(features.get(name, 0.0)) * 100.0, 2)
        for name, weight in weights.items()
    }
    score = round(sum(contributions.values()), 2)
    capped = False
    if completeness_warning or coverage_warning:
        score = min(score, PAIR_CAP_INCOMPLETE)
        capped = score >= PAIR_CAP_INCOMPLETE
    result = FusionResult(
        score=max(0.0, min(100.0, round(score, 2))),
        band=priority_band(score),
        weights=weights,
        contributions=contributions,
        capped=capped,
    )
    learned = _learned(
        "pair",
        [features.get(name, 0.0) for name in PAIR_FEATURE_ORDER],
    ) if use_learned else None
    return apply_learned_priority(
        result,
        learned,
        cap=PAIR_CAP_INCOMPLETE if completeness_warning or coverage_warning else None,
    )


def fuse_incident(
    features: dict[str, float],
    *,
    low_coverage: bool,
    only_unclassified: bool,
    use_learned: bool = True,
) -> FusionResult:
    contributions = {
        name: round(weight * _clamp(features.get(name, 0.0)) * 100.0, 2)
        for name, weight in INCIDENT_WEIGHTS.items()
    }
    score = round(sum(contributions.values()), 2)
    capped = False
    if only_unclassified:
        score = min(score, INCIDENT_CAP_UNCLASSIFIED_ONLY)
        capped = True
    if low_coverage:
        score = min(score, INCIDENT_CAP_LOW_COVERAGE)
        capped = True
    result = FusionResult(
        score=max(0.0, min(100.0, round(score, 2))),
        band=priority_band(score),
        weights=dict(INCIDENT_WEIGHTS),
        contributions=contributions,
        capped=capped,
    )
    learned = _learned(
        "incident",
        [features.get(name, 0.0) for name in INCIDENT_FEATURE_ORDER],
    ) if use_learned else None
    caps = [
        cap
        for active, cap in (
            (only_unclassified, INCIDENT_CAP_UNCLASSIFIED_ONLY),
            (low_coverage, INCIDENT_CAP_LOW_COVERAGE),
        )
        if active
    ]
    return apply_learned_priority(result, learned, cap=min(caps) if caps else None)
