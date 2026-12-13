# Data Protection Impact Assessment (draft)

**Processing:** validation study of ExamGuard (Stage A mock study, Stage B shadow pilot).
**Controller:** Example Institute of Technology (sample). **DPO consulted:** Ms Priyanka Wijesekara,
Data Protection Officer, 2027-01-15 (sample). **Review date:** 2027-01-29 (sample).

## 1. Why a DPIA

The study processes data about students in a power-asymmetric setting, including systematic
monitoring of browsing (domain level) during exams and evaluation of an automated ranking tool.

## 2. Data inventory

| Data | Source | Purpose | Lawful basis | Retention |
| --- | --- | --- | --- | --- |
| Participant pseudonym, consent version, consent and withdrawal times | Consent form | Consent management | Consent (UK/EU GDPR Art. 6(1)(a)); research exemption Art. 89 safeguards | Until study end + 5 years (proof of consent) |
| Answer text and revisions | ExamGuard exam | Pair similarity analysis; reviewer labelling | As above | Deleted 6 months after analysis lock |
| Domain-only navigation events, connection and heartbeat times | Browser extension | Incident analysis | As above | As above |
| ExamGuard feature values, priorities, model bundle digest | Analysis service | Evaluation | As above | Aggregates kept; unit-level as above |
| Reviewer ratings, rationale codes, review minutes, decisions | Study reviewers (pseudonymised) | Agreement and pilot outcomes | As above | As above |
| Voluntary broad subgroup fields (answer language, subject, length band) | Participant (optional) | Fairness reporting | Explicit consent | As above |

**Not collected:** names, emails or student IDs in research data; URL paths, queries, page content;
keystrokes, clipboard, screenshots; audio or video; identity photos (pre-exam checks disabled for
study exams); grades and disciplinary outcomes; free-text reviewer comments. Enforced in code by
`app.research.schema.validate_no_forbidden_fields`.

## 3. Necessity and proportionality

- Domain-level browsing is the minimum needed to test the incident features; no page content.
- Answers are needed to test similarity; they stay in approved storage and are never published.
- Pseudonyms at source; the key linking pseudonyms to enrolment is held only by the study's data custodian
  (a named staff member outside the review team and not an examiner of the cohort) and destroyed
  at analysis lock.

## 4. Risks to individuals

| Risk | Likelihood | Severity | Controls | Residual |
| --- | --- | --- | --- | --- |
| Study output used against a student | Low | High | Shadow mode; separate storage; reviewers not the cohort's examiners; no export path to academic systems | Low |
| Re-identification from answers | Medium | Medium | Answers never leave approved storage; aggregate publication; small-cell suppression | Low |
| Function creep (keeping monitoring after the study) | Low | High | Study exams configured separately; extension removal instructions in debrief | Low |
| Data breach | Low | High | Institutional storage controls, access list, audit log, encryption at rest | Low |
| Unfair treatment of a subgroup | Medium | Medium | Voluntary subgroup fields; monitoring by someone outside the review team; stop rule | Low |

## 5. Rights

Access, rectification, erasure and withdrawal through dpo@eit.example (sample). ExamGuard supports per-candidate
erasure; requests are handled within 30 days (the GDPR
one-month limit).

## 6. Sign-off

DPO advice: proceed with the controls above (sample). Measures approved by: Prof. Anura Bandara,
Head of School of Computing (sample). Residual risk accepted by: Research Ethics Committee chair
(sample).
