# Research protocol: consented validation of ExamGuard as a review aid

Status: **draft for ethics review. No real student data may be collected under this document
until every gate in [Gates before collection](#gates-before-collection) is met.**

ExamGuard ranks exam artefacts (candidate pairs, activity incidents, authorship signals) so that
staff can decide what to review first. It never decides misconduct. This protocol describes how
to test whether that ranking helps reviewers in practice, without exposing students to automated
judgement.

## 1. Primary research question

> Under realistic reviewer budgets, does ExamGuard surface reviewer-confirmed relevant cases
> earlier than transparent rules and simple baselines, without unacceptable false-alarm workload
> or subgroup disparities?

### Hypotheses (predeclared)

| ID | Hypothesis | Primary measure |
| --- | --- | --- |
| H1 | The ExamGuard queue finds more reviewer-confirmed relevant units within a fixed per-exam budget than the baseline queue. | Recall of confirmed units at k = 10 reviews per exam, MODEL − BASELINE, cohort-clustered 95% CI excludes 0. |
| H2 | ExamGuard does not increase false-alarm workload. | False alarms per completed review, MODEL vs BASELINE; non-inferiority margin +0.10. |
| H3 | Selection rate and precision at budget do not differ materially across broad subgroups. | Subgroup selection-rate ratio within 0.8–1.25 where cells meet the minimum size. |
| H4 | Semantic similarity adds value over lexical features on real answers. | Recall at budget and false alarms per exam, semantic on vs off, same cohorts. |

## 2. Claim hierarchy

Only the claim matching the evidence level may be made.

| Evidence | Permitted claim | Not permitted |
| --- | --- | --- |
| Synthetic cohorts | Pipeline correctness, determinism, feature parity, cap enforcement | Real-world accuracy |
| Public benchmarks (PAWS, PAWS-X, SemEval, Gutenberg) | Feature behaviour on the benchmark task | Exam misconduct detection |
| Semi-synthetic injection into real answers | Copy ranking against a real convergent-answer background | Real copying prevalence or detection accuracy |
| Instructed mock study | Ranking and workload under known instructed conditions | Natural misconduct prevalence |
| Consented shadow-mode pilot | Bounded review-aid performance in the studied setting | Universal validity, automatic sanctions |

Current evidence (see [RESEARCH_MODEL_CARD.md](RESEARCH_MODEL_CARD.md)) reaches the first three
rows only.

## 3. Design

### Stage A: instructed, ungraded mock study

- Volunteers sit a practice exam with no academic consequence.
- A random, concealed subset receives instructions (for example "paraphrase this provided
  answer", "consult this permitted site", "consult this prohibited site"). Instruction allocation
  is recorded by the study team only and is the reference standard for Stage A.
- Purpose: estimate ranking quality and workload where ground truth is known, and rehearse the
  labelling and data pipeline.

### Stage B: consented prospective shadow-mode pilot

- Real assessments; ExamGuard runs in shadow mode. Its output is **not** used for any academic
  decision during the study.
- Two queue arms per exam: `BASELINE` (transparent rule ordering or random order) and `MODEL`
  (ExamGuard ranking). Reviewers are assigned arms in counterbalanced order across exams.
- Reviewers record an **initial decision** before seeing the alternative queue or any model
  explanation, then a **final decision**. Changes between them are measured.
- No automatic sanctions, grade changes, or "cheating probability" outputs.

## 4. Population and eligibility

- Units: every candidate pair, incident and authorship unit that the analysis evaluates in a
  participating exam, **including unscorable units** (missing coverage, too-short answers).
- Candidates: enrolled students who gave voluntary consent. Declining has no academic penalty
  and the exam is administered identically.
- Exams: written short- or long-answer assessments with at least 20 consenting candidates
  (pair statistics are cohort-relative and unstable below that).

## 5. Data

### Collected (pseudonymised at source)

- Study, cohort, exam, unit and author pseudonyms.
- Consent version, consent and withdrawal timestamps, provenance.
- Answer revisions and domain-only browser events with timestamps (the existing ExamGuard schema).
- Feature values and scorability status as produced by the frozen model bundle.
- Blinded reviewer ratings, adjudicated label, rationale code (see
  [LABELLING_PROTOCOL.md](LABELLING_PROTOCOL.md)).
- Review minutes, queue arm and position, initial and final decisions, abandonment.
- Broad **voluntary** subgroup fields: language of answer, subject, answer-length band.
  Never inferred.

### Never collected

Names, emails, student IDs, identity photos; URL paths, queries, referrers and page content;
keystrokes, clipboard, screenshots, audio, webcam; grades and disciplinary outcomes; unredacted
reviewer comments; credentials and tokens. `app.research.schema.validate_no_forbidden_fields`
rejects these field names in every research artefact.

## 6. Frozen artefacts

Before the first Stage B exam the study team records, and may not change during the study:

- the learned-model bundle digest (`modelBundleSha256` on every analysis run; `rules-1.0` if
  learned fusion is off);
- `MIN_PAIR_PRIORITY`, `MIN_INCIDENT_PRIORITY`, `maxFindings` and the per-exam review budget k;
- the semantic model name and whether semantic evidence is enabled;
- the label manual version.

**Operating point.** The external null-workload study shows the former default
`MIN_PAIR_PRIORITY = 20` raised about 59 pair findings per exam on independently written short
answers, and about 225 with semantic evidence enabled (see the research model card). The default is now 45. The pilot must predeclare a minimum
priority chosen from that evidence (candidates: 45 or 55) and justify it in the ethics submission.

## 7. Outcomes

Primary: recall of reviewer-confirmed relevant units within k = 10 reviews per exam.

Secondary:

- false alarms per completed review and per 1,000 eligible pairs;
- review minutes in total and per confirmed unit;
- missed confirmed units and positives remaining after the budget;
- decision-change rate (initial → final) and direction;
- queue abandonment rate;
- scorable / unscorable counts and exclusion reasons;
- calibration (Brier, ECE, slope) **only** for learned probabilities, never for capped priorities;
- subgroup selection rate, precision and recall at budget (suppressed below the minimum cell);
- semantic on/off ablation.

Computed by `app.research.pilot.pilot_report` and `app.research.metrics` / `fairness`.

## 8. Sample size (planning assumptions)

- Confirmed-unit recall near 0.7 estimated from 30 confirmed units has a 95% half-width of about
  ±0.16; 60 units gives about ±0.12. Target **at least 60 adjudicated positive units per arm**.
- Cohort-clustered intervals need at least 8 exams; target 10–15.
- Double review covers a stratified random sample of at least 300 units per stage, including the
  lowest score decile and unscorable units, so agreement is not measured on easy positives only.

These are planning figures; the ethics submission should restate them with the institution's
expected cohort sizes.

## 9. Analysis plan

1. Compute inter-rater agreement (Cohen's κ for two raters, Fleiss' κ for more, Krippendorff's α
   with missing ratings) with cohort-clustered bootstrap intervals (`app.research.agreement`).
2. **Agreement gate:** if the lower of κ and α is below **0.60**, performance is not reported
   (`agreement_gate`). Revise the manual, retrain reviewers, and label a *fresh* sample.
3. Evaluate the frozen bundle on untouched cohorts; leave-one-cohort-out and author-disjoint
   analyses without retuning; verify the evaluated artefact digest equals the frozen digest.
4. Report every outcome in Section 7 for both arms, with cohort-clustered 95% intervals.
5. Subgroups: report only cells with ≥ 20 eligible units and ≥ 5 of each class; never create
   group-specific thresholds without separate governance.
6. Multiple comparisons: H1 is the single confirmatory test; everything else is descriptive.

## 10. Gates before collection

The study kit in [study/](study/README.md) holds the draft ethics application, DPIA, participant
information, runbook and the reviewer calibration and allocation tools.


- [ ] Institutional ethics approval and a Data Protection Impact Assessment.
- [ ] Voluntary consent without academic penalty; withdrawal, retention, deletion and access
      procedures written and tested.
- [ ] Approved storage outside this repository and outside Kaggle. Pilot data must never be
      uploaded to Kaggle (`ensure_kaggle_allowed` rejects `CONSENTED_PILOT` and `MOCK_STUDY`).
- [ ] Small-cell suppression and reviewer safety limits configured.
- [ ] Frozen artefacts recorded (Section 6) and label manual version fixed.
- [ ] Shadow mode confirmed: no workflow can turn a study finding into a sanction or grade change.
- [ ] No automatic in-exam consequences: focus-loss termination disabled or explicitly approved
      for study exams; pre-exam camera, microphone and photo checks off (`requiresPreflight=false`).

## 11. Harms and stopping

- Reviewer safety: at most 40 units per session, breaks every 60 minutes, opt-out at any time.
- Stop or pause if a study output leaks into an academic decision, if a privacy incident occurs,
  or if interim monitoring (performed by someone outside the review team) shows a subgroup
  selection-rate ratio outside 0.5–2.0.

## 12. Reporting

Publish a research model card containing intended and prohibited uses, consent and labelling,
holdouts, external results, budget metrics, calibration, subgroup findings, explanation
semantics, artefact hashes, security controls, limitations and failure cases. Every number must
trace to a verified bundle (`python -m app.research.tracking verify <dir>`).
