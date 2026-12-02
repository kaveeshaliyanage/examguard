from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace

import pytest

from app.research.tracking import (
    environment_info,
    finalize_bundle,
    log_metrics,
    tracked_run,
    verify_bundle,
    write_environment_lock,
    write_json,
)


def test_bundle_checksums_verify_and_reject_tampering(tmp_path):
    write_json(tmp_path / "metrics.json", {"averagePrecision": 0.75})
    (tmp_path / "model.joblib").write_bytes(b"model")
    manifest = finalize_bundle(tmp_path, {"metrics.json": "metrics", "model.joblib": "model"})
    assert verify_bundle(tmp_path) == manifest
    assert manifest["sha256"]
    (tmp_path / "model.joblib").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        verify_bundle(tmp_path)


def test_bundle_rejects_raw_rows_and_forbidden_json_fields(tmp_path):
    (tmp_path / "rows.jsonl").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not allow"):
        finalize_bundle(tmp_path, {"rows.jsonl": "metrics"})
    (tmp_path / "metrics.json").write_text('{"token": "secret"}', encoding="utf-8")
    with pytest.raises(ValueError, match="forbidden research field"):
        finalize_bundle(tmp_path, {"metrics.json": "metrics"})


def test_environment_record_has_no_credentials():
    record = environment_info()
    assert record["python"]
    assert "numpy" in record["packages"]
    assert "token" not in json.dumps(record).lower()


def test_environment_lock_records_only_package_pins(tmp_path):
    path = tmp_path / "environment-lock.txt"
    write_environment_lock(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines
    assert lines == sorted(lines, key=str.casefold)
    assert all(line.count("==") == 1 for line in lines)
    assert any(line.lower().startswith("numpy==") for line in lines)
    assert "KAGGLE_" not in path.read_text(encoding="utf-8")
    assert "username" not in path.read_text(encoding="utf-8").lower()


def test_tracking_logs_only_aggregate_metrics_and_safe_params(tmp_path, monkeypatch):
    calls = SimpleNamespace(params={}, tags={}, metrics={}, artifacts=[])

    class Run:
        info = SimpleNamespace(run_id="run-1")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake = SimpleNamespace(
        set_tracking_uri=lambda uri: calls.__setattr__("uri", uri),
        set_experiment=lambda name: calls.__setattr__("experiment", name),
        start_run=lambda **kwargs: Run(),
        log_params=lambda values: calls.__setattr__("params", values),
        set_tags=lambda values: calls.__setattr__("tags", values),
        log_metrics=lambda values: calls.__setattr__("metrics", values),
        log_artifacts=lambda path, artifact_path: calls.artifacts.append((path, artifact_path)),
    )
    monkeypatch.setitem(sys.modules, "mlflow", fake)
    monkeypatch.delenv("MLFLOW_ALLOW_FILE_STORE", raising=False)
    with tracked_run("test", params={"seed": 7}, tags={"intendedUse": "PUBLIC_BENCHMARK"}, tracking_dir=tmp_path):
        log_metrics({"ranking": {"averagePrecision": 0.8}, "note": "not logged"})
    assert os.environ["MLFLOW_ALLOW_FILE_STORE"] == "true"
    assert calls.params == {"seed": "7"}
    assert calls.tags["intendedUse"] == "PUBLIC_BENCHMARK"
    assert calls.metrics == {"ranking.averagePrecision": 0.8}
    assert calls.uri.startswith("file:///")
    with pytest.raises(ValueError, match="forbidden research field"):
        log_metrics({"nested": {"apiKey": "secret"}})
    with pytest.raises(ValueError, match="forbidden research field"):
        with tracked_run("bad", params={"token": "secret"}, tracking_dir=tmp_path):
            pass
