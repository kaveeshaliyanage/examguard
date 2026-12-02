"""Shared post-cap scoring and review-policy helpers for research evaluation."""

from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..features.fusion import (
    INCIDENT_CAP_LOW_COVERAGE,
    INCIDENT_CAP_UNCLASSIFIED_ONLY,
    INCIDENT_FEATURE_ORDER,
    PAIR_CAP_INCOMPLETE,
    PAIR_FEATURE_ORDER,
    FusionResult,
    apply_learned_priority,
    fuse_incident,
    fuse_pair,
)


@dataclass(frozen=True)
class ResearchScores:
    scores: list[float]
    probabilities: list[float] | None
    unit_ids: list[str]
    capped: list[bool]


def unit_id(row: dict) -> str:
    if row.get("unitId"):
        return str(row["unitId"])
    kind = str(row.get("kind", "unit")).lower()
    cohort = str(row.get("cohort", row.get("candidateGroupId", "all")))
    if kind == "pair":
        candidates = sorted((str(row.get("candidateA", "")), str(row.get("candidateB", ""))))
        if not all(candidates):
            raise ValueError("pair rows require candidateA and candidateB or a unitId")
        return f"pair:{cohort}:{candidates[0]}:{candidates[1]}"
    candidate = row.get("candidate", row.get("candidateA"))
    if candidate is None:
        raise ValueError("rows require a unitId or candidate identifier")
    return f"{kind}:{cohort}:{candidate}"


def unit_ids(rows: list[dict]) -> list[str]:
    identifiers = [unit_id(row) for row in rows]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("research unit IDs must be unique")
    return identifiers


def _features(row: dict, order: list[str]) -> dict[str, float]:
    values = {name: float(row["features"].get(name, 0.0)) for name in order}
    if not all(math.isfinite(value) for value in values.values()):
        raise ValueError("features must be finite")
    return values


def _result(
    rows: list[dict],
    scores: list[float],
    probabilities: list[float] | None,
    capped: list[bool],
) -> ResearchScores:
    identifiers = unit_ids(rows)
    if not all(math.isfinite(float(score)) and 0.0 <= float(score) <= 100.0 for score in scores):
        raise ValueError("priority scores must be finite and in [0, 100]")
    if probabilities is not None:
        if not all(math.isfinite(float(p)) and 0.0 <= float(p) <= 1.0 for p in probabilities):
            raise ValueError("probabilities must be finite and in [0, 1]")
    return ResearchScores(
        scores=[round(float(score), 2) for score in scores],
        probabilities=[float(p) for p in probabilities] if probabilities is not None else None,
        unit_ids=identifiers,
        capped=list(capped),
    )


def _model_probabilities(
    model: Any,
    rows: list[dict],
    feature_order: list[str],
) -> list[float]:
    if list(model.classes_) != [0, 1]:
        raise ValueError("learned fusion model classes must be [0, 1]")
    if not rows:
        return []
    matrix = np.asarray(
        [[float(row["features"].get(name, 0.0)) for name in feature_order] for row in rows],
        dtype=float,
    )
    if not np.isfinite(matrix).all():
        raise ValueError("model features must be finite")
    probabilities = model.predict_proba(matrix)[:, 1]
    return [float(value) for value in probabilities]


def _single_feature_result(
    rows: list[dict],
    feature: str,
    *,
    available: bool | None,
) -> ResearchScores:
    scores = []
    capped = []
    for row in rows:
        features = _features(row, PAIR_FEATURE_ORDER)
        is_available = available if available is not None else bool(row.get("semanticAvailable", False))
        score = features.get(feature, 0.0) * 100.0 if is_available else 0.0
        warning = bool(row.get("coverageWarning", features.get("coverageWarning", 0.0)))
        if warning:
            score = min(score, PAIR_CAP_INCOMPLETE)
        scores.append(round(max(0.0, min(100.0, score)), 2))
        capped.append(warning)
    return _result(rows, scores, None, capped)


def score_pair_rows(
    rows: list[dict],
    *,
    mode: str = "rules",
    model: Any | None = None,
    feature_order: list[str] | None = None,
) -> ResearchScores:
    if mode not in {"rules", "lexical", "semantic", "no_semantic", "learned"}:
        raise ValueError(f"unknown pair scoring mode: {mode}")
    if mode == "lexical":
        return _single_feature_result(rows, "lexical", available=True)
    if mode == "semantic":
        return _single_feature_result(rows, "semantic", available=None)
    if mode == "learned" and model is None:
        raise ValueError("learned scoring requires a model")
    order = feature_order or PAIR_FEATURE_ORDER
    probabilities = _model_probabilities(model, rows, order) if mode == "learned" else None
    scores = []
    capped = []
    for index, row in enumerate(rows):
        features = _features(row, PAIR_FEATURE_ORDER)
        semantic_available = bool(row.get("semanticAvailable", False))
        warning = bool(row.get("coverageWarning", features.get("coverageWarning", 0.0)))
        if mode == "no_semantic":
            features["semantic"] = 0.0
            semantic_available = False
        result = fuse_pair(
            features,
            semantic_available=semantic_available,
            completeness_warning=warning,
            coverage_warning=warning,
            use_learned=False,
        )
        if mode == "learned":
            result = apply_learned_priority(
                result,
                probabilities[index] * 100.0,
                cap=PAIR_CAP_INCOMPLETE if warning else None,
            )
        scores.append(result.score)
        capped.append(result.capped)
    return _result(rows, scores, probabilities, capped)


def score_incident_rows(
    rows: list[dict],
    *,
    mode: str = "rules",
    model: Any | None = None,
    feature_order: list[str] | None = None,
    min_coverage: float = 0.60,
) -> ResearchScores:
    if mode not in {"rules", "learned"}:
        raise ValueError(f"unknown incident scoring mode: {mode}")
    if mode == "learned" and model is None:
        raise ValueError("learned scoring requires a model")
    order = feature_order or INCIDENT_FEATURE_ORDER
    probabilities = _model_probabilities(model, rows, order) if mode == "learned" else None
    scores = []
    capped = []
    for index, row in enumerate(rows):
        features = _features(row, INCIDENT_FEATURE_ORDER)
        low_coverage = features["coverage"] < min_coverage
        only_unclassified = features["prohibited"] == 0.0 and features["correlated"] == 0.0
        result = fuse_incident(
            features,
            low_coverage=low_coverage,
            only_unclassified=only_unclassified,
            use_learned=False,
        )
        if mode == "learned":
            caps = [
                cap
                for active, cap in (
                    (only_unclassified, INCIDENT_CAP_UNCLASSIFIED_ONLY),
                    (low_coverage, INCIDENT_CAP_LOW_COVERAGE),
                )
                if active
            ]
            result = apply_learned_priority(
                result,
                probabilities[index] * 100.0,
                cap=min(caps) if caps else None,
            )
        scores.append(result.score)
        capped.append(result.capped)
    return _result(rows, scores, probabilities, capped)


def baseline_scores(
    rows: list[dict],
    *,
    method: str = "prevalence",
    prevalence: float = 0.25,
    seed: int = 7,
) -> ResearchScores:
    if not 0.0 <= prevalence <= 1.0:
        raise ValueError("prevalence must be in [0, 1]")
    identifiers = unit_ids(rows)
    if method == "prevalence":
        return _result(rows, [prevalence * 100.0] * len(rows), [prevalence] * len(rows), [False] * len(rows))
    if method != "random":
        raise ValueError(f"unknown baseline: {method}")
    scores = []
    for identifier in identifiers:
        digest = hashlib.sha256(f"{seed}\0{identifier}".encode("utf-8")).digest()
        scores.append(int.from_bytes(digest[:8], "big") / 2**64 * 100.0)
    return _result(rows, scores, None, [False] * len(rows))


def apply_review_policy(
    rows: list[dict],
    scores: list[float],
    *,
    min_priority: float = 0.0,
    max_findings: int | None = None,
) -> dict:
    if len(rows) != len(scores):
        raise ValueError("rows and scores must have equal length")
    if not 0.0 <= min_priority <= 100.0:
        raise ValueError("min_priority must be in [0, 100]")
    if max_findings is not None and (max_findings < 0 or int(max_findings) != max_findings):
        raise ValueError("max_findings must be a non-negative integer")
    identifiers = unit_ids(rows)
    if not all(math.isfinite(float(score)) and 0.0 <= float(score) <= 100.0 for score in scores):
        raise ValueError("priority scores must be finite and in [0, 100]")
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        group = (
            str(row.get("kind", "unit")).lower(),
            str(row.get("cohort", row.get("candidateGroupId", "all"))),
        )
        groups[group].append(index)
    selectable = [False] * len(rows)
    reasons = ["UNSCORABLE" if not row.get("scorable", True) else None for row in rows]
    summaries = {}
    for group, indices in sorted(groups.items()):
        candidates = [
            index
            for index in indices
            if rows[index].get("scorable", True) and scores[index] >= min_priority
        ]
        candidates.sort(key=lambda index: (-scores[index], identifiers[index], group[0]))
        chosen = candidates if max_findings is None else candidates[:max_findings]
        chosen_set = set(chosen)
        for index in candidates:
            selectable[index] = index in chosen_set
            if index not in chosen_set:
                reasons[index] = "MAX_FINDINGS"
        for index in indices:
            if rows[index].get("scorable", True) and scores[index] < min_priority:
                reasons[index] = "BELOW_MIN_PRIORITY"
        summaries["|".join(group)] = {
            "eligible": sum(bool(rows[index].get("scorable", True)) for index in indices),
            "aboveMinimumPriority": len(candidates),
            "selectable": len(chosen),
        }
    return {
        "unitIds": identifiers,
        "scores": [round(float(score), 2) for score in scores],
        "selectable": selectable,
        "exclusionReasons": reasons,
        "groups": summaries,
        "exclusionCounts": dict(Counter(reason for reason in reasons if reason is not None)),
    }


def coverage_report(rows: list[dict]) -> dict:
    unscorable = [row for row in rows if not row.get("scorable", True)]
    return {
        "rows": len(rows),
        "scorable": len(rows) - len(unscorable),
        "unscorable": len(unscorable),
        "exclusionReasons": dict(
            Counter(str(row.get("exclusionReason", "unknown/notCollected")) for row in unscorable)
        ),
    }
