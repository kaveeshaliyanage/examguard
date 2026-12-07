"""Publish the synthetic training set, model artifacts and training notebook to Kaggle.

Authentication comes from the official Kaggle CLI: ``KAGGLE_API_TOKEN`` or
``~/.kaggle/access_token`` (or ``~/.kaggle/kaggle.json``). This module never reads or prints
the credential itself; it shells out to ``kaggle``.

    python -m app.training.kaggle_publish dataset --data data
    python -m app.training.kaggle_publish notebook --dataset <owner>/examguard-synthetic-fusion-rows
    python -m app.training.kaggle_publish models --models models
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from ..research.adapters.paws import PAWS_DATASET
from ..research.adapters.semeval import SEMEVAL_DATASET
from ..research.authorship_benchmark import GUTENBERG_DATASET
from ..research.provenance import ensure_kaggle_allowed, sha256_file
from ..research.schema import ResearchManifest, validate_no_forbidden_fields
from ..research.tracking import (
    code_commit,
    finalize_bundle,
    verify_bundle,
    write_environment,
    write_environment_lock,
    write_json,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_ROOT = REPO_ROOT / "ai"
NOTEBOOK_TEMPLATE = REPO_ROOT / "kaggle" / "notebooks" / "train_fusion.ipynb"
BENCHMARK_NOTEBOOK_TEMPLATE = REPO_ROOT / "kaggle" / "notebooks" / "paws_benchmark.ipynb"
EXTERNAL_NOTEBOOK_TEMPLATE = REPO_ROOT / "kaggle" / "notebooks" / "external_benchmarks.ipynb"

DATASET_SLUG = "examguard-synthetic-fusion-rows"
MODELS_SLUG = "examguard-fusion-models"
NOTEBOOK_SLUG = "examguard-train-fusion"
BENCHMARK_CODE_SLUG = "examguard-research-code"
BENCHMARK_NOTEBOOK_SLUG = "examguard-paws-benchmark"
EXTERNAL_NOTEBOOK_SLUG = "examguard-external-benchmarks"
# Public inputs of the combined notebook. PAWS-X is fetched inside the notebook from a pinned
# Hugging Face revision and verified against per-file SHA-256 values.
EXTERNAL_PUBLIC_DATASETS = [PAWS_DATASET, SEMEVAL_DATASET, GUTENBERG_DATASET]


def _without_cache(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if "__pycache__" in info.name or info.name.endswith(".pyc"):
        return None
    return info


def _kaggle(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "kaggle", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
    )


def _run(*args: str, cwd: Path | None = None) -> None:
    result = _kaggle(*args, cwd=cwd)
    if result.returncode != 0:
        sys.stderr.write(result.stdout)
        sys.stderr.write(result.stderr)
        raise SystemExit(f"kaggle {' '.join(args)} failed with {result.returncode}")
    sys.stdout.write(result.stdout)


def username() -> str:
    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()
    value = api.config_values.get("username")
    if not value:
        raise SystemExit("Kaggle credentials are missing; save a token to ~/.kaggle/access_token")
    return str(value)


def _dataset_metadata(
    owner: str,
    slug: str,
    title: str,
    subtitle: str,
    description: str,
    *,
    license_name: str = "CC0-1.0",
) -> dict:
    return {
        "title": title,
        "id": f"{owner}/{slug}",
        "subtitle": subtitle,
        "description": description,
        "licenses": [{"name": license_name}],
        "isPrivate": True,
        "keywords": ["education"],
    }


def stage_dataset(data_dir: Path, out_dir: Path) -> Path:
    """Copy rows plus the code snapshot the notebook needs into one upload folder."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(AI_ROOT / "requirements.txt", out_dir / "requirements.txt")
    for name in ("pairs.jsonl", "incidents.jsonl", "manifest.json", "research-manifest.json"):
        source = data_dir / name
        if not source.exists():
            raise SystemExit(f"{source} is missing; run app.training.export first")
        shutil.copy2(source, out_dir / name)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    research = ResearchManifest.model_validate_json(
        (out_dir / "research-manifest.json").read_text(encoding="utf-8")
    )
    ensure_kaggle_allowed(research)
    if manifest.get("datasetId") != research.datasetId or manifest.get("datasetVersion") != research.datasetVersion:
        raise SystemExit("training manifest and research provenance describe different dataset versions")
    if manifest["researchManifest"]["sha256"] != sha256_file(out_dir / "research-manifest.json"):
        raise SystemExit("research provenance checksum does not match the training manifest")
    shutil.copy2(AI_ROOT / "requirements-research.txt", out_dir / "requirements-research.txt")

    # Kaggle's uploader skips nested directories, so ship the package as one archive.
    archive = out_dir / "code.tar.gz"
    if archive.exists():
        archive.unlink()
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(AI_ROOT / "app", arcname="app", filter=_without_cache)

    owner = username()
    metadata = _dataset_metadata(
        owner,
        DATASET_SLUG,
        "ExamGuard synthetic fusion training rows",
        "Pair and incident feature rows generated by the ExamGuard simulator",
        (
            "Feature rows exported from the ExamGuard synthetic cohort generator, plus the "
            "analysis code needed to train the fusion models offline. Labels describe the "
            "simulator, not real misconduct. Do not treat metrics as real-world validity."
        ),
    )
    (out_dir / "dataset-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    return out_dir


def stage_benchmark_code(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("requirements.txt", "requirements-research.txt", "requirements-semantic.txt"):
        shutil.copy2(AI_ROOT / name, out_dir / name)
    archive = out_dir / "code.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(AI_ROOT / "app", arcname="app", filter=_without_cache)
    files = [
        {
            "path": path.relative_to(AI_ROOT / "app").as_posix(),
            "sha256": sha256_file(path),
        }
        for path in sorted((AI_ROOT / "app").rglob("*.py"))
    ]
    write_json(
        out_dir / "code-manifest.json",
        {
            "schemaVersion": "1.0",
            "sourceRoot": "ai/app",
            "codeCommit": code_commit(),
            "archive": {
                "file": archive.name,
                "bytes": archive.stat().st_size,
                "sha256": sha256_file(archive),
            },
            "files": files,
        },
    )
    owner = username()
    metadata = _dataset_metadata(
        owner,
        BENCHMARK_CODE_SLUG,
        "ExamGuard research code snapshot",
        "Versioned analysis code for public benchmark execution",
        (
            "Private repository code snapshot used only to execute licensed public benchmarks. "
            "It contains no student answers, activity events, labels, or credentials. The code "
            "is provided for private execution and this metadata grants no additional licence."
        ),
        license_name="other",
    )
    write_json(out_dir / "dataset-metadata.json", metadata)
    return out_dir


def publish_benchmark_code(build_dir: Path, message: str) -> str:
    staged = stage_benchmark_code(build_dir)
    _create_or_version(staged, message)
    return f"{username()}/{BENCHMARK_CODE_SLUG}"


def _create_or_version(staged: Path, message: str) -> None:
    """Create a dataset, or version it only when the slug already exists."""
    created = _kaggle("datasets", "create", "-p", str(staged), "-r", "skip")
    output = (created.stdout + created.stderr).lower()
    if created.returncode == 0 and "already in use" not in output:
        sys.stdout.write(created.stdout)
        return
    conflict = any(marker in output for marker in ("already in use", "409", "conflict"))
    if not conflict:
        sys.stderr.write(created.stdout)
        sys.stderr.write(created.stderr)
        raise SystemExit(f"kaggle datasets create failed with {created.returncode}")
    _run("datasets", "version", "-p", str(staged), "-m", message, "-r", "skip")


def publish_dataset(data_dir: Path, build_dir: Path, message: str) -> str:
    staged = stage_dataset(data_dir, build_dir)
    _create_or_version(staged, message)
    return f"{username()}/{DATASET_SLUG}"


def publish_models(models_dir: Path, build_dir: Path, message: str) -> str:
    """Upload the trained joblib artifacts as a private model dataset."""
    artifacts = sorted(models_dir.glob("*.joblib"))
    if not artifacts:
        raise SystemExit(f"no .joblib artifacts in {models_dir}; run app.training.train first")
    build_dir.mkdir(parents=True, exist_ok=True)
    for artifact in artifacts:
        metadata_path = models_dir / f"{artifact.stem}.meta.json"
        if not metadata_path.exists():
            raise SystemExit(f"{metadata_path} is missing")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        validate_no_forbidden_fields(metadata)
        if metadata.get("synthetic") is not True:
            raise SystemExit("only synthetic production models may use this publishing path")
        shutil.copy2(artifact, build_dir / artifact.name)
        shutil.copy2(metadata_path, build_dir / metadata_path.name)
    card = models_dir / "MODEL_CARD.md"
    if not card.exists():
        raise SystemExit(f"{card} is missing")
    shutil.copy2(card, build_dir / card.name)
    split_files = sorted(models_dir.glob("*_fusion.splits.json"))
    for path in split_files:
        shutil.copy2(path, build_dir / path.name)

    owner = username()
    metadata = _dataset_metadata(
        owner,
        MODELS_SLUG,
        "ExamGuard fusion models",
        "Calibrated pair and incident fusion artifacts with metadata and model card",
        (
            "Trained on synthetic cohorts only. The score is a review priority, not a "
            "probability of misconduct. Keep MODEL_CARD.md with every artifact."
        ),
    )
    (build_dir / "dataset-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    write_environment(build_dir / "environment.json")
    write_environment_lock(build_dir / "environment-lock.txt")
    for name in ("requirements.txt", "requirements-research.txt"):
        shutil.copy2(AI_ROOT / name, build_dir / name)
    bundle_artifacts = {
        "dataset-metadata.json": "metadata",
        "environment.json": "environment",
        "environment-lock.txt": "requirements",
        "requirements.txt": "requirements",
        "requirements-research.txt": "requirements",
        card.name: "model_card",
    }
    for artifact in artifacts:
        bundle_artifacts[artifact.name] = "model"
        bundle_artifacts[f"{artifact.stem}.meta.json"] = "metadata"
    for path in split_files:
        bundle_artifacts[path.name] = "split"
    finalize_bundle(build_dir, bundle_artifacts)
    verify_bundle(build_dir)
    _create_or_version(build_dir, message)
    return f"{owner}/{MODELS_SLUG}"


def publish_notebook(dataset_ref: str, build_dir: Path) -> str:
    owner = username()
    build_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(NOTEBOOK_TEMPLATE, build_dir / "train_fusion.ipynb")
    metadata = {
        "id": f"{owner}/{NOTEBOOK_SLUG}",
        "title": "ExamGuard train fusion",
        "code_file": "train_fusion.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": False,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": [dataset_ref],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    (build_dir / "kernel-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    _run("kernels", "push", "-p", str(build_dir))
    return f"{owner}/{NOTEBOOK_SLUG}"


def publish_benchmark_notebook(code_dataset_ref: str, build_dir: Path) -> str:
    owner = username()
    build_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BENCHMARK_NOTEBOOK_TEMPLATE, build_dir / "paws_benchmark.ipynb")
    metadata = {
        "id": f"{owner}/{BENCHMARK_NOTEBOOK_SLUG}",
        "title": "ExamGuard PAWS benchmark",
        "code_file": "paws_benchmark.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": [PAWS_DATASET, code_dataset_ref],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    write_json(build_dir / "kernel-metadata.json", metadata)
    _run("kernels", "push", "-p", str(build_dir))
    return f"{owner}/{BENCHMARK_NOTEBOOK_SLUG}"


def publish_external_notebook(code_dataset_ref: str, build_dir: Path, *, gpu: bool = False) -> str:
    """Push the combined external-benchmark notebook (public data + private code snapshot)."""
    owner = username()
    build_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(EXTERNAL_NOTEBOOK_TEMPLATE, build_dir / "external_benchmarks.ipynb")
    metadata = {
        "id": f"{owner}/{EXTERNAL_NOTEBOOK_SLUG}",
        "title": "ExamGuard external benchmarks",
        "code_file": "external_benchmarks.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": gpu,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": [*EXTERNAL_PUBLIC_DATASETS, code_dataset_ref],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    write_json(build_dir / "kernel-metadata.json", metadata)
    _run("kernels", "push", "-p", str(build_dir))
    return f"{owner}/{EXTERNAL_NOTEBOOK_SLUG}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Kaggle publishing helpers")
    parser.add_argument(
        "command",
        choices=[
            "dataset",
            "models",
            "notebook",
            "benchmark-code",
            "benchmark-notebook",
            "external-notebook",
            "whoami",
        ],
    )
    parser.add_argument("--data", type=Path, default=AI_ROOT / "data")
    parser.add_argument("--models", type=Path, default=AI_ROOT / "models")
    parser.add_argument("--build", type=Path, default=AI_ROOT / "build" / "kaggle")
    parser.add_argument("--dataset", default=None, help="dataset ref for the notebook")
    parser.add_argument("--code-dataset", default=None, help="research-code dataset ref for the benchmark notebook")
    parser.add_argument("--message", default="refresh synthetic training rows")
    parser.add_argument("--gpu", action="store_true", help="request a GPU for external-notebook")
    args = parser.parse_args()

    if args.command == "whoami":
        print(username())
    elif args.command == "dataset":
        print(publish_dataset(args.data, args.build / "dataset", args.message))
    elif args.command == "models":
        print(publish_models(args.models, args.build / "models", args.message))
    elif args.command == "benchmark-code":
        print(publish_benchmark_code(args.build / "benchmark-code", args.message))
    elif args.command == "external-notebook":
        if not args.code_dataset:
            raise SystemExit("--code-dataset <owner>/<slug> is required")
        print(publish_external_notebook(args.code_dataset, args.build / "external-notebook", gpu=args.gpu))
    elif args.command == "benchmark-notebook":
        if not args.code_dataset:
            raise SystemExit("--code-dataset <owner>/<slug> is required")
        print(publish_benchmark_notebook(args.code_dataset, args.build / "benchmark-notebook"))
    else:
        if not args.dataset:
            raise SystemExit("--dataset <owner>/<slug> is required")
        print(publish_notebook(args.dataset, args.build / "notebook"))


if __name__ == "__main__":
    main()
