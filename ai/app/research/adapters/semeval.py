"""SemEval-2013 Task 7 (SciEntsBank) short-answer adapter, benchmark-only.

The Kaggle copy carries the DbCL-1.0 licence; the upstream corpus is SciEntsBank as released
for SemEval-2013 Task 7 (Dzikovska et al., 2013). The owner approved private, aggregate-only
benchmark use with attribution and no redistribution. Answers stay in memory: reports carry
pseudonymous answer IDs, module codes, counts and metrics only.

Two research uses are supported:

* reference agreement: (reference answer, student answer) pairs labelled correct/not correct,
  measuring whether similarity tracks meaning or only surface overlap (contradictory answers are
  hard negatives);
* independent-answer cohorts: students of one module answering several questions form a
  pseudo-exam whose student pairs are presumed independent, measuring the false-alarm workload
  of the production pair pipeline on real convergent answers.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from ...features.text import normalize
from ..provenance import sha256_file, sha256_value

SEMEVAL_DATASET = "uppulurimadhuri/semeval2013-task-7-sag"
SEMEVAL_LICENSE = "DbCL-1.0"
SEMEVAL_ATTRIBUTION = (
    "Dzikovska et al. (2013), SemEval-2013 Task 7: The Joint Student Response Analysis and 8th "
    "Recognizing Textual Entailment Challenge; SciEntsBank corpus (Nielsen, Ward and Martin, 2008)."
)
SEMEVAL_FILES = {
    "TRAIN": "Training_data.csv",
    "TEST_UNSEEN_ANSWERS": "Test_unseen_answers.csv",
    "TEST_UNSEEN_QUESTIONS": "Test_unseen_questions.csv",
    "TEST_UNSEEN_DOMAINS": "Test_unseen_domains.csv",
}
SEMEVAL_EXPECTED_SHA256 = {
    "TRAIN": "bca39057d0b78e483777070bbc146bff120f2cd465da9cfddd7a5c87dd63fc32",
    "TEST_UNSEEN_ANSWERS": "46b0b266f1a5173d9d7434f2d71c6539b0755226456732f663b19be52cf38ed3",
    "TEST_UNSEEN_QUESTIONS": "f08b9c76601ce68ba817ca38d880a60ffa5d3196611c7094ebf3694626e0b5f8",
    "TEST_UNSEEN_DOMAINS": "dd6498ad5e1293e5fc3b3cc35d976dca181bb085b93d92d8cf55d64b290e1525",
}
TEST_SPLITS = ("TEST_UNSEEN_ANSWERS", "TEST_UNSEEN_QUESTIONS", "TEST_UNSEEN_DOMAINS")
REQUIRED_COLUMNS = {
    "",
    "Question_ID",
    "Question_Text",
    "Reference_Answer_ID",
    "Reference_Answer_Text",
    "Student_Answer_ID",
    "Student_Answer_Text",
    "Student_Answer_Accuracy",
}
LABEL_CATEGORIES = (
    "correct",
    "partially_correct_incomplete",
    "contradictory",
    "irrelevant",
    "non_domain",
)
MIN_ANSWER_CHARS = 8
VALIDATION_FRACTION = 0.20


@dataclass(frozen=True)
class SemevalAnswer:
    split: str
    question_id: str
    module: str
    student: str
    answer_id: str
    reference_id: str
    sentence_a: str  # reference answer
    sentence_b: str  # student answer
    question_text: str
    label_category: str

    @property
    def label(self) -> int:
        return int(self.label_category == "correct")

    @property
    def unit_id(self) -> str:
        return f"semeval:{self.answer_id}"


@dataclass(frozen=True)
class SemevalDataset:
    answers: list[SemevalAnswer]
    excluded: list[dict]
    provenance: dict
    audit: dict


def _validation_questions(questions: set[str], seed: int) -> set[str]:
    ranked = sorted(questions, key=lambda question: sha256_value([seed, "semeval-validation", question]))
    return set(ranked[: max(1, round(len(ranked) * VALIDATION_FRACTION))])


def load_semeval(
    data_dir: Path,
    *,
    expected_hashes: dict[str, str] | None = None,
    seed: int = 7,
) -> SemevalDataset:
    expected = SEMEVAL_EXPECTED_SHA256 if expected_hashes is None else expected_hashes
    raw: list[SemevalAnswer] = []
    files = {}
    for split, filename in SEMEVAL_FILES.items():
        path = data_dir / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"SemEval file is missing or unsafe: {filename}")
        digest = sha256_file(path)
        if split in expected and digest != expected[split]:
            raise ValueError(f"SemEval checksum mismatch for {filename}")
        count = 0
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if set(reader.fieldnames or []) != REQUIRED_COLUMNS:
                raise ValueError(f"unexpected SemEval columns in {filename}")
            for line_number, row in enumerate(reader, start=2):
                category = str(row["Student_Answer_Accuracy"]).strip()
                if category not in LABEL_CATEGORIES:
                    raise ValueError(f"invalid SemEval label at {filename}:{line_number}")
                answer_id = str(row["Student_Answer_ID"]).strip()
                parts = answer_id.split(".")
                question_id = str(row["Question_ID"]).strip()
                if len(parts) != 4 or not question_id:
                    raise ValueError(f"unexpected SemEval identifiers at {filename}:{line_number}")
                raw.append(
                    SemevalAnswer(
                        split=split,
                        question_id=question_id,
                        module=parts[0],
                        student=parts[2],
                        answer_id=answer_id,
                        reference_id=str(row["Reference_Answer_ID"]).strip(),
                        sentence_a=normalize(row["Reference_Answer_Text"]),
                        sentence_b=normalize(row["Student_Answer_Text"]),
                        question_text=normalize(row["Question_Text"]),
                        label_category=category,
                    )
                )
                count += 1
        files[split] = {"file": filename, "sha256": digest, "rows": count}

    answer_ids = Counter(answer.answer_id for answer in raw)
    duplicated = [answer_id for answer_id, count in answer_ids.items() if count > 1]
    if duplicated:
        raise ValueError(f"SemEval student answer IDs repeat across files: {len(duplicated)}")

    train_questions = {answer.question_id for answer in raw if answer.split == "TRAIN"}
    validation_questions = _validation_questions(train_questions, seed)
    answers = [
        SemevalAnswer(**{**answer.__dict__, "split": "VALIDATION"})
        if answer.split == "TRAIN" and answer.question_id in validation_questions
        else answer
        for answer in raw
    ]

    questions_by_split: dict[str, set[str]] = defaultdict(set)
    for answer in answers:
        questions_by_split[answer.split].add(answer.question_id)
    fit_questions = questions_by_split["TRAIN"] | questions_by_split["VALIDATION"]
    if questions_by_split["TRAIN"] & questions_by_split["VALIDATION"]:
        raise ValueError("SemEval validation questions overlap training questions")
    for split in ("TEST_UNSEEN_QUESTIONS", "TEST_UNSEEN_DOMAINS"):
        if questions_by_split[split] & fit_questions:
            raise ValueError(f"{split} shares questions with training data")
    domain_modules = {answer.module for answer in answers if answer.split == "TEST_UNSEEN_DOMAINS"}
    fit_modules = {answer.module for answer in answers if answer.split in {"TRAIN", "VALIDATION"}}
    if domain_modules & fit_modules:
        raise ValueError("TEST_UNSEEN_DOMAINS shares modules with training data")

    scorable: list[SemevalAnswer] = []
    excluded: list[dict] = []
    for answer in answers:
        if len(answer.sentence_b) < MIN_ANSWER_CHARS or len(answer.sentence_a) < MIN_ANSWER_CHARS:
            excluded.append(
                {
                    "unitId": answer.unit_id,
                    "split": answer.split,
                    "label": answer.label,
                    "reason": "SHORT_ANSWER",
                }
            )
        else:
            scorable.append(answer)

    audit = {
        "inputRows": len(answers),
        "scorableRows": len(scorable),
        "excludedRows": len(excluded),
        "exclusionReasons": dict(Counter(item["reason"] for item in excluded)),
        "splitRows": dict(Counter(answer.split for answer in scorable)),
        "questionsBySplit": {split: len(values) for split, values in sorted(questions_by_split.items())},
        "unseenAnswersQuestionsSharedWithFitSplits": len(
            questions_by_split["TEST_UNSEEN_ANSWERS"] & fit_questions
        ),
        "labelCategories": {
            split: dict(Counter(answer.label_category for answer in scorable if answer.split == split))
            for split in sorted(questions_by_split)
        },
        "validationRule": (
            f"{VALIDATION_FRACTION:.0%} of official training questions, selected by seeded SHA-256 "
            "rank; whole questions move so no question spans TRAIN and VALIDATION"
        ),
    }
    provenance = {
        "datasetId": "semeval2013-task7-scientsbank",
        "source": SEMEVAL_DATASET,
        "license": SEMEVAL_LICENSE,
        "attribution": SEMEVAL_ATTRIBUTION,
        "datasetVersion": sha256_value(files),
        "files": files,
        "labelMapping": "binary: correct = 1; partially_correct_incomplete, contradictory, irrelevant, non_domain = 0",
        "use": "private benchmark-only evaluation; aggregate metrics; no redistribution",
    }
    return SemevalDataset(scorable, excluded, provenance, audit)


def answer_length_band(text: str) -> str:
    length = len(normalize(text))
    if length < 40:
        return "short"
    if length < 100:
        return "medium"
    return "long"


def reference_rows(
    answers: list[SemevalAnswer],
    lexical: list[float],
    semantic: list[float] | None,
) -> list[dict]:
    if len(answers) != len(lexical) or semantic is not None and len(answers) != len(semantic):
        raise ValueError("SemEval answers and scores must have equal length")
    rows = []
    for index, answer in enumerate(answers):
        rows.append(
            {
                "unitId": answer.unit_id,
                "kind": "PAIR",
                "cohort": answer.question_id,
                "candidateGroupId": answer.question_id,
                "split": answer.split,
                "label": answer.label,
                "labelCategory": answer.label_category,
                "questionType": "SHORT_ANSWER_REFERENCE",
                "subject": answer.module,
                "language": "en",
                "answerLengthBand": answer_length_band(answer.sentence_b),
                "features": {
                    "lexical": round(float(lexical[index]), 8),
                    "semantic": round(float(semantic[index]) if semantic is not None else 0.0, 8),
                },
                "semanticAvailable": semantic is not None,
                "timingAvailable": False,
                "external": True,
                "scorable": True,
                "source": SEMEVAL_DATASET,
                "license": SEMEVAL_LICENSE,
            }
        )
    return rows
