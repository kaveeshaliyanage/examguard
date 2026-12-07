"""Review-priority fusion. Scores are priorities, never probabilities of misconduct."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from ..config import settings
from ..explain import explain_linear, unavailable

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
    explanation: dict | None = None

    def rule_weight(self, name: str) -> float:
        """Rule contribution for evidence display; zero when a learned model set the score.

        Rule weights are not the learned model's reasons, so they are never shown as such.
        """
        return 0.0 if self.learned else self.contributions.get(name, 0.0)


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
    explanation: dict | None = None,
) -> FusionResult:
    """Replace the rule score with a learned score, keeping rule contributions untouched.

    Rule contributions stay available for research comparison, but ``learned=True`` makes
    ``rule_weight`` return zero so evidence never presents them as the model's reasons. Any
    explanation of the learned score comes from ``explanation`` (exact log-odds) instead.
    """
    if learned_score is None or result.score <= 0:
        return result
    score = round(_clamp(learned_score, 0.0, 100.0), 2)
    capped = result.capped
    cap_applied = False
    if cap is not None:
        cap_applied = score > cap
        score = min(score, cap)
        capped = True
    if explanation is not None and explanation.get("method") != "UNAVAILABLE":
        explanation = {**explanation, "policyCap": {"applied": cap_applied, "cap": cap}}
    return FusionResult(
        score=max(0.0, min(100.0, round(score, 2))),
        band=priority_band(score),
        weights=result.weights,
        contributions=dict(result.contributions),
        capped=capped,
        learned=True,
        explanation=explanation,
    )


LEGACY_EXPLANATION = (
    "This model averages several calibrated models, so its score has no exact per-feature "
    "decomposition. Retrain with the current trainer to get exact model drivers."
)


def _learned(kind: str, vector: list[float], order: list[str]) -> tuple[float | None, dict | None]:
    if not settings.use_learned_fusion:
        return None, None
    model = _load_model(kind)
    if model is None:
        return None, None
    try:
        probability = float(model.predict_proba([vector])[0][1])
    except Exception:
        return None, None
    exact = explain_linear(model, order, vector)
    explanation = exact.as_dict() if exact is not None else unavailable(LEGACY_EXPLANATION)
    return round(_clamp(probability) * 100.0, 2), explanation


@lru_cache(maxsize=4)
def _load_model(kind: str) -> Any | None:
    """Load only a model whose feature order and artifact digest passed the identity check."""
    from ..model_identity import is_active

    if not is_active(kind):
        return None
    _warn_on_version_skew(kind)
    try:
        import joblib

        return joblib.load(settings.model_dir / f"{kind}_fusion.joblib")
    except Exception:
        logger.exception("%s fusion model could not be loaded; using rules scoring", kind)
        return None


def _warn_on_version_skew(kind: str) -> None:
    """Pickled estimators expect the training library versions; surface drift once."""
    import json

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
    learned, explanation = _learned(
        "pair",
        [features.get(name, 0.0) for name in PAIR_FEATURE_ORDER],
        PAIR_FEATURE_ORDER,
    ) if use_learned else (None, None)
    return apply_learned_priority(
        result,
        learned,
        cap=PAIR_CAP_INCOMPLETE if completeness_warning or coverage_warning else None,
        explanation=explanation,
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
    learned, explanation = _learned(
        "incident",
        [features.get(name, 0.0) for name in INCIDENT_FEATURE_ORDER],
        INCIDENT_FEATURE_ORDER,
    ) if use_learned else (None, None)
    caps = [
        cap
        for active, cap in (
            (only_unclassified, INCIDENT_CAP_UNCLASSIFIED_ONLY),
            (low_coverage, INCIDENT_CAP_LOW_COVERAGE),
        )
        if active
    ]
    return apply_learned_priority(
        result, learned, cap=min(caps) if caps else None, explanation=explanation
    )
