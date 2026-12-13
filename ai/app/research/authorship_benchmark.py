"""Author-disjoint authorship-verification benchmark on CC0 Project Gutenberg passages.

Question answered: do ExamGuard's stylometric features (``app.authorship.features``, style part
only) separate same-author from different-author passage pairs for authors never seen during
fitting, and how fast does that signal decay as passages shrink toward exam-answer length?

Protocol
--------
* Leave-two-authors-out folds: each test author is unseen when fitting scalers, models and
  thresholds.
* Positive pairs are same author, *different book*, so shared character names and plots cannot
  carry the signal; negatives are different authors.
* Fitting authors' books are split 80/20 into train/validation books; train and validation pairs
  never share a book. Thresholds come from validation only.
* Passages are truncated to 250, 120 and 60 words (``answerLengthBand``).

Revision-dynamics features are excluded: literary passages have no drafting history, so they
would be zeros that mean "missing", not evidence. This benchmark is literary authorship
verification. It says nothing about exam authorship, contract cheating or AI use.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ..authorship.features import AUTHORSHIP_FEATURE_ORDER, extract_features
from ..features.lexical import fit_pairwise_index
from .metrics import evaluate_scores, select_threshold, threshold_metrics
from .pair_benchmark import prepare_out_dir, write_benchmark_bundle
from .provenance import build_manifest, sha256_file, sha256_value

GUTENBERG_DATASET = "trixienkomo2/project-gutenberg-authorship-attribution-datasets"
GUTENBERG_LICENSE = "CC0-1.0"
GUTENBERG_FILE = "author_passages.csv"
GUTENBERG_SHA256 = "808c4d52b252c1aa5dc39b2280fd059a0fb0bdd552310583b67fe96f24c04def"
REVISION_FEATURES = {"revisionCount", "meanWordsAddedPerRevision", "finalFirstWordRatio"}
STYLE_FEATURES = [name for name in AUTHORSHIP_FEATURE_ORDER if name not in REVISION_FEATURES]
LENGTHS = {"long": 250, "medium": 120, "short": 60}
BUDGETS = ((0.05, "fraction"), (0.10, "fraction"), (0.25, "fraction"))
METHODS = ("style_logistic", "style_distance", "char_tfidf", "random")
WARNING = (
    "Literary authorship verification on 19th/early-20th-century fiction by eight authors. It is "
    "not evidence about student authorship, contract cheating, AI-generated text or exam misconduct, "
    "and the eight-author population is far narrower than any student cohort."
)
csv.field_size_limit(2**31 - 1)


@dataclass(frozen=True)
class Passage:
    passage_id: str
    author: str
    book: str
    words: tuple[str, ...]


def load_passages(data_dir: Path, *, expected_sha256: str | None = GUTENBERG_SHA256) -> tuple[list[Passage], dict]:
    path = data_dir / GUTENBERG_FILE
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Gutenberg file is missing or unsafe: {GUTENBERG_FILE}")
    digest = sha256_file(path)
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("Gutenberg checksum mismatch")
    passages = []
    seen = set()
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"passage_id", "author", "book_id", "text"}
        if not required <= set(reader.fieldnames or []):
            raise ValueError("unexpected Gutenberg columns")
        for row in reader:
            passage_id = str(row["passage_id"]).strip()
            if not passage_id or passage_id in seen:
                raise ValueError("invalid or duplicate Gutenberg passage id")
            seen.add(passage_id)
            passages.append(
                Passage(passage_id, str(row["author"]).strip(), str(row["book_id"]).strip(), tuple(row["text"].split()))
            )
    authors = sorted({passage.author for passage in passages})
    provenance = {
        "datasetId": "gutenberg-authorship-verification",
        "source": GUTENBERG_DATASET,
        "license": GUTENBERG_LICENSE,
        "datasetVersion": sha256_value({"file": GUTENBERG_FILE, "sha256": digest}),
        "files": {"PASSAGES": {"file": GUTENBERG_FILE, "sha256": digest, "rows": len(passages)}},
        "authors": len(authors),
        "books": len({passage.book for passage in passages}),
        "providedSplitIgnored": "the file's split column is passage-random; folds here are author-disjoint",
    }
    return passages, provenance


def _pseudonyms(passages: list[Passage]) -> dict[str, str]:
    authors = sorted({passage.author for passage in passages})
    return {author: f"author-{sha256_value(author)[:8]}" for author in authors}


def author_folds(authors: list[str], *, seed: int, test_size: int = 2) -> list[list[str]]:
    ordered = sorted(authors, key=lambda author: sha256_value([seed, "fold", author]))
    return [ordered[index:index + test_size] for index in range(0, len(ordered) - test_size + 1, test_size)]


def _book_split(passages: list[Passage], authors: list[str], seed: int) -> tuple[set[str], set[str]]:
    train, validation = set(), set()
    for author in authors:
        books = sorted({p.book for p in passages if p.author == author}, key=lambda b: sha256_value([seed, "book", b]))
        # Two validation books whenever possible, so cross-book positives exist for thresholds.
        cut = max(2 if len(books) >= 4 else 1, round(len(books) * 0.2))
        validation.update(books[:cut])
        train.update(books[cut:])
    return train, validation


def sample_pairs(
    passages: list[Passage], *, count: int, rng: random.Random
) -> list[tuple[Passage, Passage, int]]:
    """Balanced pairs: same author/different book (1) and different authors (0)."""
    by_author: dict[str, list[Passage]] = defaultdict(list)
    for passage in passages:
        by_author[passage.author].append(passage)
    authors = sorted(by_author)
    multi_book = [a for a in authors if len({p.book for p in by_author[a]}) >= 2]
    if count and not multi_book:
        raise ValueError("positive pairs need at least one author with two or more books")
    pairs: list[tuple[Passage, Passage, int]] = []
    seen: set[tuple[str, str]] = set()
    attempts = 0
    while len(pairs) < count and attempts < count * 50:
        attempts += 1
        positive = len(pairs) % 2 == 0
        if positive:
            if not multi_book:
                continue
            author = rng.choice(multi_book)
            left, right = rng.choice(by_author[author]), rng.choice(by_author[author])
            if left.book == right.book:
                continue
        else:
            if len(authors) < 2:
                break
            first, second = rng.sample(authors, 2)
            left, right = rng.choice(by_author[first]), rng.choice(by_author[second])
        key = tuple(sorted((left.passage_id, right.passage_id)))
        if key in seen:
            continue
        seen.add(key)
        pairs.append((left, right, int(positive)))
    return pairs


def _style_matrix(passages: list[Passage], words: int, cache: dict) -> dict[str, np.ndarray]:
    vectors = {}
    for passage in passages:
        key = (passage.passage_id, words)
        if key not in cache:
            features = extract_features(" ".join(passage.words[:words]))
            cache[key] = np.asarray([features[name] for name in STYLE_FEATURES], dtype=float)
        vectors[passage.passage_id] = cache[key]
    return vectors


def _rows(pairs, fold: int, band: str, pseudonyms: dict[str, str]) -> list[dict]:
    return [
        {
            "unitId": f"gutenberg:{fold}:{band}:{left.passage_id}:{right.passage_id}",
            "kind": "PAIR",
            "cohort": f"{pseudonyms[left.author]}|{pseudonyms[right.author]}",
            "label": label,
            "answerLengthBand": band,
            "scorable": True,
        }
        for left, right, label in pairs
    ]


def run_fold(
    passages: list[Passage],
    test_authors: list[str],
    *,
    fold: int,
    seed: int,
    pairs_per_split: dict[str, int],
    pseudonyms: dict[str, str],
    cache: dict,
) -> dict:
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    fit_authors = sorted({p.author for p in passages} - set(test_authors))
    train_books, validation_books = _book_split(passages, fit_authors, seed)
    train_passages = [p for p in passages if p.author in fit_authors and p.book in train_books]
    validation_passages = [p for p in passages if p.author in fit_authors and p.book in validation_books]
    test_passages = [p for p in passages if p.author in test_authors]
    rng = random.Random(f"{seed}:{fold}")
    split_pairs = {
        "TRAIN": sample_pairs(train_passages, count=pairs_per_split["TRAIN"], rng=rng),
        "VALIDATION": sample_pairs(validation_passages, count=pairs_per_split["VALIDATION"], rng=rng),
        "TEST": sample_pairs(test_passages, count=pairs_per_split["TEST"], rng=rng),
    }
    assert not {p.book for pair in split_pairs["TRAIN"] for p in pair[:2]} & {
        p.book for pair in split_pairs["VALIDATION"] for p in pair[:2]
    }
    assert not {p.author for pair in split_pairs["TEST"] for p in pair[:2]} & set(fit_authors)

    lexical = fit_pairwise_index(sorted({" ".join(p.words) for p in train_passages}))
    output = {
        "testAuthors": [pseudonyms[a] for a in test_authors],
        "pairCounts": {name: len(pairs) for name, pairs in split_pairs.items()},
        "bands": {},
    }
    for band, words in LENGTHS.items():
        style = {
            name: _style_matrix([p for pair in pairs for p in pair[:2]], words, cache)
            for name, pairs in split_pairs.items()
        }
        # Scaler fitted on a deterministic sample of training-book passages only.
        fit_sample = train_passages[:: max(1, len(train_passages) // 3000)]
        scaler = StandardScaler().fit(np.vstack(list(_style_matrix(fit_sample, words, cache).values())))

        def differences(name):
            pairs = split_pairs[name]
            vectors = style[name]
            left = scaler.transform(np.vstack([vectors[a.passage_id] for a, _, _ in pairs]))
            right = scaler.transform(np.vstack([vectors[b.passage_id] for _, b, _ in pairs]))
            return np.abs(left - right)

        diffs = {name: differences(name) for name in split_pairs}
        labels = {name: np.asarray([label for _, _, label in pairs]) for name, pairs in split_pairs.items()}
        model = Pipeline([
            ("scale", StandardScaler()),
            ("logistic", LogisticRegression(C=1.0, max_iter=2000, random_state=seed)),
        ]).fit(diffs["TRAIN"], labels["TRAIN"])

        def scores(method: str, name: str) -> tuple[list[float], list[float] | None]:
            pairs = split_pairs[name]
            if method == "style_logistic":
                probabilities = model.predict_proba(diffs[name])[:, 1].astype(float).tolist()
                return probabilities, probabilities
            if method == "style_distance":
                distance = np.sqrt((diffs[name] ** 2).sum(axis=1))
                return (1.0 / (1.0 + distance)).astype(float).tolist(), None
            if method == "char_tfidf":
                texts = [(" ".join(l.words[:words]), " ".join(r.words[:words])) for l, r, _ in pairs]
                return [float(v) for v in lexical.score(texts)], None
            rows = _rows(pairs, fold, band, pseudonyms)
            return [int(sha256_value([seed, row["unitId"]])[:12], 16) / float(16 ** 12) for row in rows], None

        band_report = {}
        for method in METHODS:
            validation_scores, _ = scores(method, "VALIDATION")
            threshold, f1 = select_threshold(labels["VALIDATION"].tolist(), validation_scores, steps=100)
            test_scores, probabilities = scores(method, "TEST")
            rows = _rows(split_pairs["TEST"], fold, band, pseudonyms)
            band_report[method] = {
                "validationThreshold": threshold,
                "validationF1": f1,
                "test": {
                    "thresholdMetrics": threshold_metrics(labels["TEST"].tolist(), test_scores, threshold),
                    "ranking": evaluate_scores(rows, test_scores, probabilities=probabilities, budgets=BUDGETS),
                },
                "_scores": test_scores,
            }
            if method == "style_logistic":
                logistic = model.named_steps["logistic"]
                band_report[method]["model"] = {
                    "featureOrder": [f"absDiff:{name}" for name in STYLE_FEATURES],
                    "coefficients": [float(v) for v in logistic.coef_[0]],
                    "intercept": float(logistic.intercept_[0]),
                }
        output["bands"][band] = band_report
    output["_testRows"] = {band: _rows(split_pairs["TEST"], fold, band, pseudonyms) for band in LENGTHS}
    return output


def _pooled(folds: list[dict]) -> dict:
    pooled = {}
    for band in LENGTHS:
        pooled[band] = {}
        for method in METHODS:
            rows = [row for fold in folds for row in fold["_testRows"][band]]
            scores = [s for fold in folds for s in fold["bands"][band][method]["_scores"]]
            aps = [fold["bands"][band][method]["test"]["ranking"]["averagePrecision"] for fold in folds]
            aucs = [fold["bands"][band][method]["test"]["ranking"]["rocAuc"] for fold in folds]
            pooled[band][method] = {
                "foldAveragePrecision": {"mean": statistics.fmean(aps), "min": min(aps), "max": max(aps)},
                "foldRocAuc": {"mean": statistics.fmean(aucs), "min": min(aucs), "max": max(aucs)},
                "pooledRocAuc": evaluate_scores(rows, scores, budgets=BUDGETS)["rocAuc"],
            }
    return pooled


def _model_card(report: dict) -> str:
    lines = [
        "| Passage length | Method | Mean fold ROC AUC (min–max) | Mean fold AP |",
        "| --- | --- | --- | --- |",
    ]
    for band, methods in report["pooled"].items():
        for method, values in methods.items():
            auc = values["foldRocAuc"]
            lines.append(
                f"| {LENGTHS[band]} words | {method} | {auc['mean']:.3f} ({auc['min']:.3f}–{auc['max']:.3f}) | "
                f"{values['foldAveragePrecision']['mean']:.3f} |"
            )
    return f"""# Author-disjoint authorship verification (Project Gutenberg, CC0)

## Intended use

Benchmark-only check of ExamGuard's style features on unseen authors. Revision features are
excluded (no drafting history exists for these texts).

Source: `{GUTENBERG_DATASET}` ({GUTENBERG_LICENSE}); {report['dataset']['authors']} authors,
{report['dataset']['books']} books. Author names are pseudonymised in every report.

## Protocol

Leave-two-authors-out folds ({len(report['folds'])}); balanced pairs; positives are same author /
different book; train and validation pairs use disjoint books of the fitting authors; thresholds
from validation only. Balanced pairs make 0.5 the AP baseline.

## Results (test authors unseen)

{chr(10).join(lines)}

`char_tfidf` is a content baseline: some of its signal is topic and vocabulary rather than style.

## Limits

{WARNING}
"""


def run_authorship_benchmark(
    data_dir: Path,
    out_dir: Path,
    *,
    seed: int = 7,
    track: bool = False,
    pairs_per_split: dict[str, int] | None = None,
    expected_sha256: str | None = GUTENBERG_SHA256,
) -> dict:
    passages, provenance = load_passages(data_dir, expected_sha256=expected_sha256)
    prepare_out_dir(out_dir)
    pseudonyms = _pseudonyms(passages)
    counts = pairs_per_split or {"TRAIN": 4000, "VALIDATION": 1000, "TEST": 2000}
    authors = sorted({p.author for p in passages})
    cache: dict = {}
    folds = [
        run_fold(passages, test, fold=index, seed=seed, pairs_per_split=counts, pseudonyms=pseudonyms, cache=cache)
        for index, test in enumerate(author_folds(authors, seed=seed))
    ]
    pooled = _pooled(folds)
    test_rows = [row for fold in folds for band in LENGTHS for row in fold["_testRows"][band]]
    for fold in folds:
        fold.pop("_testRows")
        for band in fold["bands"].values():
            for method in band.values():
                method.pop("_scores")
    config = {
        "seed": seed,
        "styleFeatures": STYLE_FEATURES,
        "excludedFeatures": sorted(REVISION_FEATURES),
        "lengthsWords": LENGTHS,
        "pairsPerSplit": counts,
        "folds": "leave-two-authors-out",
        "positiveRule": "same author, different book",
        "budgets": [{"budget": b, "unit": u} for b, u in BUDGETS],
        "scoreCaps": {},
    }
    split_manifest = {
        "schemaVersion": "1.0",
        "splitBy": "leave-two-authors-out",
        "folds": [fold["testAuthors"] for fold in folds],
        "sha256": sha256_value([fold["testAuthors"] for fold in folds]),
    }
    report = {
        "schemaVersion": "1.0",
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": provenance,
        "config": config,
        "folds": folds,
        "pooled": pooled,
        "warning": WARNING,
    }
    manifest = build_manifest(
        dataset_id=provenance["datasetId"],
        intended_use="PUBLIC_BENCHMARK",
        source=GUTENBERG_DATASET,
        license=GUTENBERG_LICENSE,
        dataset_version=provenance["datasetVersion"],
        rows=test_rows,
        feature_order=STYLE_FEATURES,
        code_commit=None,
        config=config,
        split_manifest=split_manifest,
        group_fields=["cohort"],
        semantic_backend="not-used",
        semantic_model=None,
        score_caps={},
        warning=WARNING,
    )
    written = write_benchmark_bundle(
        out_dir,
        report=report,
        split_manifest=split_manifest,
        manifest=manifest,
        model_card=_model_card(report),
        track=track,
        run_name="gutenberg-authorship-verification",
        params={"seed": seed, "datasetVersion": manifest.datasetVersion, "folds": len(folds)},
        tags={"intendedUse": "PUBLIC_BENCHMARK", "dataset": GUTENBERG_DATASET},
    )
    return {
        "outDir": str(out_dir),
        "bundleSha256": written["bundle"]["sha256"],
        "trackingFile": written["trackingFile"],
        "pooled": pooled,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Author-disjoint authorship verification benchmark")
    parser.add_argument("--data-dir", type=Path, default=Path("build/datasets/gutenberg"))
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--track", action="store_true")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out or Path("research/reports") / f"gutenberg-{stamp}"
    result = run_authorship_benchmark(args.data_dir, out_dir, seed=args.seed, track=args.track)
    print(json.dumps({k: v for k, v in result.items() if k != "pooled"}, indent=2))
    print(json.dumps(result["pooled"], indent=2))


if __name__ == "__main__":
    main()
