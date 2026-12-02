"""Export training rows from synthetic cohorts.

Rows carry the exact feature vector that inference builds. Run:

    python -m app.training.export --out data --pair-cohorts 150 --incident-cohorts 150
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path

from ..features.activity import compute_incident
from ..features.fusion import (
    INCIDENT_CAP_LOW_COVERAGE,
    INCIDENT_CAP_UNCLASSIFIED_ONLY,
    INCIDENT_FEATURE_ORDER,
    PAIR_CAP_INCOMPLETE,
    PAIR_FEATURE_ORDER,
    pair_weights,
)
from ..features.pair_rows import build_pair_rows
from ..research.provenance import build_manifest, sha256_file, sha256_value, write_manifest
from .cohorts import generate_incident_cohort, generate_pair_cohort

GENERATOR_VERSION = "synthetic-train-1.0"


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    digest = hashlib.sha256()
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            line = json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
            digest.update(line.encode("utf-8"))
            handle.write(line)
    return digest.hexdigest()


def _pair_rows(count: int, seed: int) -> list[dict]:
    rows: list[dict] = []
    for index in range(count):
        rng = random.Random(f"{seed}-pair-{index}")
        request, labels = generate_pair_cohort(rng, index)
        row_set = build_pair_rows(request)
        cohort = f"pair-{index:04d}"
        scored = {(row.candidate_a, row.candidate_b): row for row in row_set.rows}
        for (candidate_a, candidate_b), label in sorted(labels.items()):
            row = scored.get((candidate_a, candidate_b))
            rows.append(
                {
                    "unitId": f"pair:{cohort}:{candidate_a}:{candidate_b}",
                    "cohort": cohort,
                    "kind": "pair",
                    "candidateA": candidate_a,
                    "candidateB": candidate_b,
                    "candidateGroupId": f"{cohort}:{candidate_a}:{candidate_b}",
                    "questionType": "short-answer",
                    "label": label,
                    "scorable": row is not None,
                    "exclusionReason": None if row is not None else "NO_SUBSTANTIVE_ANSWER",
                    "features": {
                        name: round(row.features.get(name, 0.0), 6) if row else 0.0
                        for name in PAIR_FEATURE_ORDER
                    },
                    "semanticAvailable": row.semantic_available if row else False,
                    "coverageWarning": row.coverage_warning if row else True,
                    "weights": pair_weights(row.semantic_available if row else False),
                    "source": "examguard-simulator",
                    "license": "cc0-1.0",
                }
            )
    return rows


def _incident_rows(count: int, seed: int) -> list[dict]:
    rows: list[dict] = []
    for index in range(count):
        rng = random.Random(f"{seed}-incident-{index}")
        request, labels = generate_incident_cohort(rng, index)
        cohort = f"incident-{index:04d}"
        for candidate in request.candidates:
            features = compute_incident(
                candidate,
                request.rules,
                timing_window_seconds=request.config.timingWindowSeconds,
                min_coverage_percent=request.config.minCoveragePercent,
            )
            scorable = features is not None or (candidate.extensionConnected and bool(candidate.events))
            rows.append(
                {
                    "unitId": f"incident:{cohort}:{candidate.candidateCode}",
                    "cohort": cohort,
                    "kind": "incident",
                    "candidate": candidate.candidateCode,
                    "candidateGroupId": f"{cohort}:{candidate.candidateCode}",
                    "questionType": "short-answer",
                    "label": labels.get(candidate.candidateCode, 0),
                    "scorable": scorable,
                    "exclusionReason": None if scorable else "EXTENSION_DISCONNECTED",
                    "features": {
                        name: round(features.featureValues.get(name, 0.0), 6) if features else 0.0
                        for name in INCIDENT_FEATURE_ORDER
                    },
                    "source": "examguard-simulator",
                    "license": "cc0-1.0",
                }
            )
    return rows


def export_dataset(
    out_dir: Path,
    *,
    pair_cohorts: int = 150,
    incident_cohorts: int = 150,
    seed: int = 7,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    pair_rows = _pair_rows(pair_cohorts, seed)
    incident_rows = _incident_rows(incident_cohorts, seed)

    pair_path = out_dir / "pairs.jsonl"
    incident_path = out_dir / "incidents.jsonl"
    pair_hash = _write_jsonl(pair_path, pair_rows)
    incident_hash = _write_jsonl(incident_path, incident_rows)
    dataset_version = sha256_value(
        {
            "generatorVersion": GENERATOR_VERSION,
            "seed": seed,
            "pair": pair_rows,
            "incident": incident_rows,
        }
    )
    research_manifest = build_manifest(
        dataset_id="examguard-synthetic-fusion",
        intended_use="SYNTHETIC_REGRESSION",
        source="examguard-simulator",
        license="cc0-1.0",
        dataset_version=dataset_version,
        rows=pair_rows + incident_rows,
        feature_order=[f"pair.{name}" for name in PAIR_FEATURE_ORDER]
        + [f"incident.{name}" for name in INCIDENT_FEATURE_ORDER],
        config={
            "generatorVersion": GENERATOR_VERSION,
            "seed": seed,
            "pairCohorts": pair_cohorts,
            "incidentCohorts": incident_cohorts,
            "minAnswerChars": 20,
            "rareDfMax": 3,
            "timingWindowSeconds": 120,
            "minCoveragePercent": 60,
        },
        group_fields=["cohort", "candidateA", "candidateB", "candidate"],
        semantic_backend="lexical+optional-sbert",
        score_caps={
            "pairIncomplete": PAIR_CAP_INCOMPLETE,
            "incidentLowCoverage": INCIDENT_CAP_LOW_COVERAGE,
            "incidentUnclassifiedOnly": INCIDENT_CAP_UNCLASSIFIED_ONLY,
        },
        warning=(
            "Labels describe the synthetic simulator. Models fitted on them learn the simulator, "
            "not real academic behaviour. Re-validate on consented pilot data before production."
        ),
    )
    write_manifest(out_dir / "research-manifest.json", research_manifest)

    def summary(rows: list[dict], digest: str, cohorts: int) -> dict:
        positives = sum(row["label"] for row in rows)
        return {
            "synthetic": True,
            "datasetId": research_manifest.datasetId,
            "datasetVersion": research_manifest.datasetVersion,
            "intendedUse": research_manifest.intendedUse,
            "rows": len(rows),
            "positives": positives,
            "positiveRate": round(positives / len(rows), 4) if rows else 0.0,
            "cohorts": cohorts,
            "sha256": digest,
        }

    manifest = {
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generatorVersion": GENERATOR_VERSION,
        "seed": seed,
        "synthetic": True,
        "datasetId": research_manifest.datasetId,
        "datasetVersion": dataset_version,
        "intendedUse": research_manifest.intendedUse,
        "source": research_manifest.source,
        "license": research_manifest.license,
        "researchManifest": {
            "file": "research-manifest.json",
            "sha256": sha256_file(out_dir / "research-manifest.json"),
        },
        "warning": (
            "Labels describe the synthetic simulator. Models fitted on them learn the simulator, "
            "not real academic behaviour. Re-validate on consented pilot data before production."
        ),
        "pair": {
            "featureOrder": PAIR_FEATURE_ORDER,
            "file": pair_path.name,
            **summary(pair_rows, pair_hash, pair_cohorts),
        },
        "incident": {
            "featureOrder": INCIDENT_FEATURE_ORDER,
            "file": incident_path.name,
            **summary(incident_rows, incident_hash, incident_cohorts),
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Export synthetic training rows")
    parser.add_argument("--out", type=Path, default=Path("data"))
    parser.add_argument("--pair-cohorts", type=int, default=150)
    parser.add_argument("--incident-cohorts", type=int, default=150)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    manifest = export_dataset(
        args.out,
        pair_cohorts=args.pair_cohorts,
        incident_cohorts=args.incident_cohorts,
        seed=args.seed,
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
