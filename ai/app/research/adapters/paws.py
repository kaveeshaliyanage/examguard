"""CC0 PAWS paraphrase adapter with official-split leakage guards."""

from __future__ import annotations

import csv
import hashlib
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from ...features.lexical import fit_pairwise_index
from ...features.semantic import encode_texts
from ...features.text import normalize
from ..provenance import sha256_file, sha256_value

PAWS_DATASET = "thedevastator/the-paws-dataset-for-paraphrase-identification"
PAWS_LICENSE = "CC0-1.0"
PAWS_FILES = {
    "TRAIN": "labeled_final_train.csv",
    "VALIDATION": "labeled_final_validation.csv",
    "TEST": "labeled_final_test.csv",
}
PAWS_EXPECTED_SHA256 = {
    "TRAIN": "66b1230228688957194e2c0133bc52b7fd68ca1978c5e28f7f2250738d833930",
    "VALIDATION": "97c5ffe67f08ec14815acdc521bbc56fe07b267bd2fa81605d89134f778e1b7f",
    "TEST": "0cb04c8697721d9c54af0311820c4ce0489a82283a9a323de3888ac92161b4a3",
}
REQUIRED_FIELDS = {"id", "sentence1", "sentence2", "label"}


@dataclass(frozen=True)
class PawsPair:
    source_id: str
    sentence_a: str
    sentence_b: str
    label: int
    split: str
    source_group: str = ""
    language: str = "en"
    prefix: str = "paws"

    @property
    def unit_id(self) -> str:
        return f"{self.prefix}:{sha256_value(_pair_key(self))[:20]}"


@dataclass(frozen=True)
class PawsDataset:
    pairs: list[PawsPair]
    excluded: list[dict]
    provenance: dict
    audit: dict


def _canonical_sentence(text: str) -> str:
    return unicodedata.normalize("NFKC", normalize(text)).casefold()


def _pair_key(pair: PawsPair) -> tuple[str, str]:
    return tuple(sorted((_canonical_sentence(pair.sentence_a), _canonical_sentence(pair.sentence_b))))


def _safe_exclusion(pair: PawsPair, reason: str) -> dict:
    return {
        "sourceId": pair.source_id,
        "split": pair.split,
        "label": pair.label,
        "pairSha256": sha256_value(_pair_key(pair)),
        "reason": reason,
    }


def _source_groups(pairs: list[PawsPair]) -> dict[tuple[str, str], str]:
    parents: dict[str, str] = {}

    def find(value: str) -> str:
        parents.setdefault(value, value)
        while parents[value] != value:
            parents[value] = parents[parents[value]]
            value = parents[value]
        return value

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    keys = [_pair_key(pair) for pair in pairs]
    for left, right in keys:
        union(left, right)
    members: dict[str, set[str]] = defaultdict(set)
    for left, right in keys:
        members[find(left)].update((left, right))
    identifiers = {
        root: sha256_value(sorted(hashlib.sha256(value.encode("utf-8")).hexdigest() for value in values))[:20]
        for root, values in members.items()
    }
    return {key: identifiers[find(key[0])] for key in keys}


def prepare_pairs(pairs: list[PawsPair]) -> tuple[list[PawsPair], list[dict], dict]:
    """Exclude short, conflicting, duplicated and cross-split pairs; count every exclusion."""
    eligible: list[PawsPair] = []
    excluded: list[dict] = []
    short_sentence_rows = 0
    for pair in pairs:
        if min(len(normalize(pair.sentence_a)), len(normalize(pair.sentence_b))) < 8:
            short_sentence_rows += 1
            excluded.append(_safe_exclusion(pair, "SHORT_SENTENCE"))
        else:
            eligible.append(pair)

    grouped: dict[tuple[str, str], list[PawsPair]] = defaultdict(list)
    for pair in eligible:
        grouped[_pair_key(pair)].append(pair)

    kept: list[PawsPair] = []
    conflicting_groups = 0
    cross_split_exact_groups = 0
    duplicate_rows = 0
    for items in grouped.values():
        labels = {item.label for item in items}
        splits = {item.split for item in items}
        if len(labels) > 1:
            conflicting_groups += 1
            excluded.extend(_safe_exclusion(item, "CONFLICTING_DUPLICATE_LABELS") for item in items)
        elif len(splits) > 1:
            cross_split_exact_groups += 1
            excluded.extend(_safe_exclusion(item, "EXACT_PAIR_ACROSS_SPLITS") for item in items)
        else:
            ordered = sorted(items, key=lambda item: item.source_id)
            kept.append(ordered[0])
            duplicate_rows += len(ordered) - 1
            excluded.extend(_safe_exclusion(item, "DUPLICATE_PAIR") for item in ordered[1:])

    group_ids = _source_groups(kept)
    kept = [replace(pair, source_group=group_ids[_pair_key(pair)]) for pair in kept]
    group_splits: dict[str, set[str]] = defaultdict(set)
    for pair in kept:
        group_splits[pair.source_group].add(pair.split)
    crossing_groups = {group for group, splits in group_splits.items() if len(splits) > 1}
    scorable = []
    for pair in kept:
        if pair.source_group in crossing_groups:
            excluded.append(_safe_exclusion(pair, "SHARED_SENTENCE_ACROSS_SPLITS"))
        else:
            scorable.append(pair)

    audit = {
        "inputRows": len(pairs),
        "uniquePairGroups": len(grouped),
        "shortSentenceRows": short_sentence_rows,
        "conflictingLabelGroups": conflicting_groups,
        "crossSplitExactGroups": cross_split_exact_groups,
        "duplicateRowsRemoved": duplicate_rows,
        "crossSplitSharedSentenceGroups": len(crossing_groups),
        "crossSplitSharedSentenceRows": sum(pair.source_group in crossing_groups for pair in kept),
        "scorableRows": len(scorable),
        "excludedRows": len(excluded),
        "exclusionReasons": dict(Counter(item["reason"] for item in excluded)),
        "officialSplitRows": dict(Counter(pair.split for pair in scorable)),
    }
    return scorable, excluded, audit


def load_paws(
    data_dir: Path,
    *,
    expected_hashes: dict[str, str] | None = None,
) -> PawsDataset:
    expected = PAWS_EXPECTED_SHA256 if expected_hashes is None else expected_hashes
    pairs: list[PawsPair] = []
    files = {}
    for split, filename in PAWS_FILES.items():
        path = data_dir / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"PAWS file is missing or unsafe: {filename}")
        digest = sha256_file(path)
        if split in expected and digest != expected[split]:
            raise ValueError(f"PAWS checksum mismatch for {filename}")
        split_ids: set[str] = set()
        count = 0
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if set(reader.fieldnames or []) != REQUIRED_FIELDS:
                raise ValueError(f"unexpected PAWS columns in {filename}")
            for line_number, row in enumerate(reader, start=2):
                source_id = str(row["id"]).strip()
                sentence_a = normalize(row["sentence1"])
                sentence_b = normalize(row["sentence2"])
                if not source_id or source_id in split_ids:
                    raise ValueError(f"invalid or duplicate PAWS id at {filename}:{line_number}")
                label = int(row["label"])
                if label not in (0, 1):
                    raise ValueError(f"invalid PAWS label at {filename}:{line_number}")
                split_ids.add(source_id)
                pairs.append(PawsPair(source_id, sentence_a, sentence_b, label, split))
                count += 1
        files[split] = {"file": filename, "sha256": digest, "rows": count}

    scorable, excluded, audit = prepare_pairs(pairs)
    provenance = {
        "datasetId": "paws-paraphrase",
        "source": PAWS_DATASET,
        "license": PAWS_LICENSE,
        "datasetVersion": sha256_value(files),
        "files": files,
        "deduplication": "NFKC, whitespace-normalized, casefolded unordered sentence pairs",
    }
    return PawsDataset(scorable, excluded, provenance, audit)


def download_paws(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    for filename in PAWS_FILES.values():
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "kaggle",
                "datasets",
                "download",
                PAWS_DATASET,
                "-f",
                filename,
                "-p",
                str(data_dir),
                "--unzip",
                "-q",
            ],
            text=True,
            capture_output=True,
        )
        if result.returncode:
            raise RuntimeError(f"PAWS download failed for {filename}")


def lexical_scores(pairs: list[PawsPair], reference_pairs: list[PawsPair]) -> tuple[list[float], str]:
    references = list(dict.fromkeys(
        normalize(text)
        for pair in reference_pairs
        for text in (pair.sentence_a, pair.sentence_b)
    ))
    index = fit_pairwise_index(references)
    return index.score([(pair.sentence_a, pair.sentence_b) for pair in pairs]), index.backend


def semantic_scores(pairs: list[PawsPair]) -> tuple[list[float] | None, str]:
    texts = list(dict.fromkeys(
        normalize(text)
        for pair in pairs
        for text in (pair.sentence_a, pair.sentence_b)
    ))
    if not texts:
        return [], "empty"
    embeddings, state = encode_texts(texts)
    if embeddings is None:
        return None, state
    positions = {text: index for index, text in enumerate(texts)}
    left = np.asarray([positions[normalize(pair.sentence_a)] for pair in pairs])
    right = np.asarray([positions[normalize(pair.sentence_b)] for pair in pairs])
    scores = np.einsum("ij,ij->i", embeddings[left], embeddings[right])
    return np.clip(scores, 0.0, 1.0).astype(float).tolist(), state


def _answer_length_band(pair: PawsPair) -> str:
    length = max(len(normalize(pair.sentence_a)), len(normalize(pair.sentence_b)))
    if length < 80:
        return "short"
    if length < 160:
        return "medium"
    return "long"


def benchmark_rows(
    pairs: list[PawsPair],
    lexical: list[float],
    semantic: list[float] | None,
    *,
    source: str = PAWS_DATASET,
    license: str = PAWS_LICENSE,
) -> list[dict]:
    if len(pairs) != len(lexical) or semantic is not None and len(pairs) != len(semantic):
        raise ValueError("PAWS pairs and scores must have equal length")
    rows = []
    for index, pair in enumerate(pairs):
        semantic_score = semantic[index] if semantic is not None else 0.0
        rows.append(
            {
                "unitId": pair.unit_id,
                "kind": "PAIR",
                "cohort": pair.source_group,
                "candidateGroupId": pair.source_group,
                "sourceGroupId": pair.source_group,
                "split": pair.split,
                "label": pair.label,
                "questionType": "PARAPHRASE",
                "language": pair.language,
                "answerLengthBand": _answer_length_band(pair),
                "features": {
                    "lexical": round(float(lexical[index]), 8),
                    "semantic": round(float(semantic_score), 8),
                },
                "semanticAvailable": semantic is not None,
                "timingAvailable": False,
                "external": True,
                "scorable": True,
                "source": source,
                "license": license,
            }
        )
    return rows
