# Ethics application (draft)

**Title:** Validating ExamGuard as a review aid for examination integrity: an ungraded mock study
and a consented shadow-mode pilot.

**Applicant:** Kavindu Rathnayake, final-year researcher, School of Computing (sample).
**Supervisor:** Dr Malini Gunawardena, Senior Lecturer in Computing (sample).
**Institution:** Example Institute of Technology (sample).
**Planned dates:** Stage A 2027-02-15 to 2027-03-12; Stage B 2027-05-03 to 2027-06-25, after the
Stage A report (sample).

## 1. Summary for a lay reader

ExamGuard is software that helps staff decide which parts of an online exam to look at first. It
compares answers between students and checks which websites (domain names only) were open during
the exam. It never decides that anyone cheated. We want to find out whether its ordering helps staff
find genuine problems faster than a simple ordering, without wasting their time on false alarms or
treating some groups of students unfairly.

We will do this in two stages. In Stage A, volunteers sit an **ungraded practice exam**; some are
secretly asked to do specific things (for example, reword a provided answer), so we know the right
answer when we check what ExamGuard found. In Stage B, ExamGuard runs **silently alongside real
exams** of students who agreed; its output is not used for any academic decision during the study.

## 2. Research question and hypotheses

See [RESEARCH_PROTOCOL.md](../RESEARCH_PROTOCOL.md) sections 1 and 7. Primary measure: recall of
reviewer-confirmed relevant cases within 10 reviews per exam, ExamGuard queue versus baseline queue.

## 3. Participants

| Group | Number | Recruitment | Inclusion | Exclusion |
| --- | --- | --- | --- | --- |
| Stage A volunteers | 24–40 | Open call to second-year BSc Computing students, School of Computing (sample); no relationship to the study team's teaching | Adult students, any programme | Students taught or assessed by the study team this term |
| Stage B candidates | All consenting candidates in 8–15 participating exams (≥ 20 each) | Information sheet with the exam announcement | Enrolled in a participating exam | Withheld consent |
| Reviewers | 3–5 staff | Invitation | Experience marking written exams | Reviewers who teach the cohort being reviewed (Stage B) |

Students under 18 are excluded. No inducement beyond [refreshments / a small voucher for Stage A
only], which is not conditional on completing.

## 4. Procedures

- **Stage A** (60 minutes): consent, a 30–40 minute practice exam with 6–8 short-answer questions
  in ExamGuard with pseudonymous accounts, an instruction card (every participant gets one, most
  say "work independently"), debrief.
- **Stage B**: the exam runs as usual. For consenting candidates, ExamGuard analysis results are
  stored in the study area only. After the exam's normal processes are complete, reviewers label a
  sample of ExamGuard units blind to scores, then review queues in both arms.
- **Reviewers**: training on fabricated calibration units, then sessions of at most 40 units with a
  break every 60 minutes.

## 5. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Study output influences a grade or misconduct case | Shadow mode: no study output enters any academic process (Stage B). Results are kept in separate storage; reviewers are not the examiners for the cohort. |
| Automatic consequences inside the exam platform | By default, focus-loss strikes end an attempt at the limit. **Study exams run with `terminateOnStrikes=false`**: focus losses are recorded for review only and never end an attempt (Runbook prerequisite P1). |
| Feeling of surveillance; pressure to consent | Consent separate from exam registration; declining has no consequence and the exam is identical; withdrawal without reason. Camera, microphone and photo checks are switched off for study exams (`requiresPreflight=false`). |
| Stage A instructed participants feel they "cheated" | Instructions are framed as a research task in an ungraded exercise; debrief explains purpose; no record leaves the study. |
| Re-identification from research data | Pseudonyms at source; no names, emails, student IDs, URLs or page content; small cells (< 20) suppressed; no free text in research data. |
| Reviewer burden or distress | Session limits, opt-out at any time, no requirement to make misconduct judgements. |
| Biased results for some groups | Subgroup reporting by voluntary broad fields only; stop rule if selection-rate ratio leaves 0.5–2.0. |

## 6. Data

Collected, retained and deleted as in [DPIA.md](DPIA.md). Storage: [approved institutional
storage]. **Never uploaded to Kaggle or any public service; never committed to the code
repository.** Aggregate results only are published.

## 7. Consent

Information sheet and consent form: [PARTICIPANT_INFORMATION.md](PARTICIPANT_INFORMATION.md).
Withdrawal is possible until 2027-07-31, the analysis lock (sample); after that, data already pseudonymised into
aggregates cannot be separated.

## 8. Dissemination

A research model card and a report containing aggregate results, limitations and failure cases.
No individual-level data. Participants can request the summary.

## 9. Declarations

- No automatic sanctions, grade changes or "cheating probability" outputs at any stage.
- Pre-registered hypotheses and analysis plan (Protocol sections 1 and 9); H1 is the single
  confirmatory test.
- Agreement gate: no performance result is reported unless reviewer agreement (κ and α) ≥ 0.60.
