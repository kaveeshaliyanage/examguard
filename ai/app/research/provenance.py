"""Canonical hashes and provenance manifests for research artifacts."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .schema import IntendedUse, ResearchManifest, validate_no_forbidden_fields

PUBLIC_KAGGLE_LICENSES = {
    "cc0-1.0",
    "cc-by-4.0",
    "cc-by-sa-4.0",
    "mit",
    "apache-2.0",
}
# Licences outside the open list above that the project owner reviewed explicitly. Each entry
# allows aggregate-only benchmark bundles (metrics, hashes, provenance); never the data itself.
REVIEWED_BENCHMARK_LICENSES = {
    "dbcl-1.0": (
        "2026-12-04 owner review: SemEval-2013 Task 7 (SciEntsBank) private benchmark-only use, "
        "aggregate metrics, attribution, no redistribution"
    ),
    "paws-x terms (free use for any purpose; acknowledge google llc)": (
        "2026-12-04 owner review: PAWS-X benchmark-only use with acknowledgement of Google LLC"
    ),
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_value(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _code_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def build_manifest(
    *,
    dataset_id: str,
    intended_use: IntendedUse,
    source: str,
    license: str,
    dataset_version: str,
    rows: list[dict],
    feature_order: list[str],
    parent_dataset_id: str | None = None,
    code_commit: str | None = None,
    config: dict | None = None,
    split_manifest: dict | None = None,
    group_fields: list[str] | None = None,
    semantic_backend: str | None = None,
    semantic_model: str | None = None,
    score_caps: dict[str, float] | None = None,
    warning: str,
) -> ResearchManifest:
    unscorable = [row for row in rows if not row.get("scorable", True)]
    return ResearchManifest(
        datasetId=dataset_id,
        intendedUse=intended_use,
        source=source,
        license=license,
        datasetVersion=dataset_version,
        parentDatasetId=parent_dataset_id,
        codeCommit=code_commit or _code_commit(),
        featureOrder=feature_order,
        featureOrderHash=sha256_value(feature_order),
        configHash=sha256_value(config or {}),
        splitSha256=(split_manifest or {}).get("sha256"),
        groupFields=group_fields or [],
        rowCount=len(rows),
        positiveCount=sum(int(row.get("label", 0)) for row in rows),
        scorableCount=len(rows) - len(unscorable),
        unscorableCount=len(unscorable),
        exclusionReasons=dict(Counter(
            str(row.get("exclusionReason", "unknown/notCollected")) for row in unscorable
        )),
        semanticBackend=semantic_backend,
        semanticModel=semantic_model,
        scoreCaps=score_caps or {},
        sha256=sha256_value(rows),
        generatedAt=datetime.now(timezone.utc),
        warning=warning,
    )


def write_manifest(path: Path, manifest: ResearchManifest) -> None:
    value = manifest.model_dump(mode="json")
    validate_no_forbidden_fields(value)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def ensure_kaggle_allowed(manifest: ResearchManifest) -> None:
    if manifest.intendedUse not in {"SYNTHETIC_REGRESSION", "PUBLIC_BENCHMARK"}:
        raise ValueError("consented, mock-study, and pilot data must not be uploaded to Kaggle")
    license = manifest.license.lower()
    if license in PUBLIC_KAGGLE_LICENSES:
        return
    if license in REVIEWED_BENCHMARK_LICENSES and manifest.intendedUse == "PUBLIC_BENCHMARK":
        return
    raise ValueError(f"licence {manifest.license!r} requires explicit Kaggle publication review")
