from __future__ import annotations

import json
import tarfile
from types import SimpleNamespace

import pytest

from app.research.tracking import verify_bundle
from app.training import kaggle_publish
from app.training.export import export_dataset


def test_stage_dataset_requires_governed_synthetic_provenance(tmp_path, monkeypatch):
    data = tmp_path / "data"
    export_dataset(data, pair_cohorts=2, incident_cohorts=2, seed=3)
    monkeypatch.setattr(kaggle_publish, "username", lambda: "test-owner")
    staged = kaggle_publish.stage_dataset(data, tmp_path / "staged")
    assert (staged / "research-manifest.json").exists()
    assert (staged / "requirements.txt").exists()
    assert (staged / "requirements-research.txt").exists()
    assert (staged / "code.tar.gz").exists()
    metadata = json.loads((staged / "dataset-metadata.json").read_text(encoding="utf-8"))
    assert metadata["isPrivate"] is True


def test_publish_models_emits_verified_bundle_without_uploading(tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    (models / "pair_fusion.joblib").write_bytes(b"model")
    (models / "pair_fusion.meta.json").write_text(
        json.dumps({"synthetic": True, "kind": "pair"}), encoding="utf-8"
    )
    (models / "pair_fusion.splits.json").write_text(
        json.dumps({"trainRowIds": [], "testRowIds": []}), encoding="utf-8"
    )
    (models / "MODEL_CARD.md").write_text("# Synthetic model\n", encoding="utf-8")
    monkeypatch.setattr(kaggle_publish, "username", lambda: "test-owner")
    uploaded = []
    monkeypatch.setattr(kaggle_publish, "_create_or_version", lambda path, message: uploaded.append(path))
    reference = kaggle_publish.publish_models(models, tmp_path / "build", "test")
    assert reference == "test-owner/examguard-fusion-models"
    assert uploaded == [tmp_path / "build"]
    bundle = verify_bundle(tmp_path / "build")
    assert {entry["role"] for entry in bundle["artifacts"]} == {
        "model", "metadata", "split", "model_card", "environment", "requirements"
    }
    assert (tmp_path / "build" / "environment-lock.txt").exists()


def test_publish_models_rejects_non_synthetic_metadata(tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    (models / "pair_fusion.joblib").write_bytes(b"model")
    (models / "pair_fusion.meta.json").write_text(
        json.dumps({"synthetic": False}), encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="only synthetic"):
        kaggle_publish.publish_models(models, tmp_path / "build", "test")


def test_create_or_version_does_not_mask_authentication_failure(monkeypatch):
    monkeypatch.setattr(
        kaggle_publish,
        "_kaggle",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="unauthorized"),
    )
    versions = []
    monkeypatch.setattr(kaggle_publish, "_run", lambda *args, **kwargs: versions.append(args))
    with pytest.raises(SystemExit, match="datasets create failed"):
        kaggle_publish._create_or_version(None, "test")
    assert versions == []


def test_stage_benchmark_code_is_private_hash_bound_and_contains_no_data(tmp_path, monkeypatch):
    monkeypatch.setattr(kaggle_publish, "username", lambda: "test-owner")
    staged = kaggle_publish.stage_benchmark_code(tmp_path / "staged")
    manifest = json.loads((staged / "code-manifest.json").read_text(encoding="utf-8"))
    archive = staged / manifest["archive"]["file"]
    assert manifest["archive"]["sha256"] == kaggle_publish.sha256_file(archive)
    assert manifest["archive"]["bytes"] == archive.stat().st_size
    assert any(item["path"] == "research/run_benchmark.py" for item in manifest["files"])
    with tarfile.open(archive) as bundle:
        names = bundle.getnames()
    assert "app/research/run_benchmark.py" in names
    assert not any(name.endswith((".pyc", ".env", "kaggle.json")) for name in names)
    assert not any("/data/" in name or "/models/" in name for name in names)
    for name in ("requirements.txt", "requirements-research.txt", "requirements-semantic.txt"):
        assert (staged / name).is_file()
    metadata = json.loads((staged / "dataset-metadata.json").read_text(encoding="utf-8"))
    assert metadata["isPrivate"] is True
    assert metadata["licenses"] == [{"name": "other"}]


def test_publish_benchmark_notebook_uses_public_paws_and_verified_code_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(kaggle_publish, "username", lambda: "test-owner")
    pushed = []
    monkeypatch.setattr(kaggle_publish, "_run", lambda *args, **kwargs: pushed.append(args))
    reference = kaggle_publish.publish_benchmark_notebook(
        "test-owner/examguard-research-code", tmp_path / "build"
    )
    assert reference == "test-owner/examguard-paws-benchmark"
    assert pushed == [("kernels", "push", "-p", str(tmp_path / "build"))]
    metadata = json.loads((tmp_path / "build" / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is True
    assert metadata["enable_internet"] is True
    assert metadata["dataset_sources"] == [
        kaggle_publish.PAWS_DATASET,
        "test-owner/examguard-research-code",
    ]
    notebook = json.loads((tmp_path / "build" / "paws_benchmark.ipynb").read_text(encoding="utf-8"))
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            source = cell["source"]
            compile("".join(source) if isinstance(source, list) else source, "paws_benchmark.ipynb", "exec")


def test_publish_external_notebook_attaches_public_data_and_code_only(tmp_path, monkeypatch):
    monkeypatch.setattr(kaggle_publish, "username", lambda: "test-owner")
    pushed = []
    monkeypatch.setattr(kaggle_publish, "_run", lambda *args, **kwargs: pushed.append(args))
    reference = kaggle_publish.publish_external_notebook(
        "test-owner/examguard-research-code", tmp_path / "build"
    )
    assert reference == "test-owner/examguard-external-benchmarks"
    assert pushed == [("kernels", "push", "-p", str(tmp_path / "build"))]
    metadata = json.loads((tmp_path / "build" / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is False
    assert metadata["dataset_sources"] == [
        *kaggle_publish.EXTERNAL_PUBLIC_DATASETS,
        "test-owner/examguard-research-code",
    ]
    notebook = json.loads((tmp_path / "build" / "external_benchmarks.ipynb").read_text(encoding="utf-8"))
    sources = []
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            source = cell["source"]
            source = "".join(source) if isinstance(source, list) else source
            compile(source, "external_benchmarks.ipynb", "exec")
            sources.append(source)
    joined = "\n".join(sources)
    for study in ("paws", "paws-x-minilm", "paws-x-multilingual", "semeval", "null-workload", "gutenberg"):
        assert f'"{study}"' in joined
