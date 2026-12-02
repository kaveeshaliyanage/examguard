"""Reviewer agreement metrics without a heavyweight statistics dependency."""

from __future__ import annotations

from collections import Counter
from typing import Iterable

import numpy as np
from sklearn.metrics import cohen_kappa_score

Rating = str | None


def cohen_kappa(left: Iterable[Rating], right: Iterable[Rating]) -> float | None:
    pairs = [(a, b) for a, b in zip(left, right, strict=True) if a is not None and b is not None]
    if len({a for a, _ in pairs} | {b for _, b in pairs}) < 2:
        return None
    return float(cohen_kappa_score([a for a, _ in pairs], [b for _, b in pairs]))


def fleiss_kappa(ratings: list[list[Rating]]) -> float | None:
    categories = sorted({value for unit in ratings for value in unit if value is not None})
    if len(categories) < 2:
        return None
    index = {category: position for position, category in enumerate(categories)}
    counts = np.zeros((len(ratings), len(categories)), dtype=float)
    for row, unit in enumerate(ratings):
        for value in unit:
            if value is not None:
                counts[row, index[value]] += 1
    if np.any(counts.sum(axis=1) < 2):
        raise ValueError("Fleiss kappa requires at least two ratings per unit")
    totals = counts.sum(axis=1)
    observed = float(
        np.sum(counts * (counts - 1)) / np.sum(totals * (totals - 1))
    )
    marginals = counts.sum(axis=0)
    proportions = marginals / marginals.sum()
    expected = float(np.sum(proportions**2))
    if expected == 1.0:
        return None
    return (observed - expected) / (1.0 - expected)


def _ordinal_distances(categories: list[str], marginals: np.ndarray) -> np.ndarray:
    size = len(categories)
    distances = np.zeros((size, size), dtype=float)
    for left in range(size):
        for right in range(left + 1, size):
            left_count = float(marginals[left])
            right_count = float(marginals[right])
            between = float(marginals[left : right + 1].sum())
            distance = (between - (left_count + right_count) / 2.0) ** 2
            distances[left, right] = distances[right, left] = distance
    return distances


def krippendorff_alpha(
    ratings: list[list[Rating]], *, category_order: list[str] | None = None
) -> float | None:
    categories = category_order or sorted(
        {value for unit in ratings for value in unit if value is not None}
    )
    if len(categories) < 2:
        return None
    index = {category: position for position, category in enumerate(categories)}
    coincidence = np.zeros((len(categories), len(categories)), dtype=float)
    for unit in ratings:
        values = [value for value in unit if value is not None]
        counts = Counter(values)
        total = len(values)
        if total < 2:
            continue
        for left in categories:
            for right in categories:
                left_count, right_count = counts[left], counts[right]
                if left == right:
                    coincidence[index[left], index[right]] += (
                        left_count * (left_count - 1) / (total - 1)
                    )
                else:
                    coincidence[index[left], index[right]] += (
                        left_count * right_count / (total - 1)
                    )
    total = float(coincidence.sum())
    if total <= 1:
        return None
    marginals = coincidence.sum(axis=1)
    expected = np.outer(marginals, marginals) / (total - 1)
    np.fill_diagonal(expected, marginals * (marginals - 1) / (total - 1))
    distances = _ordinal_distances(categories, marginals)
    observed = float(np.sum(coincidence * distances) / total)
    chance = float(np.sum(expected * distances) / total)
    if chance == 0:
        return None
    return 1.0 - observed / chance


def agreement_report(ratings: list[list[Rating]], *, category_order: list[str] | None = None) -> dict:
    pairs = [
        (unit[left], unit[right])
        for unit in ratings
        for left in range(len(unit))
        for right in range(left + 1, len(unit))
        if unit[left] is not None and unit[right] is not None
    ]
    observed = (
        sum(left == right for left, right in pairs) / len(pairs) if pairs else None
    )
    return {
        "units": len(ratings),
        "ratings": sum(value is not None for unit in ratings for value in unit),
        "missingRatings": sum(value is None for unit in ratings for value in unit),
        "categoryCounts": dict(
            Counter(value for unit in ratings for value in unit if value is not None)
        ),
        "observedAgreement": observed,
        "cohenKappa": cohen_kappa([left for left, _ in pairs], [right for _, right in pairs]),
        "fleissKappa": fleiss_kappa(ratings),
        "krippendorffAlphaNominal": krippendorff_alpha(ratings),
        "krippendorffAlphaOrdinal": krippendorff_alpha(
            ratings, category_order=category_order
        ),
    }
