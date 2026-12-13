from __future__ import annotations

import csv
import json
import random

import pytest

from app.research import authorship_benchmark, null_workload, run_benchmark
from app.research.adapters import pawsx, semeval
from app.research.pair_benchmark import acceptance_by_category, evaluate_methods
from app.research.provenance import build_manifest, ensure_kaggle_allowed, sha256_file
from app.research.tracking import verify_bundle

COLUMNS = [
    "",
    "Question_ID",
    "Question_Text",
    "Reference_Answer_ID",
    "Reference_Answer_Text",
    "Student_Answer_ID",
    "Student_Answer_Text",
    "Student_Answer_Accuracy",
]
SECRET_ANSWER = "Magnets attract iron because unpaired electrons align"


def _pair_rows(split, count, *, semantic=True, seed=0):
    rng = random.Random(f"{split}-{seed}")
    rows = []
    for index in range(count):
        label = index % 2
        lexical = min(1.0, max(0.0, 0.3 + 0.4 * label + rng.uniform(-0.25, 0.25)))
        rows.append(
            {
                "unitId": f"{split}-{index}",
                "cohort": f"group-{index % 7}",
                "label": label,
                "labelCategory": "correct" if label else ("contradictory" if index % 4 == 0 else "irrelevant"),
                "answerLengthBand": "short" if index % 3 else "long",
                "subject": "A" if index % 2 else "B",
                "features": {"lexical": lexical, "semantic": lexical if semantic else 0.0},
                "semanticAvailable": semantic,
                "scorable": True,
            }
        )
    return rows


def test_learned_fusion_uses_training_rows_only():
    train = _pair_rows("train", 80)
    validation = _pair_rows("validation", 40)
    test = _pair_rows("test", 60)
    flipped = [dict(row, label=1 - row["label"]) for row in test]
    first = evaluate_methods(train, validation, {"TEST": test}, seed=7, bootstrap_iterations=0)
    second = evaluate_methods(train, validation, {"TEST": flipped}, seed=7, bootstrap_iterations=0)
    for method in ("logistic", "logistic_lexical"):
        assert first[method]["model"] == second[method]["model"]
        assert first[method]["model"]["fittedOn"] == "TRAIN rows only"
        assert first[method]["validation"]["selectedThreshold"] == second[method]["validation"]["selectedThreshold"]
        assert first[method]["test"]["ranking"]["calibration"]["brier"] is not None


def test_semantic_methods_are_unavailable_without_fabricated_scores():
    methods = evaluate_methods(
        _pair_rows("train", 40, semantic=False),
        _pair_rows("validation", 20, semantic=False),
        {"TEST": _pair_rows("test", 20, semantic=False)},
        seed=7,
        bootstrap_iterations=0,
    )
    assert methods["semantic"]["status"] == "UNAVAILABLE"
    assert methods["combined"]["status"] == "UNAVAILABLE"
    assert methods["logistic"]["status"] == "UNAVAILABLE"
    assert methods["logistic_lexical"]["status"] == "EVALUATED"


def test_acceptance_by_category_counts_threshold_hits():
    rows = [{"labelCategory": "contradictory"}, {"labelCategory": "contradictory"}, {"labelCategory": "correct"}]
    result = acceptance_by_category(rows, [0.9, 0.1, 0.8], 0.5, "labelCategory")
    assert result["contradictory"] == {"rows": 2, "acceptedAtValidationThreshold": 1, "acceptanceRate": 0.5}
    assert result["correct"]["acceptanceRate"] == 1.0


def test_reviewed_licence_allows_only_aggregate_public_benchmarks():
    def manifest(license, use):
        return build_manifest(
            dataset_id="x",
            intended_use=use,
            source="s",
            license=license,
            dataset_version="v",
            rows=[{"unitId": "a", "label": 0, "scorable": True}],
            feature_order=["lexical"],
            code_commit=None,
            config={},
            split_manifest={"sha256": "0"},
            group_fields=["cohort"],
            semantic_backend="none",
            semantic_model=None,
            score_caps={},
            warning="w",
        )

    ensure_kaggle_allowed(manifest("DbCL-1.0", "PUBLIC_BENCHMARK"))
    with pytest.raises(ValueError):
        ensure_kaggle_allowed(manifest("DbCL-1.0", "SYNTHETIC_REGRESSION"))
    with pytest.raises(ValueError):
        ensure_kaggle_allowed(manifest("proprietary", "PUBLIC_BENCHMARK"))


# --- SemEval -------------------------------------------------------------------------------


def _semeval_answer(question, student, text, label):
    module, number = question.split("_")
    return {
        "Question_ID": question,
        "Question_Text": f"Question {question}?",
        "Reference_Answer_ID": f"{question}-a1",
        "Reference_Answer_Text": "Iron is attracted by a magnet because it is magnetic.",
        "Student_Answer_ID": f"{module}.{number}.{student}.1",
        "Student_Answer_Text": text,
        "Student_Answer_Accuracy": label,
    }


def _semeval_fixture(tmp_path, *, leak=False):
    texts = [
        (SECRET_ANSWER, "correct"),
        ("The magnet pulls the iron nail towards it strongly", "correct"),
        ("Wood is not attracted because it is not a metal at all", "contradictory"),
        ("I think it is because of gravity pulling things down", "irrelevant"),
        ("short", "irrelevant"),
    ]
    files = {
        "TRAIN": [
            _semeval_answer(f"{module}_{q}", str(100 + s), *texts[(s + q) % len(texts)])
            for module in ("ME", "PS")
            for q in range(1, 6)
            for s in range(8)
        ],
        "TEST_UNSEEN_ANSWERS": [
            _semeval_answer(f"ME_{q}", str(300 + s), *texts[s % len(texts)]) for q in (1, 2) for s in range(5)
        ],
        "TEST_UNSEEN_QUESTIONS": [
            _semeval_answer("ME_1" if leak else "ME_9", str(400 + s), *texts[s % len(texts)]) for s in range(10)
        ],
        "TEST_UNSEEN_DOMAINS": [
            _semeval_answer(f"WA_{q}", str(500 + s), *texts[(s + q) % len(texts)]) for q in (1, 2, 3) for s in range(12)
        ],
    }
    data = tmp_path / "semeval"
    data.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for split, filename in semeval.SEMEVAL_FILES.items():
        path = data / filename
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            for index, row in enumerate(files[split]):
                writer.writerow({"": index, **row})
        hashes[split] = sha256_file(path)
    return data, hashes


def test_semeval_validation_is_question_grouped_and_tests_are_audited(tmp_path):
    data, hashes = _semeval_fixture(tmp_path)
    dataset = semeval.load_semeval(data, expected_hashes=hashes)
    by_split = {}
    for answer in dataset.answers:
        by_split.setdefault(answer.split, set()).add(answer.question_id)
    assert by_split["TRAIN"].isdisjoint(by_split["VALIDATION"])
    assert by_split["TEST_UNSEEN_QUESTIONS"].isdisjoint(by_split["TRAIN"] | by_split["VALIDATION"])
    assert dataset.audit["exclusionReasons"] == {"SHORT_ANSWER": dataset.audit["excludedRows"]}
    assert all(answer.label == int(answer.label_category == "correct") for answer in dataset.answers)

    leaky, leaky_hashes = _semeval_fixture(tmp_path / "leak", leak=True)
    with pytest.raises(ValueError, match="shares questions"):
        semeval.load_semeval(leaky, expected_hashes=leaky_hashes)
    with pytest.raises(ValueError, match="checksum"):
        semeval.load_semeval(data, expected_hashes={split: "0" * 64 for split in hashes})


def test_semeval_benchmark_bundle_is_aggregate_only(tmp_path, monkeypatch):
    data, hashes = _semeval_fixture(tmp_path)
    monkeypatch.setattr(run_benchmark, "SEMEVAL_EXPECTED_SHA256", hashes)
    monkeypatch.setattr(run_benchmark, "semantic_scores", lambda pairs: (None, "unavailable"))
    out = tmp_path / "report"
    result = run_benchmark.run_semeval_benchmark(data, out, bootstrap_iterations=0)
    verify_bundle(out)
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert set(metrics["methods"]["lexical"]["tests"]) == set(semeval.TEST_SPLITS)
    assert "contradictory" in json.dumps(metrics["hardNegativeAcceptance"])
    everything = "".join(path.read_text(encoding="utf-8") for path in out.iterdir() if path.suffix in {".json", ".md"})
    assert SECRET_ANSWER not in everything
    assert result["methods"]["semantic"]["status"] == "UNAVAILABLE"


# --- PAWS-X --------------------------------------------------------------------------------


def _pawsx_fixture(tmp_path, languages=("en", "zh")):
    import pyarrow as pa
    import pyarrow.parquet as pq

    hashes = {}
    sentences = {
        "en": [("Alpha stores the committed value today.", "Alpha records the committed value today.")],
        "zh": [("阿尔法今天存储已提交的值。", "阿尔法今天记录已提交的值。")],
    }
    for language in languages:
        base_a, base_b = sentences[language][0]
        for split, name in pawsx.PAWSX_SPLITS.items():
            rows = {"id": [], "sentence1": [], "sentence2": [], "label": []}
            for index in range(12):
                rows["id"].append(index + 1)
                rows["sentence1"].append(f"{base_a} {split} {index}")
                rows["sentence2"].append(f"{base_b} {split} {index}" if index % 2 else f"Unrelated {split} text {index} here")
                rows["label"].append(index % 2)
            path = tmp_path / language / f"{name}.parquet"
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.table(rows), path)
            hashes[(language, split)] = sha256_file(path)
    return hashes


def test_pawsx_hash_binding_and_deterministic_training_sample(tmp_path):
    hashes = _pawsx_fixture(tmp_path)
    dataset = pawsx.load_pawsx(tmp_path, languages=("en", "zh"), expected_hashes=hashes)
    assert set(dataset.languages) == {"en", "zh"}
    assert dataset.languages["zh"].pairs[0].unit_id.startswith("pawsx-zh:")
    with pytest.raises(ValueError, match="checksum"):
        pawsx.load_pawsx(tmp_path, languages=("en",), expected_hashes={("en", "TRAIN"): "0" * 64})
    pairs = [pair for pair in dataset.languages["en"].pairs if pair.split == "TRAIN"]
    sample = pawsx.train_sample(pairs, 5, seed=7)
    assert sample == pawsx.train_sample(list(reversed(pairs)), 5, seed=7)
    assert len(sample) == 5


def test_pawsx_benchmark_reports_language_subgroups(tmp_path):
    hashes = _pawsx_fixture(tmp_path / "data")
    out = tmp_path / "report"
    run_benchmark.run_pawsx_benchmark(
        tmp_path / "data",
        out,
        languages=("en", "zh"),
        bootstrap_iterations=0,
        expected_hashes=hashes,
        sample_size=8,
    )
    verify_bundle(out)
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert set(metrics["languages"]) == {"en", "zh"}
    pooled_lexical = metrics["pooled"]["methods"]["lexical"]["tests"]["TEST"]
    assert "language" in pooled_lexical["subgroups"]["fields"]
    assert metrics["languages"]["en"]["trainRowsUsed"] <= 8


# --- null workload -------------------------------------------------------------------------


def test_injection_copies_donor_answers_and_light_edit_is_deterministic():
    students = {str(s): {"Q1": f"answer one from student {s} about magnets", "Q2": f"second answer {s} about iron"} for s in range(10)}
    modified, positives = null_workload.inject(students, level="verbatim", seed=7, cohort_key="c", count=2)
    assert len(positives) == 2
    for left, right in positives:
        assert modified[left[1:]] == modified[right[1:]]
    again, again_positives = null_workload.inject(students, level="light_edit", seed=7, cohort_key="c", count=2)
    repeat, repeat_positives = null_workload.inject(students, level="light_edit", seed=7, cohort_key="c", count=2)
    assert again == repeat and again_positives == repeat_positives


def test_null_workload_bundle_counts_findings_without_text(tmp_path, monkeypatch):
    data, hashes = _semeval_fixture(tmp_path)
    monkeypatch.setattr(null_workload, "SEMEVAL_EXPECTED_SHA256", hashes)
    monkeypatch.setattr(null_workload, "MIN_CANDIDATES", 5)
    monkeypatch.setattr(null_workload, "MIN_MULTI_ANSWER_CANDIDATES", 2)
    out = tmp_path / "null"
    result = null_workload.run_null_workload(data, out, inject_per_cohort=1, splits=("TRAIN", "TEST_UNSEEN_DOMAINS"))
    verify_bundle(out)
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["null"]["cohorts"]
    assert set(metrics["injection"]["summary"]) == set(null_workload.INJECTION_LEVELS)
    assert "20" in metrics["null"]["pooled"]["rules"]["findingsPerExamAtMinPriority"]
    everything = "".join(path.read_text(encoding="utf-8") for path in out.iterdir() if path.suffix in {".json", ".md"})
    assert SECRET_ANSWER not in everything
    assert result["pooled"]["eligiblePairs"] >= 0


# --- authorship verification ---------------------------------------------------------------


def _gutenberg_fixture(tmp_path):
    rng = random.Random(3)
    vocab = {
        f"Author {a}": [f"w{a}{i}" for i in range(30)] + ["the", "of", "and", "to"] for a in range(6)
    }
    rows = []
    passage = 0
    for author, words in vocab.items():
        for book in range(5):
            for _ in range(8):
                passage += 1
                text = " ".join(rng.choice(words) + ("." if rng.random() < 0.1 else "") for _ in range(260))
                rows.append(
                    {
                        "passage_id": str(passage),
                        "author": author,
                        "book_id": f"{author}-{book}",
                        "title": "t",
                        "word_count": "250",
                        "text": text,
                        "source_url": "u",
                        "split": "train",
                    }
                )
    data = tmp_path / "gutenberg"
    data.mkdir()
    path = data / authorship_benchmark.GUTENBERG_FILE
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return data, sha256_file(path)


def test_author_folds_are_disjoint_and_positive_pairs_cross_books(tmp_path):
    folds = authorship_benchmark.author_folds([f"a{i}" for i in range(8)], seed=7)
    flattened = [author for fold in folds for author in fold]
    assert len(folds) == 4 and sorted(flattened) == sorted(set(flattened))
    data, digest = _gutenberg_fixture(tmp_path)
    passages, _ = authorship_benchmark.load_passages(data, expected_sha256=digest)
    pairs = authorship_benchmark.sample_pairs(passages, count=40, rng=random.Random(1))
    for left, right, label in pairs:
        if label:
            assert left.author == right.author and left.book != right.book
        else:
            assert left.author != right.author


def test_authorship_benchmark_pseudonymises_authors(tmp_path):
    data, digest = _gutenberg_fixture(tmp_path)
    out = tmp_path / "report"
    authorship_benchmark.run_authorship_benchmark(
        data,
        out,
        pairs_per_split={"TRAIN": 60, "VALIDATION": 20, "TEST": 30},
        expected_sha256=digest,
    )
    verify_bundle(out)
    everything = "".join(path.read_text(encoding="utf-8") for path in out.iterdir() if path.suffix in {".json", ".md"})
    assert "Author 1" not in everything
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert set(metrics["pooled"]) == set(authorship_benchmark.LENGTHS)
    assert "revisionCount" in metrics["config"]["excludedFeatures"]
