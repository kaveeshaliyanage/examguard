"""What is actually scoring requests: rule policy or a verified learned-model bundle.

The analysis service used to echo the ``modelVersion`` the client sent. Responses now carry the
server's own identity:

* ``rules-1.0`` when learned scoring is off or no verified model is loaded;
* ``learned-<12 hex>`` when at least one learned model is active, where the hex is the start of
  the bundle digest over every active model's artifact SHA-256 and feature-order hash.

A model is only active when its metadata feature order equals the runtime order and, for
bundles that record it, the artifact digest matches the file on disk.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .config import settings

logger = logging.getLogger(__name__)

MODEL_FILES = {
    "pair": ("pair_fusion.joblib", "pair_fusion.meta.json"),
    "incident": ("incident_fusion.joblib", "incident_fusion.meta.json"),
    "authorship": ("authorship.joblib", "authorship.meta.json"),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def feature_order_sha256(order: list[str]) -> str:
    return hashlib.sha256(json.dumps(list(order), separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ModelCheck:
    ok: bool
    reason: str
    identity: dict | None = None


def check_model(kind: str, runtime_order: list[str], model_dir: Path | None = None) -> ModelCheck:
    """Validate a model's metadata against the runtime before it may be loaded."""
    directory = model_dir or settings.model_dir
    artifact_name, meta_name = MODEL_FILES[kind]
    artifact, meta_path = directory / artifact_name, directory / meta_name
    if not artifact.exists():
        return ModelCheck(False, "artifact missing")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return ModelCheck(False, "metadata missing or unreadable")
    stored = meta.get("featureOrder")
    if not isinstance(stored, list) or list(stored) != list(runtime_order):
        return ModelCheck(False, "feature order does not match the runtime order")
    actual = sha256_file(artifact)
    recorded = meta.get("artifactSha256")
    if recorded is not None and recorded != actual:
        return ModelCheck(False, "artifact digest does not match its metadata")
    identity = {
        "kind": kind,
        "artifact": artifact_name,
        "sha256": actual,
        "featureOrderSha256": feature_order_sha256(stored),
        "digestVerified": recorded is not None,
        "trainedAt": meta.get("trainedAt"),
        "estimator": meta.get("estimator"),
        "explanation": meta.get("explanation", "UNAVAILABLE"),
        "synthetic": meta.get("synthetic"),
    }
    return ModelCheck(True, "ok", identity)


def _runtime_orders() -> dict[str, list[str]]:
    from .authorship.features import AUTHORSHIP_FEATURE_ORDER
    from .features.fusion import INCIDENT_FEATURE_ORDER, PAIR_FEATURE_ORDER

    return {
        "pair": PAIR_FEATURE_ORDER,
        "incident": INCIDENT_FEATURE_ORDER,
        "authorship": AUTHORSHIP_FEATURE_ORDER,
    }


@lru_cache(maxsize=1)
def current_identity() -> dict:
    """Identity of the scoring configuration this process serves (cached per process)."""
    models = []
    rejected = {}
    if settings.use_learned_fusion:
        for kind, order in _runtime_orders().items():
            check = check_model(kind, order)
            if check.ok:
                models.append(check.identity)
            elif check.reason != "artifact missing":
                rejected[kind] = check.reason
                logger.warning("%s model rejected: %s; using rules scoring", kind, check.reason)
    if models:
        bundle = hashlib.sha256(
            json.dumps(
                sorted((m["kind"], m["sha256"], m["featureOrderSha256"]) for m in models),
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        version = f"learned-{bundle[:12]}"
    else:
        bundle = None
        version = settings.model_version
    return {
        "modelVersion": version,
        "rulesVersion": settings.model_version,
        "learnedFusionEnabled": settings.use_learned_fusion,
        "bundleSha256": bundle,
        "models": models,
        "rejected": rejected,
    }


def model_version() -> str:
    return current_identity()["modelVersion"]


def is_active(kind: str) -> bool:
    return any(model["kind"] == kind for model in current_identity()["models"])
