from __future__ import annotations

import csv
import json
from itertools import combinations

import numpy as np
import pytest

from app.features import semantic
from app.features.lexical import fit_pairwise_index, pairwise_similarity
from app.research import run_benchmark
from app.research.adapters.paws import PAWS_FILES, load_paws
from app.research.provenance import sha256_file
from app.research.schema import ResearchManifest
from app.research.tracking import verify_bundle


def _write_fixture(tmp_path, rows):
    data = tmp_path / "paws"
    data.mkdir(parents=True)
    hashes = {}
    for split, filename in PAWS_FILES.items():
        path = data / filename
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["id", "sentence1", "sentence2", "label"])
            writer.writeheader()
            for source_id, sentence_a, sentence_b, label in rows[split]:
                writer.writerow(
                    {
                        "id": source_id,
                        "sentence1": sentence_a,
                        "sentence2": sentence_b,
                        "label": label,
                    }
                )
        hashes[split] = sha256_file(path)
    return data, hashes


def _rows():
    return {
        "TRAIN": [
            ("t1", "Alpha records the committed value.", "Alpha stores the committed value.", 1),
            ("t2", "Alpha records the committed value.", "Beta describes a different event.", 0),
            ("t3", "Alpha stores the committed value.", "Alpha records the committed value.", 1),
            ("t4", "Gamma writes a cache entry.", "Delta reads a cache entry.", 0),
            ("t5", "Delta reads a cache entry.", "Gamma writes a cache entry.", 1),
            ("t6", "tiny", "A short sentence is excluded.", 0),
        ],
        "VALIDATION": [
            ("v1", "Epsilon preserves the original order.", "Epsilon keeps the original order.", 1),
            ("v2", "Zeta changes the visible color.", "Eta changes the audible volume.", 0),
        ],
        "TEST": [
            ("e1", "Theta records a durable commit.", "Theta stores a durable commit.", 1),
            ("e2", "Iota updates a counter.", "Kappa deletes a document.", 0),
        ],
    }


def test_paws_preserves_splits_and_excludes_ambiguous_duplicates(tmp_path):
    data, hashes = _write_fixture(tmp_path, _rows())
    dataset = load_paws(data, expected_hashes=hashes)
    assert dataset.audit["duplicateRowsRemoved"] == 1
    assert dataset.audit["conflictingLabelGroups"] == 1
    assert dataset.audit["shortSentenceRows"] == 1
    assert dataset.audit["excludedRows"] == 4
    assert dataset.audit["scorableRows"] == 6
    assert dataset.audit["officialSplitRows"] == {"TRAIN": 2, "VALIDATION": 2, "TEST": 2}
    assert dataset.audit["exclusionReasons"] == {
        "DUPLICATE_PAIR": 1,
        "CONFLICTING_DUPLICATE_LABELS": 2,
        "SHORT_SENTENCE": 1,
    }
    assert dataset.provenance["license"] == "CC0-1.0"
    assert set(dataset.provenance["files"]) == set(PAWS_FILES)


def test_paws_rejects_checksum_mismatch_and_cross_split_sentences(tmp_path):
    data, _ = _write_fixture(tmp_path, _rows())
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_paws(data, expected_hashes={split: "0" * 64 for split in PAWS_FILES})

    shared = {
        "TRAIN": [("t1", "Shared sentence appears here.", "Another training sentence.", 1)],
        "VALIDATION": [("v1", "Validation sentence is distinct.", "Another validation sentence.", 0)],
        "TEST": [("e1", "Shared sentence appears here.", "A separate testing sentence.", 0)],
    }
    data, hashes = _write_fixture(tmp_path / "shared", shared)
    dataset = load_paws(data, expected_hashes=hashes)
    assert [pair.source_id for pair in dataset.pairs] == ["v1"]
    assert dataset.audit["crossSplitSharedSentenceRows"] == 2
    assert dataset.audit["exclusionReasons"] == {"SHARED_SENTENCE_ACROSS_SPLITS": 2}


def test_sparse_lexical_pair_index_matches_shared_dense_scores():
    texts = [
        "A write ahead log records commits.",
        "A WAL stores committed records.",
        "Browsers schedule event driven work.",
        "The color of the interface changed.",
    ]
    dense, backend = pairwise_similarity(texts)
    index = fit_pairwise_index(texts)
    pairs = list(combinations(range(len(texts)), 2))
    scores = index.score([(texts[left], texts[right]) for left, right in pairs])
    assert backend == index.backend == "tfidf"
    assert scores == pytest.approx([dense[left][right] for left, right in pairs])


def test_semantic_encoding_uses_shared_normalization_and_keeps_invalid_rows_zero(monkeypatch):
    class FakeModel:
        def encode(self, texts, normalize_embeddings, batch_size):
            assert normalize_embeddings is True
            return np.asarray([[1.0, 0.0] for _ in texts])

    monkeypatch.setattr(semantic, "_load_model", lambda: FakeModel())
    embeddings, state = semantic.encode_texts(["Valid sentence one.", "tiny", "Valid sentence two."])
    assert state == "sbert"
    assert embeddings[1].tolist() == [0.0, 0.0]
    dense, dense_state = semantic.pairwise_similarity(["Valid sentence one.", "tiny", "Valid sentence two."])
    assert dense_state == "sbert"
    assert dense[0][2] == pytest.approx(1.0)
    assert dense[0][1] == 0.0


def test_paws_benchmark_emits_verified_aggregate_only_bundle(tmp_path, monkeypatch):
    data, hashes = _write_fixture(tmp_path, _rows())
    monkeypatch.setattr(run_benchmark, "PAWS_EXPECTED_SHA256", hashes)
    monkeypatch.setattr(run_benchmark, "semantic_scores", lambda pairs: ([0.75] * len(pairs), "sbert"))
    out = tmp_path / "report"
    result = run_benchmark.run_paws_benchmark(data, out, bootstrap_iterations=0)
    bundle = verify_bundle(out)
    assert len(bundle["artifacts"]) == 8
    assert set(result["methods"]) == {
        "lexical", "semantic", "combined", "logistic_lexical", "logistic", "prevalence", "random"
    }
    assert all(value["status"] == "EVALUATED" for value in result["methods"].values())
    assert all(value["thresholdSource"].startswith("VALIDATION") for value in result["methods"].values())

    metrics_text = (out / "metrics.json").read_text(encoding="utf-8")
    card = (out / "MODEL_CARD.md").read_text(encoding="utf-8")
    assert "Alpha records the committed value." not in metrics_text + card
    manifest = ResearchManifest.model_validate_json((out / "research-manifest.json").read_text(encoding="utf-8"))
    assert manifest.intendedUse == "PUBLIC_BENCHMARK"
    assert manifest.rowCount == 10
    assert manifest.scorableCount == 6
    assert manifest.unscorableCount == 4
    assert manifest.exclusionReasons == {
        "DUPLICATE_PAIR": 1,
        "CONFLICTING_DUPLICATE_LABELS": 2,
        "SHORT_SENTENCE": 1,
    }
    split = json.loads((out / "split.json").read_text(encoding="utf-8"))
    assert split["splitBy"] == "official"
    assert split["externalRowIds"] == []


def test_paws_benchmark_reports_missing_semantics_without_faking_ablation(tmp_path, monkeypatch):
    data, hashes = _write_fixture(tmp_path, _rows())
    monkeypatch.setattr(run_benchmark, "PAWS_EXPECTED_SHA256", hashes)
    monkeypatch.setattr(run_benchmark, "semantic_scores", lambda pairs: (None, "unavailable"))
    out = tmp_path / "report"
    result = run_benchmark.run_paws_benchmark(data, out, bootstrap_iterations=0)
    assert result["methods"]["lexical"]["status"] == "EVALUATED"
    assert result["methods"]["semantic"]["status"] == "UNAVAILABLE"
    assert result["methods"]["combined"]["status"] == "UNAVAILABLE"
    assert result["methods"]["logistic"]["status"] == "UNAVAILABLE"
    assert result["methods"]["logistic_lexical"]["status"] == "EVALUATED"
    verify_bundle(out)
