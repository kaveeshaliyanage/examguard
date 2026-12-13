# HTTP API

Base path `/api`. JSON only. Staff endpoints require `Authorization: Bearer <staff token>`.
Candidate endpoints require an `ATTEMPT`-scoped token from `/public/join`; collector event endpoints
require the separate `COLLECTOR`-scoped token. Student-account endpoints require the token from
`/student/auth/login` (`role=STUDENT`, `scope=ACCOUNT`). Error shape:

```json
{ "timestamp": "2026-11-01T10:00:00Z", "status": 400, "error": "Bad Request",
  "message": "Human readable cause", "path": "/api/exams" }
```

Scores are review priority 0-100, bands `LOW | MEDIUM | HIGH | CRITICAL`.

## Public

### `GET /health`
Process liveness only; it does not contact dependencies.
```json
{ "status": "UP" }
```

### `GET /ready`
Readiness for the database, analysis service and code runner. Returns `200` only when all three are
available; otherwise returns `503` with `status: "DEGRADED"` and each dependency marked `UP` or `DOWN`.
```json
{ "status": "UP", "database": "UP", "analysis": "UP", "runner": "UP" }
```

### `POST /auth/login`
```json
{ "email": "lecturer@examguard.local", "password": "Lecturer123!" }
```
```json
{ "token": "<jwt>", "user": { "id": 2, "email": "lecturer@examguard.local",
  "displayName": "Demo Lecturer", "role": "LECTURER" } }
```
Staff only (`ADMIN`, `LECTURER`, `REVIEWER`). A student account is refused with 401
`Students sign in at the student portal`; students use `POST /student/auth/login`.

### `GET /auth/me`
Returns the same `user` object.

### Sessions and passwords

Every issued token (staff, student account, attempt, collector) is recorded in `auth_session` by its
`jti`. Each request re-validates the session, so revoking it takes effect immediately, and a password
change, reset, role change or disable bumps the user's `token_version` and ends every session.

| Endpoint | Auth | Behaviour |
| --- | --- | --- |
| `POST /auth/logout` | any token | `204`; revokes the calling session |
| `POST /auth/logout-all` | staff or student account | `204`; revokes every session of the account |
| `POST /auth/change-password` | staff or student account | `{ "currentPassword", "newPassword" }` → `204`; wrong current password `400`; revokes every session, including the caller's |
| `POST /auth/forgot-password` | public | `{ "email" }` → always `202`, whether or not the account exists. Queues an encrypted reset email through the outbox. Throttled per client address and email (`429` with `Retry-After`) |
| `POST /auth/reset-password` | public | `{ "token", "newPassword" }` → `204`; single use, expires, `400` "Reset link is invalid or has expired" otherwise. Revokes every session |

Passwords must be 12–100 characters and at most 72 UTF-8 bytes (`PASSWORD_MIN_LENGTH` can raise the
minimum). The reset email links to `PASSWORD_RESET_URL?token=…`; the frontend page drops the token from
the address bar as soon as it has read it.

Login, registration, PIN joins, password resets and admin actions share a database-backed throttle
(`auth_throttle`), so limits hold across replicas and restarts.

### `POST /public/join`
```json
{ "examCode": "DEMO-101", "candidateCode": "C001", "accessPin": "246810" }
```
Creating a new attempt needs the two codes, subject to the exam window, PIN and roster. `accessPin` is
required when the exam has the PIN gate on (`requiresPin`), and is ignored when a PIN has never been
issued. Resuming an existing attempt needs its proof instead of the PIN:
`"resumeToken": "<attempt jwt from the first join>"`, or the owning student account through
`POST /student/attempts/join`; this endpoint is permit-all and ignores `Authorization`. Anything else
returns 403 `A resume token is required to continue this attempt`, and a token for another attempt
returns 403 as well. An in-progress attempt stays resumable after `closesAt`.
```json
{
  "attemptId": 1,
  "sessionToken": "<attempt-scoped jwt>",
  "collectorToken": "<distinct collector-scoped jwt for extension events only>",
  "status": "IN_PROGRESS",
  "startedAt": "2026-11-01T09:00:00Z",
  "activeStartedAt": "2026-11-01T09:04:00Z",
  "preflightCompletedAt": "2026-11-01T09:04:00Z",
  "requiresPreflight": true,
  "autoSubmitted": false,
  "submittedAt": null,
  "serverNow": "2026-11-01T09:10:00Z",
  "exam": {
    "id": 1, "code": "DEMO-101", "title": "Demo Examination",
    "durationMinutes": 60,
    "questions": [ { "id": 1, "orderIndex": 1, "prompt": "...", "maxWords": 200 } ]
  },
  "answers": [ { "questionId": 1, "text": "...", "revisionNo": 3, "savedAt": "..." } ]
}
```
`startedAt` is when the attempt was opened. `activeStartedAt` is when the exam clock actually starts
(the preflight confirmation, or the join for exams without the wizard) and is `null` until then;
`preflightCompletedAt` mirrors it for supervised exams. The deadline is
`activeStartedAt + durationMinutes`.

Join rules:

- `409` if the attempt is already submitted or terminated.
- `409` when starting a **new** attempt outside the schedule (`opensAt` future → "This exam opens at …",
  `closesAt` past → "This exam closed at …"). An attempt already `IN_PROGRESS` always resumes, even
  after `closesAt`, so saved answers are never stranded.
- PIN gate: when the exam has `requiresPin` on but no PIN has been issued yet, a new join is `409`
  ("The exam PIN has not been issued yet"). A wrong or superseded PIN is `403`. Five failures for the
  same exam code and client address within ten minutes make further attempts `429`. A valid PIN clears
  the counter. Rotating the PIN only affects new joins; resumes by token or account are unaffected.
- When the exam has a non-empty roster, `403` unless the signed-in account's email is enrolled
  (case-insensitive). Guests (no account token) are refused with `403` and pointed at sign-in.
  Exams without a roster keep open join by code, and enrolment is only checked when a new attempt is
  created.

## Candidate (attempt or collector token)

### `GET /attempts/{attemptId}`
Same shape as the join response minus the token, plus `lastSeenAt`, `strikeCount`, `maxStrikes`,
`terminatedAt` and `terminationReason`.

### `POST /attempts/{attemptId}/preflight`
```json
{
  "fullscreen": true, "connectionOk": true, "deviceOk": true, "micOk": true,
  "noiseOk": true, "cameraOk": true, "faceDetected": true, "gazeOnScreen": true,
  "noiseLevel": "-52 dBFS",
  "photoDataUrl": "data:image/jpeg;base64,...",
  "checks": { "gazeMethod": "native", "ambientNoiseDb": -52, "connectionMs": 84 }
}
```
```json
{ "completedAt": "...", "activeStartedAt": "...", "deadlineAt": "...",
  "durationMinutes": 60, "serverNow": "..." }
```
Confirms the supervised pre-exam window. Every check must be `true`, otherwise `400`; the photo must
be a `data:image/...` URL. Confirmation is what starts the clock: `activeStartedAt`, `startedAt` and
`preflightCompletedAt` become the server's now, and the deadline is `activeStartedAt + duration`.
Idempotent — a second call returns the first confirmation unchanged. The client `checks` are stored
next to the server booleans for staff review but cannot overwrite them.

For an exam with `requiresPreflight`, `PUT answers` and `POST submit` return `409` until the preflight
is confirmed. After the deadline, `PUT answers` returns `409` ("Time is up …") and the scheduler
auto-submits the attempt at its deadline: saved revisions are kept, unanswered questions stay
unanswered, and grading runs exactly as a manual submit.

### `PUT /attempts/{attemptId}/answers/{questionId}`
```json
{ "text": "Answer text", "clientSeq": 12 }
```
```json
{ "questionId": 1, "revisionNo": 4, "savedAt": "...", "wordCount": 41 }
```
Creates an immutable revision. `clientSeq` protects against out-of-order retries: a sequence lower
than the last accepted one is ignored and the current revision is returned. Prose is
whitespace-collapsed; text on `CODE` questions is kept byte for byte (only CRLF/CR becomes LF) because
indentation and line breaks are part of the answer.

### `POST /attempts/{attemptId}/submit`
```json
{ "late": false }
```
```json
{ "attemptId": 1, "status": "SUBMITTED", "submittedAt": "...", "late": false }
```
Submission is idempotent. A manual submit at or after the deadline uses the same canonical expiry
representation as the scheduler: `status=SUBMITTED`, `autoSubmitted=true`, `submittedAt=deadline` and
`late=false`. Answers saved before the deadline are retained. After committing, automatic coding
questions are judged in the sandbox; a runner outage never fails the submission and never awards
zero — the answer stays ungraded until a re-run.

### `POST /attempts/{attemptId}/events`
Requires the `COLLECTOR` token; an `ATTEMPT` token is refused.
```json
{
  "events": [
    { "clientEventId": "uuid", "eventType": "NAVIGATION", "domain": "chegg.com",
      "occurredAt": "2026-11-01T09:12:00Z", "tabId": 42, "metadata": {} },
    { "clientEventId": "uuid2", "eventType": "HEARTBEAT",
      "occurredAt": "2026-11-01T09:13:00Z", "metadata": {} }
  ]
}
```
```json
{ "accepted": 2, "duplicates": 0, "rejected": 0 }
```
Duplicates are detected by `(attemptId, clientEventId)`. Events outside the attempt window plus a
5-minute allowance are rejected. Domain is required for `NAVIGATION`.

### `POST /attempts/{attemptId}/heartbeat`
Requires the `COLLECTOR` token; an `ATTEMPT` token is refused.
```json
{ "coverageStart": "...", "lastSeenAt": "...", "eventCount": 14,
  "domainsObserved": 3, "extensionConnected": true }
```

### `POST /attempts/{attemptId}/integrity/signals`
```json
{ "episodeKey": "focus-1719", "signal": "FOCUS_LOSS",
  "occurredAt": "2026-11-01T09:20:00Z", "clientSeq": 4 }
```
```json
{ "strikeCount": 2, "maxStrikes": 3, "terminateOnStrikes": true, "terminated": false, "status": "IN_PROGRESS" }
```
`signal` is `FOCUS_LOSS`, `FOCUS_RETURN`, `VISIBILITY_HIDDEN`, `FULLSCREEN_EXIT`, `NETWORK_LOST` or
`NETWORK_RESTORED`. Signals are de-duplicated by
`(attemptId, episodeKey, signalType)`, so a retried report never adds a strike and the matching
focus-loss/focus-return pair is retained. When the attempt's `terminateOnStrikes` is true (the
default, copied from the exam at join) the `maxStrikes`-th `FOCUS_LOSS` returns `terminated: true`
with `status: "TERMINATED"`, auto-grades the saved answers and later saves or submits return `409`.
When it is false, strikes keep counting past `maxStrikes` and the attempt continues. Only
`FOCUS_LOSS` counts as a strike; the other signals are informational. `GAZE_AWAY`, `GAZE_RETURN`,
`CAMERA_LOST` and `NOISE_HIGH` are retired and return `400`: ExamGuard does not monitor camera,
gaze or sound during an attempt.

## Student accounts

Register once, then sign in through the student portal. The returned token carries `role=STUDENT` and
`scope=ACCOUNT`; it cannot be used on staff endpoints.

### `POST /student/auth/register`
```json
{ "email": "c001@students.example", "password": "ChangeMe123!", "displayName": "Candidate One" }
```
`201` with `{ "token": "<jwt>", "user": { "id": 5, "email": "...", "displayName": "..." } }`.
Email is unique (`409`), password 8–100 characters.

### `POST /student/auth/login`
Same body shape as staff login, same response as register. Repeated failures for one address are
throttled.

### `GET /student/me`
Returns the signed-in `user` object.

### `POST /student/attempts/join`
Same request and response as `POST /public/join` (including `accessPin` for a PIN-gated exam); the
attempt is linked to the signed-in account, and the roster is checked against that account's email.
The account is proof of ownership, so an attempt already linked to it resumes without `resumeToken`
or PIN; one linked to a different account returns `403`.

### `GET /student/attempts`
```json
[ { "attemptId": 1, "examCode": "DEMO-101", "examTitle": "Demo Examination",
    "status": "SUBMITTED", "startedAt": "...", "submittedAt": "...",
    "scorePoints": 14.5, "maxPoints": 20, "released": true, "strikes": 1 } ]
```

## Exams (staff)

### `GET /exams`
```json
[ { "id": 1, "code": "DEMO-101", "title": "Demo Examination", "status": "OPEN",
    "durationMinutes": 60, "attemptCount": 8, "submittedCount": 8,
    "findingCount": 0, "openFindingCount": 0, "lastAnalysisAt": null,
    "createdAt": "..." } ]
```

### `POST /exams`
```json
{
  "code": "MID-2026",
  "title": "Midterm",
  "description": "Short answers",
  "durationMinutes": 90,
  "allowExtension": true,
  "maxStrikes": 3,
  "instructions": "Close other applications.",
  "opensAt": "2026-11-12T09:00:00Z",
  "closesAt": "2026-11-12T11:00:00Z",
  "requiresPin": true,
  "requiresPreflight": true,
  "questions": [ { "prompt": "Explain ...", "maxWords": 250 } ],
  "resourceRules": [
    { "category": "PERMITTED", "domainPattern": "*.edu", "note": "University resources" },
    { "category": "PROHIBITED", "domainPattern": "chegg.com", "note": "Contract cheating site" }
  ]
}
```
Creates the exam in `DRAFT`, creates questions/rules and an `OWNER` permission for the creator.
`opensAt` and `closesAt` are optional; when both are present `opensAt` must be before `closesAt`.
`maxStrikes` defaults to 3 (range 1–10). `terminateOnStrikes` defaults to `true`; `false` records
focus losses without ever ending the attempt (practice and research exams). `requiresPreflight` defaults to `true` (the supervised
pre-exam window); `requiresPin` defaults to `false` until a PIN is issued or the flag is switched on.
Returns the exam detail.

### `GET /exams/{id}`
Detail: summary fields plus `description`, `allowExtension`, `maxStrikes`, `instructions`, `opensAt`,
`closesAt`, `requiresPin`, `pinConfigured`, `pinIssuedAt`, `pinSentAt`, `requiresPreflight`,
questions, resourceRules and permissions. Also carries the counts
`attemptCount`, `submittedCount`, `findingCount`, `openFindingCount`, `enrollmentCount`,
`releasedCount` and `awaitingReleaseCount`.

### `PATCH /exams/{id}`
Full replacement of the editable settings. Exam **owner only**; writes audit action
`EXAM_SETTINGS_UPDATED` with the changed field names.
```json
{
  "title": "Midterm",
  "description": "Short answers",
  "durationMinutes": 75,
  "allowExtension": false,
  "maxStrikes": 2,
  "instructions": "Close other applications.",
  "opensAt": null,
  "closesAt": null,
  "requiresPin": true,
  "requiresPreflight": false,
  "resourceRules": [ { "category": "PROHIBITED", "domainPattern": "chegg.com", "note": "Cheating site" } ]
}
```
`durationMinutes` is 5–600, `maxStrikes` 1–10, and a present pair must satisfy `opensAt < closesAt`
(otherwise `400`). `resourceRules` replaces the whole set. The **code is immutable** — it is the join
key. Editing stays allowed after candidates join; duration is read from the current exam when the
countdown, save path and expiry sweep evaluate the deadline, so changing it can affect attempts
already under way. It does not rewrite `activeStartedAt` or `preflightCompletedAt`. Switching
`requiresPreflight` on only affects attempts that have not confirmed the wizard yet; attempts already
started keep their saved answers.

### `GET /exams/{id}/roster`
```json
[ { "id": 7, "email": "c001@students.example", "createdAt": "..." } ]
```
Owner, reviewer, viewer or admin. A non-empty roster restricts new joins to enrolled emails.

### `POST /exams/{id}/roster`
```json
{ "email": "c001@students.example" }
```
`201` with the entry. Emails are trimmed, lower-cased and unique per exam (`409` on duplicates);
invalid addresses are `400`. Owner only.

### `DELETE /exams/{id}/roster/{entryId}`
`204`. Owner only. Removing the last entry re-opens join by exam code alone.

### `POST /exams/{id}/pin`
Owner only. Rotates the exam PIN to a new random six digits and transactionally queues one encrypted
email job per roster address when mail is enabled. Only a BCrypt hash is stored; the plaintext is
returned exactly once and is never logged or audited. Rotating invalidates the previous PIN for new
joins and terminally supersedes its pending or failed email jobs.
```json
{ "pin": "246810", "recipients": 42, "emailed": 0, "failedRecipients": [],
  "issuedAt": "...", "sentAt": null, "requiresPin": true, "mailConfigured": true, "queued": 42 }
```
`mailConfigured` is `false` when `MAIL_ENABLED` is off or no mail sender exists, in which case
`queued` is 0 and the lecturer reads the PIN from this one-time response. `emailed` and
`failedRecipients` are retained as legacy response fields and are always `0` and `[]`; delivery now
completes asynchronously. A roster-less exam returns `recipients: 0`; the PIN still works for
code-only joins. SMTP acceptance is not proof of inbox delivery.

### `GET /exams/{id}/pin/deliveries`
Owner only. Returns delivery status for every current or superseded PIN email job:
```json
{
  "pending": 1, "sent": 39, "failed": 1, "deadLetter": 1,
  "deliveries": [{
    "id": 18, "recipient": "c001@students.example", "status": "FAILED", "attempts": 1,
    "nextAttemptAt": "...", "lastAttemptAt": "...", "completedAt": null,
    "errorCode": "SMTP_ERROR", "createdAt": "..."
  }]
}
```
`PENDING` includes queued, in-flight and lease-recovery work. `FAILED` retains its encrypted payload
and retries automatically with backoff. `DEAD_LETTER` has no payload and cannot be retried;
`SUPERSEDED` means a newer PIN replaced it. Successful and terminally failed jobs never expose the PIN.

### `POST /exams/{id}/pin/deliveries/{eventId}/retry`
Owner only. Resets the attempt budget for a `FAILED` current-generation delivery and returns the same
summary as the status endpoint. `409` is returned for pending, sent, dead-lettered or superseded jobs;
a dead-lettered or superseded recipient needs a newly issued PIN.

### `GET /exams/{id}/attempts/{attemptId}/preflight`
Exam viewer or owner. The identity photo captured in the wizard plus its stored checks:
```json
{ "completedAt": "...", "photoTakenAt": "...", "photoDataUrl": "data:image/jpeg;base64,...",
  "photoExpiresAt": "...",
  "checks": { "fullscreen": true, "connectionOk": true, "...": true,
              "noiseLevel": "-52 dBFS", "gazeMethod": "native", "ambientNoiseDb": -52 } }
```
`photoDataUrl` and `checks` are `null` when the attempt skipped the wizard. The photo is decrypted from
`identity_photo` for this response only; `photoDataUrl` and `photoExpiresAt` are `null` once it has been
deleted or its retention period (`PHOTO_RETENTION_DAYS`, default 90) has passed.

### `DELETE /exams/{id}/attempts/{attemptId}/photo`
Exam owner or admin. `204`; `404` when no photo is stored. Audited as `IDENTITY_PHOTO_DELETED`.

### `POST /exams/{id}/erase`
Exam owner or admin. Body `{ "confirmCode": "NET-101" }` must equal the exam code (`400` otherwise).
Refused with `409` while the exam is `OPEN` or any attempt is `IN_PROGRESS`. In one transaction it deletes
the exam with its questions, rules, roster, permissions, candidates, attempts, answer revisions, grades,
activity and integrity events, attempt sessions, identity photos, analysis runs, findings, evidence,
review decisions, queued PIN mail and the exam's audit entries, then writes a single `EXAM_ERASED` audit
entry (exam code, title, per-table counts; no candidate data). Returns
`{ "examCode": "NET-101", "deleted": { "attempts": 12, "...": 0, "exam": 1 } }`.

### `DELETE /exams/{id}/photos`
Exam owner or admin. Deletes every identity photo for the exam and returns `{ "deleted": 3 }`. Audited as
`IDENTITY_PHOTOS_DELETED`. The hourly retention sweep deletes expired photos and audits
`IDENTITY_PHOTOS_EXPIRED` with the count.

### `PATCH /exams/{id}/status`
```json
{ "status": "OPEN" }
```
Allowed: `DRAFT`, `OPEN`, `CLOSED`, `ANALYSED` (the last is set by the analysis run).

### `GET /exams/{id}/attempts`
```json
[ { "attemptId": 1, "candidateCode": "C001", "status": "SUBMITTED",
    "startedAt": "...", "activeStartedAt": "...", "submittedAt": "...", "lastSeenAt": "...",
    "preflightCompletedAt": "...", "autoSubmitted": false, "hasPhoto": true,
    "answerCount": 4, "eventCount": 12, "coveragePercent": 92.5,
    "coverageWarning": false, "lateSubmission": false } ]
```
`activeStartedAt` is the real timer start (preflight confirmation or join) and is `null` while the
wizard is still pending; `autoSubmitted` marks attempts stopped at the deadline by the sweep or a late
manual submit; `hasPhoto` says whether an identity photo is stored.

### `POST /exams/{id}/questions`
Creates one question (`PUT /exams/{id}/questions/{questionId}` updates, `DELETE` removes). Owner only.
Types: `SINGLE_CHOICE`, `MULTI_CHOICE`, `TRUE_FALSE`, `SHORT_ANSWER`, `ESSAY`, `CODE`.
A `TRUE_FALSE` key is `{ "selectedKeys": ["TRUE"] }` or `["FALSE"]`, the same values students submit;
the legacy `A`/`B` spelling is accepted and stored as `TRUE`/`FALSE`.
```json
{
  "prompt": "Read two integers and print their sum",
  "type": "CODE",
  "points": 10,
  "maxWords": 0,
  "content": { "language": "PYTHON", "starterCode": "a, b = map(int, input().split())\n" },
  "answerKey": {
    "tests": [
      { "name": "basic", "input": "1 2\n", "expectedOutput": "3\n" },
      { "name": "edge", "input": "-1 1\n", "expectedOutput": "0\n", "hidden": true }
    ]
  },
  "explanation": "Sum the two integers line by line."
}
```
`content` and `answerKey` stay staff-only for `CODE`: candidates receive just `language` and
`starterCode`. A coding question with at least one usable test case is stored with
`gradingMode: "AUTO"`; without tests it needs a reference solution or rubric and stays `MANUAL`.
At most 20 test cases, each requiring an expected output.

Coding answers are deliberately excluded from the cross-candidate pair and authorship payloads:
two correct solutions naturally look alike, so comparing them would manufacture collusion signals.
Incident payloads still carry every answer. Focus-loss and navigation signals are unaffected.

### `POST /exams/{id}/code-judge`
Re-runs the sandbox for every `AUTO` coding answer on submitted attempts. Owner only.
```json
{ "attemptsJudged": 2, "questionsJudged": 5 }
```
Partial credit is `points × passed / total` (2 decimals, HALF_UP); a compile error scores 0 with a
`COMPILE_ERROR` detail. `MANUAL` grades are never overwritten.

### `GET /exams/{id}/grading`
One row per submitted attempt and question: answer text, revision, answer key, awarded points,
comment, and for coding answers a `detail` with `{ language, passed, total, tests: [{ name, passed,
status, hidden, durationMs }] }`.

### `PUT /attempts/{attemptId}/answers/{questionId}/grade`
```json
{ "awardedPoints": 3.00, "comment": "Part marks for the approach" }
```
Exam review permission: admin, global `REVIEWER`, or a lecturer with `OWNER`/`REVIEWER` on the exam.
A lecturer with only `VIEWER` access receives `403`. Marks the grade `MANUAL` and writes
`ANSWER_GRADED`.

### `POST /exams/{id}/grades/release`
Owner only. Stamps `releasedAt` on graded attempts so students can open their report; returns
`{ "releasedAttempts": 2 }`. Release is one-way and refuses to publish partial marks: if any
not-yet-released attempt still has an answer without an awarded score, the call fails with
`409 Conflict` and the message `n attempt(s) still have ungraded answers. Score every answer before
releasing.` Score the remaining answers first, then release.

### `POST /exams/{id}/analysis-runs`
Synchronously runs both analyses and persists findings. Returns the run resource even when it fails.
```json
{ "id": 3, "status": "COMPLETED", "modelVersion": "rules-1.0",
  "inputHash": "sha256...", "error": null, "findingsCreated": 6,
  "startedAt": "...", "finishedAt": "..." }
```
Only `SUBMITTED` attempts are analysed. Previous `OPEN` findings are marked `SUPERSEDED`.

### `GET /exams/{id}/analysis-runs`
List of run resources, newest first.

### `GET /exams/{id}/findings?type=CANDIDATE_PAIR&status=OPEN`
`type` and `status` optional. Sorted by `priorityScore` descending.
```json
[ { "id": 10, "type": "CANDIDATE_PAIR", "priorityScore": 81.2,
    "priorityBand": "CRITICAL", "status": "OPEN", "candidateA": "C001",
    "candidateB": "C002", "summary": "Strong lexical and rare-phrase overlap ...",
    "coverageWarning": false, "evidenceCount": 4, "createdAt": "..." } ]
```

### `GET /findings?examId=&type=&status=&band=&limit=`
Cross-exam review queue, highest priority first. Staff only: admins and reviewers see every exam,
lecturers only exams they hold `OWNER`/`REVIEWER` access to. All parameters optional; `limit`
defaults to 100 and is clamped to 200. Rows add the exam reference to the exam-scoped summary.
```json
[ { "id": 10, "type": "CANDIDATE_PAIR", "priorityScore": 81.2, "priorityBand": "CRITICAL",
    "status": "OPEN", "candidateA": "C001", "candidateB": "C002", "summary": "...",
    "coverageWarning": false, "evidenceCount": 4, "createdAt": "...",
    "exam": { "id": 1, "code": "DEMO-101", "title": "Demo Examination" } } ]
```
Passing `examId` for an exam the caller cannot view returns `403`.

### `GET /findings/{id}`
```json
{
  "id": 10, "type": "CANDIDATE_PAIR", "priorityScore": 81.2, "priorityBand": "CRITICAL",
  "status": "OPEN", "candidateA": "C001", "candidateB": "C002",
  "summary": "...", "coverageWarning": false, "createdAt": "...",
  "exam": { "id": 1, "code": "DEMO-101", "title": "Demo Examination" },
  "evidence": [ { "id": 31, "source": "PATTERN", "weight": 24.1,
    "questionId": 1, "detail": "4 rare shingles shared ...",
    "metadata": { "shingles": ["..."] }, "createdAt": "..." } ],
  "decisions": [ { "id": 2, "reviewerName": "Demo Lecturer",
    "outcome": "NEEDS_INFO", "rationale": "Ask both candidates ...", "createdAt": "..." } ],
  "pairContext": {
    "questions": [ { "id": 1, "prompt": "..." } ],
    "candidates": [
      { "candidateCode": "C001", "answers": [ { "questionId": 1, "text": "...",
        "revisions": [ { "revisionNo": 1, "text": "...", "savedAt": "..." } ] } ] },
      { "candidateCode": "C002", "answers": [ ... ] }
    ]
  },
  "incidentContext": null
}
```
For incidents, `pairContext` is null and `incidentContext` contains the candidate's observed events
with their rule classification.

### `POST /findings/{id}/decisions`
```json
{ "outcome": "CONFIRMED", "rationale": "Both answers contain the same invented example." }
```
Appends a decision, updates the finding status and writes an audit entry.

### `GET /exams/{id}/audit`
Newest first: `{ id, actor, action, entityType, entityId, detail, createdAt }`.

### `GET /exams/{id}/permissions` / `POST /exams/{id}/permissions`
Target an existing staff user by id or email:
```json
{ "userId": 3, "level": "REVIEWER" }
```
```json
{ "email": "reviewer@examguard.local", "level": "VIEWER" }
```
Admin or exam owner only. `DELETE /exams/{id}/permissions/{userId}` revokes.

## Reports

### `GET /reports/attempts/{attemptId}` and `/reports/attempts/{attemptId}/pdf`
The candidate or staff with exam access. Fields: `examTitle`, `candidateCode`, `status`, `released`,
`scorePoints`, `maxPoints`, per-question marks, correct keys (after release), integrity timeline and
`reviewSignals`. Until release the call fails with `403 "Results have not been released yet"`.
`reviewSignals` carries overlap/authorship aids for staff only; students always receive `[]`.

### `GET /reports/exams/{id}`, `/pdf` and `/csv`
Staff with access to the exam: per-candidate rows and the exam summary; PDF and CSV use the same
payload. This is what the exam detail header exports.

### `GET /reports/admin/overview` and `/reports/admin/overview/pdf`
Admin only: platform-wide counts, band mix, grading/release funnel and AI health, as JSON or PDF.

## Dashboards (staff and students)

`GET /api/dashboard/student` (account token, `role=STUDENT`), `GET /api/dashboard/lecturer` and
`GET /api/dashboard/admin` (staff token).

### Student dashboard
```json
{ "profile": { ... }, "stats": { "totalAttempts": 3, "submitted": 2,
  "terminated": 0, "released": 1, "averagePercentage": 71.5, "strikesThisTerm": 1 },
  "upcoming": [
    { "examId": 9, "code": "NET-101", "title": "Networking Midterm",
      "opensAt": "2026-11-12T09:00:00Z", "closesAt": "2026-11-12T10:00:00Z",
      "openNow": false }
  ],
  "attempts": [ { ... } ] }
```
`upcoming` lists exams the signed-in student is **enrolled in**, that are `OPEN`, and that have no
attempt yet. `openNow` is computed from the schedule; the UI shows "Opens …" otherwise. Joined and
in-progress attempts appear in `attempts`, never twice.

### Lecturer dashboard
Existing fields plus:
```json
{ "distribution": [ { "label": "0-19", "count": 2 } ],
  "integrityTrend": [ { "date": "2026-10-26", "focusLossSignals": 0 } ],
  "bandMix": [ { "band": "HIGH", "count": 1 } ],
  "funnel": [ { "stage": "Attempts", "count": 12 }, { "stage": "Submitted", "count": 9 },
              { "stage": "Graded", "count": 6 }, { "stage": "Released", "count": 3 } ] }
```
`integrityTrend` covers the last 14 UTC days, zero-filled, counting `FOCUS_LOSS` signals for accessible
exams. `bandMix` aggregates the active (`OPEN`/`NEEDS_INFO`/`ESCALATED`) findings. `funnel` is derived
from submitted attempts (`gradedAt`, `releasedAt`).

## Admin

All admin endpoints require an enabled `ADMIN`, are throttled, and are audited.

### `GET /admin/users`
Every account: `{ "id", "email", "displayName", "role", "enabled", "createdAt", "lastLoginAt",
"passwordChangedAt", "disabledAt", "emailVerifiedAt" }`.

### `POST /admin/users`
```json
{ "email": "new@example.org", "displayName": "New Reviewer",
  "password": "a long passphrase", "role": "REVIEWER" }
```
`201` with the user view; `409` when the email exists. The password follows the policy above.

### `PATCH /admin/users/{id}/role`
`{ "role": "LECTURER" }`. Revokes the user's sessions. Administrators cannot demote themselves, and the
last enabled administrator cannot be demoted (`403`/`409`).

### `POST /admin/users/{id}/disable` and `/enable`
Disabling revokes every session, including attempt tokens. Refused for yourself, for the last enabled
administrator, and for a lecturer who owns an open exam or one with an attempt in progress (`409`).

### `POST /admin/users/{id}/force-password-reset`
`202`. Revokes sessions and queues a single-use reset link. The old password works until a new one is set.

### `POST /admin/users/{id}/revoke-sessions`
`204`. Ends every active session for the account.
