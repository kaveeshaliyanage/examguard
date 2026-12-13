# Study runbook

Run the commands from `ai/` with the research requirements installed
(`pip install -r requirements-research.txt`). Paths under `study/` are **outside the repository**
in approved storage; never commit them.

## Prerequisites (all must be true before Stage A)

- **P0.** Ethics approval and signed DPIA ([ETHICS_APPLICATION.md](ETHICS_APPLICATION.md),
  [DPIA.md](DPIA.md)). Approval ID recorded in every `ConsentRecord`.
- **P1. No automatic consequences in study exams.** Every study exam has
  `terminateOnStrikes=false` (Settings: "Record focus losses only"). Focus losses are still recorded
  and shown to the student, but never end the attempt. The value is copied onto each attempt at
  join, so set it before the first participant joins and confirm the setting chip
  "Focus losses recorded only" on the exam.
- **P2.** Study exams use `requiresPreflight=false` (no camera, microphone or identity photo).
- **P3.** Frozen artefacts recorded (Protocol section 6): model bundle digest (`/health`
  `bundleSha256`, or `rules-1.0`), `MIN_PAIR_PRIORITY` (default 45), `MIN_INCIDENT_PRIORITY`,
  `SEMANTIC_ENABLED` (default false), codebook version 1.0, review budget k = 10.
- **P4.** Rehearsal passes on the frozen code:
  `python -m app.training.export --out study/rehearsal-data` then
  `python -m app.research.rehearsal --data study/rehearsal-data --out study/rehearsal`.
  The good-agreement scenario must be REPORTED and the poor-agreement scenario BLOCKED.

## Reviewer training

1. `python -m app.research.calibration_set build --out study/calibration`
2. Give each reviewer `packets.md`, `answer-sheet.csv` and the
   [label manual](../LABELLING_PROTOCOL.md). Keep `reference-key.json`.
3. Score each sheet: `python -m app.research.calibration_set score sheet-RV1.csv study/calibration/reference-key.json`
4. Discuss every disagreement it lists. A reviewer starts study labelling only after κ ≥ 0.60.
   If they don't reach it, they retrain on a set built with a different `--seed`, so they never
   relabel units they have already seen.

## Stage A: ungraded mock study

1. Create pseudonymous accounts `P001…P0nn` in ExamGuard. Keep the pseudonym-to-person list
   separate, held by one named person.
2. `python -m app.research.mock_study allocate --participants P001..P030 --seed <secret> --out study/stage-a`
   The study lead keeps `allocation.json` and `reference-labels.json`; print and seal `cards/`.
3. Run the exam (`requiresPreflight=false`, permitted domain list on the exam, practice
   prohibited site `practice-answers.example` on the rule list). Collect consent first.
4. Debrief every participant.
5. Run ExamGuard analysis. Evaluate against `reference-labels.json` with
   `app.research.metrics.evaluate_scores` and report recall within k = 10 per exam.

## Stage B: consented shadow pilot

1. Per exam: consent records, frozen artefacts unchanged (verify digest), analysis run stored in
   the study area only.
2. Double-label a stratified sample (≥ 300 units per stage, equal per priority decile, including
   unscorable units). Reviewers are blind to scores, arms and each other.
3. Agreement: `app.research.agreement.agreement_report`; gate: `app.research.pilot.agreement_gate`.
   If the gate fails: revise the manual, retrain, and label a **fresh** sample.
4. Queue review in both arms (MODEL and BASELINE) with counterbalanced reviewers; record initial
   and final decisions, minutes and abandonment as `ReviewEvent`s.
5. Adjudicate the sample plus every reviewed unit; then run `app.research.pilot.pilot_report`.
6. Update [RESEARCH_MODEL_CARD.md](../RESEARCH_MODEL_CARD.md) with the real results. Every number
   must trace to a verified bundle.

## Stop rules

Stop or pause if a study output reaches an academic decision, if a privacy incident occurs, or if
the independent monitor sees a subgroup selection-rate ratio outside 0.5–2.0.
