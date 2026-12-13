"""Privacy-preserving workload and performance reports for broad research subgroups."""

from __future__ import annotations

import math
from collections import Counter
from typing import Iterable

from .metrics import DEFAULT_BUDGETS, budget_count, evaluate_scores

SUBGROUP_FIELDS = (
    "language",
    "subject",
    "questionType",
    "answerLengthBand",
    "coverageBand",
    "semanticAvailable",
    "revisionAvailable",
    "extensionConnected",
)


def _category(value: object) -> str:
    if value is None or value == "":
        return "unknown/notCollected"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _global_budget_metrics(
    indices: list[int], selected: set[int], rows: list[dict], global_reviewed: int
) -> dict:
    chosen = [index for index in indices if index in selected]
    positives = sum(int(rows[index]["label"]) for index in indices)
    true_positives = sum(int(rows[index]["label"]) for index in chosen)
    false_positives = len(chosen) - true_positives
    recall = true_positives / positives if positives else None
    precision = true_positives / len(chosen) if chosen else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision and recall
        else 0.0
    )
    return {
        "reviewed": len(chosen),
        "truePositives": true_positives,
        "falsePositives": false_positives,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "falseAlarmsPerReviewed": false_positives / len(chosen) if chosen else None,
        "falseAlarmsPer1000Eligible": false_positives / len(indices) * 1000.0,
        "selectionRate": len(chosen) / len(indices),
        "positivesRemaining": positives - true_positives,
        "missedPositives": positives - true_positives,
        "globalBudgetReviewed": global_reviewed,
    }


def subgroup_report(
    rows: list[dict],
    scores: list[float],
    *,
    probabilities: list[float] | None = None,
    budgets: Iterable[tuple[int | float, str]] = DEFAULT_BUDGETS,
    group_fields: Iterable[str] = SUBGROUP_FIELDS,
    selectable: list[bool] | None = None,
    min_cell: int = 20,
    min_class: int = 5,
    minutes_per_case: float = 5.0,
) -> dict:
    if len(rows) != len(scores):
        raise ValueError("rows and scores must have equal length")
    if probabilities is not None and len(probabilities) != len(rows):
        raise ValueError("probabilities and rows must have equal length")
    if selectable is not None and len(selectable) != len(rows):
        raise ValueError("selectable and rows must have equal length")
    if not all(math.isfinite(float(score)) for score in scores):
        raise ValueError("scores must be finite")
    fields = tuple(group_fields)
    unsupported = set(fields) - set(SUBGROUP_FIELDS)
    if unsupported:
        raise ValueError(f"unsupported subgroup fields: {sorted(unsupported)}")
    if min_cell < 1 or min_class < 1:
        raise ValueError("minimum cell and class counts must be positive")
    budgets = tuple(budgets)
    eligible = [index for index, row in enumerate(rows) if row.get("scorable", True)]
    eligible_set = set(eligible)
    queue = [
        index
        for index in sorted(
            eligible,
            key=lambda index: (-scores[index], str(rows[index].get("unitId", index))),
        )
        if selectable is None or selectable[index]
    ]
    global_budgets = [
        (budget, unit, min(len(queue), budget_count(
            len(eligible), budget, unit=unit, minutes_per_case=minutes_per_case
        )))
        for budget, unit in budgets
    ]
    selected = {(budget, unit): set(queue[:count]) for budget, unit, count in global_budgets}
    report = {
        "policy": {
            "minCell": min_cell,
            "minClass": min_class,
            "allowedFields": list(SUBGROUP_FIELDS),
            "budgetScope": "global queue; subgroup shares are measured after one stable global ranking",
            "unknownLabel": "unknown/notCollected",
        },
        "eligible": len(eligible),
        "selectable": len(queue),
        "unscorable": len(rows) - len(eligible),
        "fields": {},
    }
    for field in fields:
        groups: dict[str, list[int]] = {}
        for index, row in enumerate(rows):
            groups.setdefault(_category(row.get(field)), []).append(index)
        field_report = []
        for category in sorted(groups):
            indices = groups[category]
            scorable = [index for index in indices if index in eligible_set]
            positives = sum(int(rows[index]["label"]) for index in scorable)
            negatives = len(scorable) - positives
            if len(scorable) < min_cell or positives < min_class or negatives < min_class:
                field_report.append(
                    {
                        "value": category,
                        "status": "SUPPRESSED",
                        "reason": "Minimum eligible-cell or class count was not met.",
                    }
                )
                continue
            group_probabilities = (
                [probabilities[index] for index in scorable] if probabilities is not None else None
            )
            group_selectable = (
                [selectable[index] for index in scorable] if selectable is not None else None
            )
            allocation = {
                f"{budget}-{unit}": _global_budget_metrics(
                    scorable, selected[(budget, unit)], rows, count
                )
                for budget, unit, count in global_budgets
            }
            field_report.append(
                {
                    "value": category,
                    "status": "REPORTED",
                    "eligible": len(scorable),
                    "selectable": sum(group_selectable) if group_selectable is not None else len(scorable),
                    "unscorable": len(indices) - len(scorable),
                    "positives": positives,
                    "exclusionReasons": dict(
                        Counter(
                            str(rows[index].get("exclusionReason", "unknown/notCollected"))
                            for index in indices
                            if index not in eligible_set
                        )
                    ),
                    "localBudgetEvaluation": evaluate_scores(
                        [rows[index] for index in scorable],
                        [scores[index] for index in scorable],
                        probabilities=group_probabilities,
                        budgets=budgets,
                        minutes_per_case=minutes_per_case,
                        selectable=group_selectable,
                    ),
                    "globalQueueAllocation": allocation,
                }
            )
        report["fields"][field] = field_report
    return report
