# ExamGuard user guide

ExamGuard runs online exams and helps staff decide **which submissions to look at first**. It never
decides that anyone cheated. Every flag is a *review priority* (0–100) with evidence, and only a
person records an outcome.

This guide covers each role, the full exam lifecycle, and a hands-on walkthrough using the sample
exam in [`sample-data/net201-exam.json`](sample-data/net201-exam.json). All names and emails in the
sample data are fictional.

## 1. Who does what

| Role | Signs in at | Can | Cannot |
| --- | --- | --- | --- |
| **Administrator** | `/login` | Create staff accounts, change roles, disable/enable, force password resets, end sessions; see every exam, finding and the platform overview report | — |
| **Lecturer (exam owner)** | `/login` | Create and edit exams, questions, resource rules, roster and PIN; open/close the exam; run analysis; grade; release results; export reports; erase data | Touch exams they have no permission on |
| **Lecturer with REVIEWER access** | `/login` | Grade and decide findings on that exam | Change settings, release, erase |
| **Lecturer with VIEWER access** | `/login` | Read the exam, attempts and findings | Grade, decide findings, change anything |
| **Lecturer with INVIGILATOR access** | `/login` | Watch the live attempts list | Grade, decide, change anything |
| **Reviewer** (global role) | `/login` | Review queue across all exams, decide findings, grade | Create or configure exams |
| **Student (account)** | `/join` or `/student` | Join exams (including rostered ones), see a dashboard, read released results and download their PDF | See other students or any integrity flag |
| **Guest candidate** | `/join` | Join an un-rostered exam with exam code + candidate code (+ PIN) | Join rostered exams |
| **Browser extension** (optional) | connected from the attempt page | Send the **domain names** of sites opened during the attempt, plus heartbeats | Send URLs, page content, keystrokes or screenshots |

Demo accounts (created when `SEED_DEMO_DATA=true`):

| Account | Password |
| --- | --- |
| `admin@examguard.local` | `Admin123!` |
| `lecturer@examguard.local` | `Lecturer123!` |
| `reviewer@examguard.local` | `Reviewer123!` |
| `student@examguard.local` | `Student123!` |

## 2. Starting the platform

```bash
cp .env.example .env        # then set JWT_SECRET, RUNNER_TOKEN, ANALYSIS_TOKEN, OUTBOX_MASTER_KEY
docker compose up -d --build
```

| Address | What |
| --- | --- |
| <http://localhost:5173> | Web app (staff and students) |
| <http://localhost:8080/api/ready> | Health of database, analysis service and code runner |
| <http://localhost:8025> | Mailpit: every email the platform sends (PINs, password resets) |

## 3. The exam lifecycle

```
 DRAFT ──open──▶ OPEN ──close──▶ CLOSED ──run analysis──▶ ANALYSED
   │               │                              │
 author         candidates join,          review findings, grade,
 questions,     pre-exam checks,          release results, export,
 rules, PIN     answer, submit            erase when retention ends
```

### 3.1 Administrator: accounts

1. Sign in as admin → **Users** (`/admin/users`).
2. **Add user**: email, display name, a passphrase of at least 12 characters, role `LECTURER` or
   `REVIEWER` (or `ADMIN`).
3. Per user: change role, **Disable** (ends all their sessions at once), **Enable**, **Force
   password reset** (emails a single-use link), **Revoke sessions**.
4. **Admin dashboard** (`/admin`) and the overview PDF show platform-wide counts, the finding band
   mix, the grading/release funnel and AI health.

Safety rules: you cannot demote or disable yourself or the last administrator, or disable a lecturer
who owns an open exam.

### 3.2 Lecturer: create the exam

1. **Exams → New exam** (`/exams/new`). Fill in code (the join key; it can never change), title,
   duration, instructions and optional open/close times.
2. **Questions**: six types are available.

   | Type | Marked by | Answer key |
   | --- | --- | --- |
   | Single choice | automatically | one option |
   | Multiple choice | automatically, partial credit (wrong picks subtract) | the correct options |
   | True / false | automatically | True or False |
   | Short answer | by a person (accepted answers shown as a guide) | accepted answers |
   | Essay | by a person | model answer and/or rubric |
   | Code (Python) | automatically in a sandbox, partial credit per test | test cases (some may be hidden) |

3. **Resource rules**: domains students may (`PERMITTED`) or may not (`PROHIBITED`) visit, with
   wildcards such as `*.eit.example`. Unlisted domains count as unclassified.
4. **Settings** tab:
   - **Focus-loss limit** (1–10) and **End the attempt automatically when the limit is reached**.
     Turn the switch off for practice and research exams: focus losses are then recorded and
     shown to the student but never end the attempt.
   - **Require pre-exam checks and an identity photo** (fullscreen, connection, device, a 2-second
     sound-level check, a one-off camera check and one photo). Camera and microphone are released
     before the exam starts; nothing is monitored during the attempt.
   - **Require the exam PIN**, and **Allow the monitoring extension**.
5. **Roster** (optional): add student emails. A non-empty roster means only those signed-in
   students can join, and the PIN is emailed to them.
6. **Access PIN → Issue PIN**. The six-digit PIN is shown once; give it to candidates at the
   start. Delivery status (sent, pending, failed, retry) is on the same card.
7. **Permissions**: give colleagues `REVIEWER`, `VIEWER` or `INVIGILATOR` access.
8. Set the status to **OPEN** when candidates may join.

### 3.3 Student: sit the exam

1. Go to `/join`. Either sign in with a student account (needed for rostered exams; the attempt
   then appears on the dashboard and can be resumed from any device) or continue as a guest with
   the **exam code**, your **candidate code** and the **PIN**.
2. Read the briefing: duration, strike policy and the rules on sites you may use.
3. If the exam requires pre-exam checks, complete the six steps. The clock starts only when you
   confirm the last step.
4. Answer. Every change autosaves as a new revision; the indicator shows when the server has it.
   Code questions have an editor with the starter code.
5. **Leaving the exam window** (switching tab or application) is recorded as a focus loss. You see
   a warning when you return. On a normal exam the attempt ends at the focus-loss limit; on a
   record-only exam it continues.
6. **Submit**. At the deadline the attempt is submitted automatically with everything saved so far.
7. After the lecturer releases results, open the attempt from the dashboard to see your marks,
   correct answers and explanations, and download the PDF.

Optional extension: load `extension/dist` as an unpacked Chrome extension and connect it with the
collector token shown on the attempt page. It reports only domain names and times.

### 3.4 Invigilator: during the exam

**Exam → Attempts** shows each candidate's state, when the timer really started, saved answers,
extension coverage, and whether an identity photo was stored (**View photo**).

### 3.5 Lecturer and reviewers: after the exam

1. Set the exam to **CLOSED**, then **Run analysis**. Only submitted attempts are analysed.
2. **Findings** tab (or the cross-exam queue for reviewers), highest priority first:

   | Type | What it looks at | Typical evidence |
   | --- | --- | --- |
   | **Pair** | two candidates' prose answers | shared rare wording, aligned edit timing, shared mistakes |
   | **Incident** | one candidate's extension timeline against the resource rules | prohibited visit shortly before an answer change, coverage gaps |
   | **Authorship** | style changes within one candidate's answers | capped at MEDIUM; weak on short answers, treat as a hint only |

   Bands: LOW below 30, MEDIUM 30–54, HIGH 55–74, CRITICAL 75 and above. A priority is **not** a probability of
   misconduct. Coding answers are never paired, because correct solutions naturally look alike.
3. Open a finding: evidence items, both answers side by side with every revision, or the incident
   timeline with each domain's rule.
4. Record a decision with a rationale of at least 10 characters: **Confirmed**, **Dismissed**,
   **Needs info** or **Escalated**. Decisions are appended, never overwritten, and audited. What
   happens next (talking to the student, a panel) is your institution's process, outside ExamGuard.
5. **Grading** tab: objective and code questions are already marked; mark essays and short
   answers against the rubric. **Re-run code judge** if the runner was down at submission.
6. **Release results**. Release is refused while any answer is unmarked, and cannot be undone.
7. **Exports**: exam report as PDF or CSV, per-attempt PDF, and the **Audit** page listing every
   action with who did it and when.

### 3.6 Privacy and retention

- Identity photos are encrypted, expire after `PHOTO_RETENTION_DAYS` (default 90), and can be
  deleted per attempt or for the whole exam.
- **Erase exam** (Settings, exam closed, typing the exam code to confirm) deletes the exam and
  everything linked to it in one step, leaving a single audit entry with counts only.
- Students never see integrity flags or review signals, only their own marks.

## 4. Hands-on walkthrough with the sample exam

The sample exam is **NET-201 Computer Networks – Midterm (sample)**: 7 questions covering every
type, two permitted and two prohibited domain rules, the PIN and pre-exam checks on, and the
record-only strike rule. Its cast of fictional candidates shows each kind of finding:

| Candidate | Behaviour | What you should see |
| --- | --- | --- |
| Nadeesha Perera (student account) | Honest; leaves the window 4 times | 4 strikes recorded, attempt not ended; no pair flag |
| G01, G05 | Honest, independent answers | No HIGH or CRITICAL pair |
| G02 + G03 | Share an unusual "librarian rationing late-return fines" analogy and revise in step | A **CRITICAL pair** at the top of the queue |
| G04 | Visits `homework-help.example`, then rewrites an essay | A **MEDIUM incident** with the visit and the edit on one timeline |
| G06 | Extension never connected | Coverage shown as missing on the Attempts tab |

**Automatic (about 2 minutes):** with the stack running,

```bash
python scripts/usecase_walkthrough.py --report usecase-report.md
```

plays every role through 128 checks and writes a report: accounts, authoring, permissions, PIN
emails, roster refusals, pre-exam checks, strikes (record-only and terminating), extension events,
analysis, all four decision outcomes, grading, the release gate, PDFs and CSV, audit, photo
deletion, erasure, logout and password change. It is safe to re-run (codes get a run suffix).
Afterwards sign in as the lecturer and open the newest `NET-201-…` exam to browse the same data
in the UI.

**By hand in the browser:**

1. Admin: create `t.fernando@eit.example` (lecturer). Lecturer: create the exam from the JSON's
   `exam` section (or use the automatic run), give Dr Fernando `VIEWER`, issue the PIN, open it.
2. In two private windows, join as G02 and G03 with the PIN. Paste the analogy from
   `scripts/usecase_walkthrough.py` (`SHARED_ANALOGY`) into the first essay in both, then edit it
   slightly. Join as G01 and write your own answers. Submit all three.
3. Lecturer: close the exam, **Run analysis**, open the top pair and compare the highlighted
   wording and revision timeline. Record **Needs info** with a rationale.
4. Grading: mark the essays, then **Release results**. Sign in as a student to read the report.
5. Sign in as Dr Fernando: the exam opens read-only; grading and decisions are refused.

## 5. Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `docker compose up` stops with "set ANALYSIS_TOKEN in .env" | Your `.env` predates the current release; copy the new keys from `.env.example` |
| `/api/ready` shows `analysis` or `runner` DOWN | Check `docker compose ps`; analysis still works when the runner is down, but code questions stay unmarked until **Re-run code judge** |
| Joining says "The exam PIN has not been issued yet" | Issue a PIN on the Settings tab, or switch the PIN requirement off |
| A student cannot join a rostered exam | They must sign in with the exact rostered email; guests cannot join rostered exams |
| "Release refused: answers still ungraded" | Mark every essay and short answer on the Grading tab first |
| No PIN email | With mail off, read the PIN from the one-time display; in Compose check Mailpit at <http://localhost:8025> |
