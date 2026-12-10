# Labelling protocol and label manual (codebook v1.0)

This manual tells reviewers how to label ExamGuard research units. It is frozen before any
labelling starts; any change creates a new `codebookVersion` and the affected units are labelled
again by reviewers who have not seen the earlier labels.

Labels describe **what the reviewer observed under this manual**. They are never findings of
misconduct, and they never feed sanctions or grades.

## 1. Units

| Kind | Unit | What the reviewer sees |
| --- | --- | --- |
| `PAIR` | Two candidates in one exam | Both candidates' answers per question, revision timelines, the evidence items ExamGuard would show |
| `INCIDENT` | One candidate | Domain-only visit timeline, resource rules, coverage, answer-change timeline |
| `AUTHORSHIP` | One answer | The answer, its revision history, stylometric observations |

## 2. Blinding

- Reviewers do **not** see the priority score, band, queue arm, queue position, model drivers or
  other reviewers' labels.
- Units are presented in random order, mixed across score deciles, including low-score and
  unscorable units.
- Candidate pseudonyms are re-drawn per labelling session.

## 3. Label categories

Each unit receives one primary category and one rationale code.

| Category | Maps to `ReviewerLabel.label` | Use when |
| --- | --- | --- |
| `OBSERVED_OVERLAP` (pairs) | `POSITIVE` | The answers share content, structure or distinctive errors beyond what independent answering to the same question plausibly explains. |
| `RESOURCE_POLICY_DEVIATION` (incidents) | `POSITIVE` | A visit to a domain the exam rules prohibit occurred during monitored time. |
| `POSSIBLE_UNAUTHORISED_ASSISTANCE` | `POSITIVE` | Observations together warrant a follow-up conversation under the institution's own process. |
| `NO_CONCERN` | `NEGATIVE` | Observations are explained by the question, permitted resources, or ordinary convergence. |
| `INSUFFICIENT_EVIDENCE` | `INSUFFICIENT` | Coverage gaps, too-short answers or missing revisions prevent a judgement. |
| (disagreement left open) | `UNRESOLVED` | Adjudication could not reach a decision; reported separately, never counted as positive. |

`POSITIVE` means "a reviewer applying this manual would want this unit in front of them". It is
the target the ranking is evaluated against, nothing more.

### Decision rules

1. Judge the observations, not the person. Do not use grades, reputation or demographics.
2. Short, formulaic answers (definitions, one-line facts, numeric results) are expected to
   converge. Identical short answers alone are `NO_CONCERN`.
3. Shared distinctive material (an unusual example, a shared wrong step, the same misspelling of
   a rare term, identical structure across several questions) supports `OBSERVED_OVERLAP`.
4. Timing alone (answers saved close together) never makes a unit `POSITIVE`.
5. A visit to an *unclassified* domain is not a policy deviation. Use `INSUFFICIENT_EVIDENCE`
   if the rule set does not say whether it was allowed.
6. Stylometric observations alone are never sufficient for `POSITIVE` (external evidence shows
   ExamGuard's style features barely separate unseen authors at answer length).
7. When coverage is below the exam's minimum, prefer `INSUFFICIENT_EVIDENCE` unless the observed
   part is itself conclusive under rules 3 or 5.

### Rationale codes

| Code | Meaning |
| --- | --- |
| `R1_DISTINCTIVE_SHARED_CONTENT` | Rare phrasing, example or error shared |
| `R2_STRUCTURAL_MATCH` | Same structure or ordering across several questions |
| `R3_PARAPHRASE_OF_SAME_SOURCE` | Same content reworded |
| `R4_PROHIBITED_DOMAIN_VISIT` | Visit to a prohibited domain in monitored time |
| `R5_CORRELATED_ANSWER_CHANGE` | Answer change soon after a prohibited visit |
| `N1_EXPECTED_CONVERGENCE` | Short or formulaic answer; independent agreement expected |
| `N2_PERMITTED_RESOURCE` | Similarity or visit explained by a permitted resource |
| `N3_NO_MEANINGFUL_OVERLAP` | Nothing beyond chance |
| `I1_COVERAGE_GAP` | Monitoring coverage too low |
| `I2_TOO_SHORT` | Too little text to judge |
| `I3_MISSING_HISTORY` | Revisions or events missing |
| `I4_UNCLASSIFIED_RESOURCE` | Visit to a domain the rule set does not classify (rule 5) |

Free-text comments are not stored in research data. If a reviewer needs to explain, they choose
the closest code and flag the unit for adjudication.

## 4. Procedure

1. **Training.** Reviewers label a calibration set of 30 fabricated units, discuss
   disagreements with the study lead, and do not label study units until their calibration
   agreement with the reference key reaches κ ≥ 0.60.
2. **Independent double review.** Two reviewers label each sampled unit independently.
3. **Adjudication.** A third reviewer resolves disagreements, recording `method` and a rationale
   code. Original ratings are kept unchanged (`ReviewerLabel` records are append-only).
4. **Sampling for double review.** Stratified random sample over score deciles of the frozen
   model, plus all unscorable units up to 10% of the sample, plus a random sample of units below
   the minimum priority. Labelling only high-score units would overstate agreement and precision.
5. **Session limits.** At most 40 units per session, a break every 60 minutes, and the right to
   skip any unit.

## 5. Agreement

Computed with `app.research.agreement.agreement_report`:

- category counts and missingness per reviewer;
- disagreement (confusion) matrix between reviewers;
- Cohen's κ for two reviewers, Fleiss' κ for more, Krippendorff's α (nominal, tolerant of missing
  ratings);
- cohort-clustered bootstrap intervals.

**Predeclared threshold:** the lower of κ and α must be at least **0.60** before any performance
result is reported (`app.research.pilot.agreement_gate`). Below it: revise this manual, retrain
reviewers, and label a fresh sample. Do not relabel the same units with knowledge of the first
round.

## 6. Records

Each rating is a `ReviewerLabel` (`labelId`, `unitId`, `reviewerId` pseudonym, `codebookVersion`,
`label`, optional `confidence`, `rationaleCode`, `blinded`, `ratedAt`). Each resolution is an
`Adjudication`. Both live only in approved study storage, never in this repository or on Kaggle.
