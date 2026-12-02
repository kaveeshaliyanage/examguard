"""Deterministic grouped splits with connected-component leakage guards."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Iterable

from .provenance import sha256_value

OFFICIAL_SPLITS = {"TRAIN", "VALIDATION", "TEST", "EXTERNAL"}


@dataclass(frozen=True)
class SplitResult:
    train: list[dict]
    validation: list[dict]
    test: list[dict]
    manifest: dict
    external: list[dict] = field(default_factory=list)


def _components(rows: list[dict], group_fields: Iterable[str]) -> list[list[dict]]:
    fields = list(group_fields)
    parents: dict[str, str] = {}

    def find(value: str) -> str:
        parents.setdefault(value, value)
        while parents[value] != value:
            parents[value] = parents[parents[value]]
            value = parents[value]
        return value

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    for index, row in enumerate(rows):
        identifiers = [
            f"{field}:{row[field]}"
            for field in fields
            if row.get(field) is not None
        ]
        if not identifiers:
            identifiers = [f"row:{index}"]
        for identifier in identifiers:
            find(identifier)
        for identifier in identifiers[1:]:
            union(identifiers[0], identifier)

    grouped: dict[str, list[dict]] = {}
    for index, row in enumerate(rows):
        identifiers = [
            f"{field}:{row[field]}"
            for field in fields
            if row.get(field) is not None
        ] or [f"row:{index}"]
        grouped.setdefault(find(identifiers[0]), []).append(row)
    return list(grouped.values())


def _component_id(component: list[dict], group_fields: list[str]) -> str:
    identifiers = sorted(
        {
            f"{field}:{row[field]}"
            for row in component
            for field in group_fields
            if row.get(field) is not None
        }
    )
    return sha256_value(identifiers or component)[:20]


def _manifest(
    components: list[list[dict]],
    train: list[dict],
    validation: list[dict],
    test: list[dict],
    group_fields: list[str],
    seed: int,
    split_by: str,
    external: list[dict] | None = None,
) -> dict:
    train_ids = {sha256_value(row) for row in train}
    validation_ids = {sha256_value(row) for row in validation}
    test_ids = {sha256_value(row) for row in test}
    external_ids = {sha256_value(row) for row in external or []}
    partitions = (train_ids, validation_ids, test_ids, external_ids)
    if any(
        left & right
        for index, left in enumerate(partitions)
        for right in partitions[index + 1:]
    ):
        raise ValueError("grouped split contains overlapping rows")
    return {
        "seed": seed,
        "splitBy": split_by,
        "groupFields": group_fields,
        "trainRowIds": sorted(train_ids),
        "validationRowIds": sorted(validation_ids),
        "testRowIds": sorted(test_ids),
        "externalRowIds": sorted(external_ids),
        "components": [
            {
                "componentId": _component_id(component, group_fields),
                "rowIds": sorted(sha256_value(row) for row in component),
            }
            for component in components
        ],
        "sha256": sha256_value(
            {
                "train": sorted(train_ids),
                "validation": sorted(validation_ids),
                "test": sorted(test_ids),
                "external": sorted(external_ids),
                "groupFields": group_fields,
                "seed": seed,
            }
        ),
    }


def grouped_split(
    rows: list[dict],
    *,
    group_fields: list[str],
    seed: int,
    fractions: tuple[float, float, float] = (0.70, 0.15, 0.15),
) -> SplitResult:
    if len(fractions) != 3 or not abs(sum(fractions) - 1.0) < 1e-9:
        raise ValueError("split fractions must contain three values summing to 1")
    components = _components(rows, group_fields)
    if len(components) < 3:
        raise ValueError("at least three independent groups are required")
    random.Random(f"{seed}-research-split").shuffle(components)
    train_end = max(1, int(len(components) * fractions[0]))
    validation_end = max(train_end + 1, int(len(components) * (fractions[0] + fractions[1])))
    validation_end = min(validation_end, len(components) - 1)
    train = [row for component in components[:train_end] for row in component]
    validation = [
        row for component in components[train_end:validation_end] for row in component
    ]
    test = [row for component in components[validation_end:] for row in component]
    return SplitResult(
        train,
        validation,
        test,
        _manifest(components, train, validation, test, group_fields, seed, "connected-groups"),
    )


def official_split(rows: list[dict], *, group_fields: list[str], split_field: str = "split") -> SplitResult:
    components = _components(rows, group_fields)
    selected: dict[str, list[dict]] = {name: [] for name in OFFICIAL_SPLITS}
    for component in components:
        values = {str(row.get(split_field, "")).upper() for row in component}
        if len(values) != 1 or next(iter(values)) not in OFFICIAL_SPLITS:
            raise ValueError("an official split group is missing or crosses split boundaries")
        selected[next(iter(values))].extend(component)
    if not selected["TEST"]:
        raise ValueError("official split has no test rows")
    return SplitResult(
        selected["TRAIN"],
        selected["VALIDATION"],
        selected["TEST"],
        _manifest(
            components,
            selected["TRAIN"],
            selected["VALIDATION"],
            selected["TEST"],
            group_fields,
            0,
            "official",
            external=selected["EXTERNAL"],
        ),
        external=selected["EXTERNAL"],
    )
