"""PAWS-X multilingual paraphrase adapter bound to one pinned Hugging Face revision.

PAWS-X (Yang et al., 2019) translates the PAWS-Wiki evaluation pairs into six languages by
human translators; its training split is machine-translated. Google permits free use for any
purpose and asks for acknowledgement of Google LLC as the source. Only aggregate metrics leave
this adapter; sentence text stays in memory.
"""

from __future__ import annotations

import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from ..provenance import sha256_file, sha256_value
from .paws import PawsDataset, PawsPair, prepare_pairs

PAWSX_REPOSITORY = "google-research-datasets/paws-x"
PAWSX_REVISION = "4cd8187c404bda33cb1f62b49b001115862acf37"
PAWSX_SOURCE = f"huggingface:{PAWSX_REPOSITORY}@{PAWSX_REVISION}"
PAWSX_LICENSE = "PAWS-X terms (free use for any purpose; acknowledge Google LLC)"
PAWSX_ATTRIBUTION = (
    "Yang, Zhang, Tar and Baldridge (2019), PAWS-X: A Cross-lingual Adversarial Dataset for "
    "Paraphrase Identification. Data source: Google LLC."
)
PAWSX_LANGUAGES = ("de", "en", "es", "fr", "ja", "ko", "zh")
PAWSX_SPLITS = {"TRAIN": "train", "VALIDATION": "validation", "TEST": "test"}
PAWSX_EXPECTED_SHA256 = {
    ("de", "TRAIN"): "b2fc8cdcbd926761a222c30f4f046a7cbae2ea1b14c2dbaf94f3d8a94aef1e45",
    ("de", "VALIDATION"): "4678b3c952b038f560035623523f1e92c353f1f9e66a2b79b589ee2c20bb512f",
    ("de", "TEST"): "9f50249f813edbde93aa86668775779671457aee6b0fa334d1acd5d8d9f83fe6",
    ("en", "TRAIN"): "0de6e8a4ba4bd88ee79c883349d112ec1ca85cda78726b59c215fab5849e49f3",
    ("en", "VALIDATION"): "e91c4c89a3d74deaf82bf2e87e626cf8d69d85f3c8e736b1ab3b6c3503ff26da",
    ("en", "TEST"): "fdb1e43f1068cf0cec955327cfdedc2d3065f15d3cd673c9d0002e6e87cc7915",
    ("es", "TRAIN"): "9501c5d9ebac5b7ad95970d1cb1a98798a1b16b6ffa89e48328c20f9c2b04df3",
    ("es", "VALIDATION"): "1bdc3b79b00f4404bc00336648b656a3c3b35b60808959862f608e0296ef0488",
    ("es", "TEST"): "5ba872e113a79c783616e59d3d28ec0e922b6db745d797e5eb95010a32928bee",
    ("fr", "TRAIN"): "5a487d5ec5412c55247f8b3bf26924cfcbcdb76bc7b04167e4c3428ed632b7cb",
    ("fr", "VALIDATION"): "e64e5e373b4a0728941bab3acb083aaf41fe1f62e2654e7f7ea147dfd63b56f7",
    ("fr", "TEST"): "98844ef252bf38c42cbbf144ec30984c9e54c4c204d0e777c083831130593f4b",
    ("ja", "TRAIN"): "27bccd84b466063f337c1e6effe027f456c0e5e4a7726a3824413f732b364ae9",
    ("ja", "VALIDATION"): "a07868e9a6b4e3d1a87e76ff151624bd9b7e8954f22d2913b02259f4a15e910b",
    ("ja", "TEST"): "a75eb349a59de7c0db1c408c4db29f8d9fbbc75cbd57d637f8a2454ae89abfd8",
    ("ko", "TRAIN"): "a98fb8091c513c684e1f875b1f73002f1514572f2280ab09f8653f2541bdbd06",
    ("ko", "VALIDATION"): "6da70ff9cf51075a688fb379ac1b091ee362700f74346473dd1a0c237b8a6f12",
    ("ko", "TEST"): "b27692abb0b1be9f9a3a22f80cee749d9dd35870a6f2874c594777aac3aa6988",
    ("zh", "TRAIN"): "87aa77e8c763193c40b7ddf38c0cad5b35550f5186e5922bd2a6c631bc73ce0e",
    ("zh", "VALIDATION"): "9c830a0a82e411c3587537380f88abd53d7dba08624a1f3ec1da43bf8265fbef",
    ("zh", "TEST"): "cdae3237c12a49165aacf489d3ab60b832b7672e7775abf937a1495f3ab75c80",
}
REQUIRED_COLUMNS = {"id", "sentence1", "sentence2", "label"}


@dataclass(frozen=True)
class PawsxDataset:
    languages: dict[str, PawsDataset]
    provenance: dict


def _file(data_dir: Path, language: str, split: str) -> Path:
    return data_dir / language / f"{PAWSX_SPLITS[split]}.parquet"


def download_pawsx(data_dir: Path, *, languages=PAWSX_LANGUAGES, attempts: int = 5) -> None:
    """Download the pinned revision and verify every file against its LFS SHA-256."""
    for language in languages:
        for split, name in PAWSX_SPLITS.items():
            path = _file(data_dir, language, split)
            expected = PAWSX_EXPECTED_SHA256[(language, split)]
            if path.is_file() and sha256_file(path) == expected:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            url = (
                f"https://huggingface.co/datasets/{PAWSX_REPOSITORY}/resolve/"
                f"{PAWSX_REVISION}/{language}/{name}-00000-of-00001.parquet"
            )
            for attempt in range(attempts):
                try:
                    with urllib.request.urlopen(url, timeout=120) as response:
                        path.write_bytes(response.read())
                    break
                except OSError:
                    if attempt == attempts - 1:
                        raise
                    time.sleep(2 ** attempt)
            if sha256_file(path) != expected:
                path.unlink()
                raise ValueError(f"PAWS-X checksum mismatch for {language}/{name}")


def _read_rows(path: Path) -> list[dict]:
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    if set(table.schema.names) != REQUIRED_COLUMNS:
        raise ValueError(f"unexpected PAWS-X columns in {path.name}")
    return table.to_pylist()


def load_pawsx(
    data_dir: Path,
    *,
    languages=PAWSX_LANGUAGES,
    expected_hashes: dict[tuple[str, str], str] | None = None,
) -> PawsxDataset:
    expected = PAWSX_EXPECTED_SHA256 if expected_hashes is None else expected_hashes
    datasets: dict[str, PawsDataset] = {}
    files: dict[str, dict] = {}
    for language in languages:
        pairs: list[PawsPair] = []
        language_files = {}
        for split in PAWSX_SPLITS:
            path = _file(data_dir, language, split)
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"PAWS-X file is missing or unsafe: {language}/{path.name}")
            digest = sha256_file(path)
            if (language, split) in expected and digest != expected[(language, split)]:
                raise ValueError(f"PAWS-X checksum mismatch for {language}/{path.name}")
            seen: set[str] = set()
            rows = _read_rows(path)
            for row in rows:
                source_id = str(row["id"]).strip()
                if not source_id or source_id in seen:
                    raise ValueError(f"invalid or duplicate PAWS-X id in {language}/{path.name}")
                seen.add(source_id)
                label = int(row["label"])
                if label not in (0, 1):
                    raise ValueError(f"invalid PAWS-X label in {language}/{path.name}")
                pairs.append(
                    PawsPair(
                        source_id,
                        str(row["sentence1"] or ""),
                        str(row["sentence2"] or ""),
                        label,
                        split,
                        language=language,
                        prefix=f"pawsx-{language}",
                    )
                )
            language_files[split] = {
                "file": f"{language}/{path.name}",
                "sha256": digest,
                "rows": len(rows),
            }
        scorable, excluded, audit = prepare_pairs(pairs)
        provenance = {
            "datasetId": f"paws-x-{language}",
            "source": PAWSX_SOURCE,
            "license": PAWSX_LICENSE,
            "datasetVersion": sha256_value(language_files),
            "files": language_files,
        }
        datasets[language] = PawsDataset(scorable, excluded, provenance, audit)
        files[language] = language_files
    provenance = {
        "datasetId": "paws-x",
        "source": PAWSX_SOURCE,
        "license": PAWSX_LICENSE,
        "attribution": PAWSX_ATTRIBUTION,
        "revision": PAWSX_REVISION,
        "datasetVersion": sha256_value(files),
        "languages": list(languages),
        "files": files,
        "translation": "validation/test human-translated from PAWS-Wiki; train machine-translated",
        "deduplication": "per language: NFKC, whitespace-normalized, casefolded unordered sentence pairs",
    }
    return PawsxDataset(datasets, provenance)


def train_sample(pairs: list[PawsPair], size: int, seed: int) -> list[PawsPair]:
    """Deterministic, order-independent subsample of training pairs for learned baselines."""
    if size <= 0 or len(pairs) <= size:
        return list(pairs)
    ranked = sorted(pairs, key=lambda pair: sha256_value([seed, pair.unit_id]))
    return ranked[:size]
