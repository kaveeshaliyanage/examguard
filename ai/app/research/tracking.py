"""Local-first experiment tracking and checksummed research bundles."""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .provenance import sha256_file, sha256_value
from .schema import validate_no_forbidden_fields

ARTIFACT_ROLES = {
    "model": {".joblib"},
    "metadata": {".json"},
    "metrics": {".json"},
    "split": {".json"},
    "model_card": {".md"},
    "provenance": {".json"},
    "environment": {".json"},
    "requirements": {".txt"},
}


def code_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def environment_info() -> dict:
    packages = {}
    for name in ("numpy", "scikit-learn", "joblib", "pydantic", "fastapi", "mlflow"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": packages,
    }


def write_json(path: Path, value: Any) -> None:
    validate_no_forbidden_fields(value)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _validate_json_artifact(path: Path) -> None:
    if path.suffix.lower() == ".json":
        validate_no_forbidden_fields(json.loads(path.read_text(encoding="utf-8")))


def finalize_bundle(bundle_dir: Path, artifacts: dict[str, str]) -> dict:
    bundle_dir = bundle_dir.resolve()
    bundle_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, role in sorted(artifacts.items()):
        if Path(name).name != name or role not in ARTIFACT_ROLES:
            raise ValueError("bundle artifacts require a plain filename and approved role")
        path = bundle_dir / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"bundle artifact is missing or unsafe: {name}")
        if path.suffix.lower() not in ARTIFACT_ROLES[role]:
            raise ValueError(f"artifact role {role} does not allow {path.suffix}")
        _validate_json_artifact(path)
        entries.append(
            {
                "name": name,
                "role": role,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    manifest = {
        "schemaVersion": "1.0",
        "artifacts": entries,
        "sha256": sha256_value(entries),
    }
    write_json(bundle_dir / "bundle.json", manifest)
    return manifest


def verify_bundle(bundle_dir: Path) -> dict:
    bundle_dir = bundle_dir.resolve()
    path = bundle_dir / "bundle.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schemaVersion") != "1.0":
        raise ValueError("unsupported bundle schema")
    expected = manifest["artifacts"]
    if sha256_value(expected) != manifest.get("sha256"):
        raise ValueError("bundle checksum does not match its artifact list")
    expected_names = {entry["name"] for entry in expected}
    actual_names = {item.name for item in bundle_dir.iterdir() if item.name != "bundle.json"}
    if actual_names != expected_names:
        raise ValueError("bundle files do not match the declared artifact list")
    for entry in expected:
        name = entry["name"]
        role = entry["role"]
        if Path(name).name != name or role not in ARTIFACT_ROLES:
            raise ValueError("bundle contains an unsafe artifact declaration")
        if Path(name).suffix.lower() not in ARTIFACT_ROLES[role]:
            raise ValueError("bundle artifact role does not allow its file type")
        artifact = bundle_dir / name
        if artifact.is_symlink() or sha256_file(artifact) != entry["sha256"]:
            raise ValueError(f"bundle artifact checksum mismatch: {entry['name']}")
        _validate_json_artifact(artifact)
        if artifact.stat().st_size != entry["bytes"]:
            raise ValueError(f"bundle artifact size mismatch: {entry['name']}")
    return manifest


def _numeric_metrics(value: Any, prefix: str = "") -> dict[str, float]:
    validate_no_forbidden_fields(value)
    metrics = {}
    if isinstance(value, dict):
        for key, item in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(item, dict):
                metrics.update(_numeric_metrics(item, name))
            elif isinstance(item, (int, float)) and not isinstance(item, bool):
                metrics[name] = float(item)
    return metrics


@contextmanager
def tracked_run(
    name: str,
    *,
    params: dict[str, Any] | None = None,
    tags: dict[str, str] | None = None,
    tracking_dir: Path | None = None,
    experiment: str = "examguard-research",
) -> Iterator[str]:
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    try:
        import mlflow
    except ImportError as error:
        raise RuntimeError(
            "MLflow is required for --track; install ai/requirements-research.txt"
        ) from error
    params = params or {}
    tags = tags or {}
    validate_no_forbidden_fields(params)
    validate_no_forbidden_fields(tags)
    directory = (tracking_dir or Path("mlruns")).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(directory.as_uri())
    mlflow.set_experiment(experiment)
    run_tags = {key: str(value) for key, value in tags.items()}
    commit = code_commit()
    if commit:
        run_tags["codeCommit"] = commit
    run_tags["python"] = platform.python_version()
    with mlflow.start_run(run_name=name) as run:
        mlflow.log_params({key: str(value) for key, value in params.items()})
        mlflow.set_tags(run_tags)
        yield run.info.run_id


def log_metrics(metrics: dict) -> None:
    import mlflow

    values = _numeric_metrics(metrics)
    if values:
        mlflow.log_metrics(values)


def log_bundle(bundle_dir: Path) -> None:
    import mlflow

    verify_bundle(bundle_dir)
    mlflow.log_artifacts(str(bundle_dir.resolve()), artifact_path="bundle")


def write_environment(path: Path) -> None:
    write_json(path, environment_info())


def write_environment_lock(path: Path) -> None:
    packages = [
        f"{distribution.metadata['Name']}=={distribution.version}"
        for distribution in importlib.metadata.distributions()
        if distribution.metadata["Name"] and distribution.version
    ]
    path.write_text(
        "".join(f"{package}\n" for package in sorted(packages, key=str.casefold)),
        encoding="utf-8",
    )


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Verify a checksummed research artifact bundle")
    parser.add_argument("command", choices=["verify"])
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    manifest = verify_bundle(args.bundle)
    print(json.dumps({"schemaVersion": manifest["schemaVersion"], "sha256": manifest["sha256"], "artifacts": len(manifest["artifacts"])}))


if __name__ == "__main__":
    main()
