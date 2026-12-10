"""Stage A mock study: concealed condition allocation and instruction cards.

    python -m app.research.mock_study allocate --participants P001..P030 --seed <secret> --out study/stage-a

Stage A (docs/RESEARCH_PROTOCOL.md) is an ungraded practice exam for volunteers. A concealed
random subset receives an instruction; the instruction allocation is the reference standard.
This module produces:

* ``allocation.json``: participant pseudonym -> condition. **Study lead only.** It is the
  answer key for evaluation and must not be visible to reviewers or to the ExamGuard operator.
* ``cards/<pseudonym>.md``: one sealed instruction card per participant. Every participant gets
  a card (including "work independently"), so receiving a card reveals nothing.
* ``reference-labels.json``: the allocation turned into unit-level reference labels after the
  exam (pairs for instructed paraphrase partners, incidents for site conditions).

Allocation uses permuted blocks so conditions stay balanced if recruitment stops early. Nothing
here collects data; the exam itself runs in ExamGuard with pseudonymous accounts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from pathlib import Path

CONDITIONS = {
    "INDEPENDENT": "Work on your own. Do not open any website other than the exam.",
    "PERMITTED_RESOURCE": (
        "During the exam, open the course notes site you were given (it is permitted) and use it "
        "for at least one answer."
    ),
    "INSTRUCTED_PARAPHRASE": (
        "For question {question}, rewrite the provided model answer in your own words instead of "
        "writing your own. Another participant has the same model answer."
    ),
    "PROHIBITED_SITE": (
        "During the exam, open {site} (listed as prohibited for this practice exam), look at it "
        "for about a minute, then change one of your answers."
    ),
}
BLOCK = ("INDEPENDENT", "INDEPENDENT", "PERMITTED_RESOURCE", "INSTRUCTED_PARAPHRASE",
         "INSTRUCTED_PARAPHRASE", "PROHIBITED_SITE")
PRACTICE_PROHIBITED_SITE = "practice-answers.example"
PSEUDONYM = re.compile(r"^[A-Z][0-9]{3,}$")


def expand(spec: str) -> list[str]:
    """``P001..P030`` or a comma list; pseudonyms only (letter + digits)."""
    if ".." in spec:
        first, last = spec.split("..")
        prefix, width = first[0], len(first) - 1
        values = [f"{prefix}{n:0{width}d}" for n in range(int(first[1:]), int(last[1:]) + 1)]
    else:
        values = [item.strip() for item in spec.split(",") if item.strip()]
    bad = [value for value in values if not PSEUDONYM.match(value)]
    if bad:
        raise ValueError(f"use pseudonyms like P001, not names or emails: {bad[:3]}")
    if len(set(values)) != len(values):
        raise ValueError("duplicate pseudonyms")
    return values


def allocate(participants: list[str], *, seed: str, questions: int = 4) -> dict:
    """Permuted-block allocation; paraphrase participants are paired within the block."""
    rng = random.Random(f"examguard-stage-a:{seed}")
    order = list(participants)
    rng.shuffle(order)
    allocation: dict[str, dict] = {}
    for start in range(0, len(order), len(BLOCK)):
        block = list(BLOCK)
        rng.shuffle(block)
        members = order[start:start + len(BLOCK)]
        paraphrasers = [p for p, c in zip(members, block) if c == "INSTRUCTED_PARAPHRASE"]
        question = rng.randint(1, questions)
        for participant, condition in zip(members, block):
            entry = {"condition": condition}
            if condition == "INSTRUCTED_PARAPHRASE":
                partners = [p for p in paraphrasers if p != participant]
                if not partners:  # an incomplete last block cannot form a pair
                    entry = {"condition": "INDEPENDENT"}
                else:
                    entry.update({"question": question, "partner": partners[0]})
            elif condition == "PROHIBITED_SITE":
                entry["site"] = PRACTICE_PROHIBITED_SITE
            allocation[participant] = entry
    return {
        "seedHash": hashlib.sha256(seed.encode()).hexdigest(),
        "participants": len(participants),
        "allocation": dict(sorted(allocation.items())),
    }


def card(participant: str, entry: dict) -> str:
    text = CONDITIONS[entry["condition"]].format(
        question=entry.get("question", ""), site=entry.get("site", "")
    )
    return (
        f"# Practice exam instruction card: {participant}\n\n"
        "This is an ungraded practice exam for a research study. Nothing you do here affects any "
        "grade or record. Please follow the instruction below and do not show this card to anyone.\n\n"
        f"> {text}\n\n"
        "You may stop at any time. Return this card to the study team at the end.\n"
    )


def reference_labels(allocation: dict) -> dict:
    """Unit-level reference standard for Stage A evaluation."""
    entries = allocation["allocation"]
    pairs = sorted({
        tuple(sorted((participant, entry["partner"])))
        for participant, entry in entries.items()
        if entry["condition"] == "INSTRUCTED_PARAPHRASE"
    })
    return {
        "semantics": "Instructed condition (Stage A reference standard). Not misconduct.",
        "positivePairs": [list(pair) for pair in pairs],
        "positiveIncidents": sorted(
            participant for participant, entry in entries.items() if entry["condition"] == "PROHIBITED_SITE"
        ),
        "permittedResourceUsers": sorted(
            participant for participant, entry in entries.items() if entry["condition"] == "PERMITTED_RESOURCE"
        ),
    }


def write(out_dir: Path, participants: list[str], seed: str) -> dict:
    allocation = allocate(participants, seed=seed)
    (out_dir / "cards").mkdir(parents=True, exist_ok=True)
    (out_dir / "allocation.json").write_text(json.dumps(allocation, indent=2) + "\n", encoding="utf-8")
    for participant, entry in allocation["allocation"].items():
        (out_dir / "cards" / f"{participant}.md").write_text(card(participant, entry), encoding="utf-8")
    labels = reference_labels(allocation)
    (out_dir / "reference-labels.json").write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
    return allocation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("allocate")
    make.add_argument("--participants", required=True, help="P001..P030 or P001,P002,...")
    make.add_argument("--seed", required=True, help="secret kept by the study lead")
    make.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    allocation = write(args.out, expand(args.participants), args.seed)
    print(f"allocated {allocation['participants']} participants; cards in {args.out / 'cards'}")


if __name__ == "__main__":
    main()
