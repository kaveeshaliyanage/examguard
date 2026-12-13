# Data model

MySQL 8, schema managed by Flyway (`backend/src/main/resources/db/migration/mysql/`); the
PostgreSQL mirror lives in `.../postgresql/`. All timestamps are UTC `datetime(6)`. Candidate
identity is a code, not a name; student accounts are optional and only link attempts to an email.

## Tables

### `app_user`
| Column | Notes |
| --- | --- |
| id | bigint PK |
| email | unique, login identity |
| password_hash | BCrypt |
| display_name | shown in audit history |
| role | `ADMIN`, `LECTURER`, `REVIEWER`, `STUDENT` |
| enabled | boolean |
| created_at | |
| token_version | bumped by password change/reset, role change and disable; stale sessions are rejected |
| password_changed_at | set on create, change and reset |
| disabled_at, last_login_at, email_verified_at | nullable lifecycle timestamps |

### `auth_session`
One row per issued token (`jti` unique). `token_type` is `STAFF`/`ACCOUNT` (bound to `user_id`) or
`ATTEMPT`/`COLLECTOR` (bound to `attempt_id`); a check constraint enforces the binding. `revoked_at` and
`revocation_reason` record logout, logout-all, password change/reset and admin actions.

### `password_reset_token`
Only the SHA-256 of the token is stored (`token_hash` unique). Single use (`used_at`), expiring, deleted
when the user changes or resets the password.

### `auth_throttle`
Fixed-window failure counters per `(action, bucket_key_hash)`; the bucket is a hash of the client address
or the normalised email, never the raw value. Rows older than the cleanup retention are removed hourly.

Staff use `app_user` for authentication and review permissions. A candidate may additionally hold an
optional `STUDENT` account linked through `attempt.student_user_id`; candidate identity in an exam is
still the per-exam candidate code, not the account email.

### `exam`
| Column | Notes |
| --- | --- |
| id | PK |
| code | unique, shared with candidates |
| title, description | |
| duration_minutes | |
| status | `DRAFT`, `OPEN`, `CLOSED`, `ANALYSED` |
| created_by | FK app_user |
| opens_at, closes_at | nullable |
| allow_extension | boolean |
| requires_pin | boolean, default false; gates new joins once a PIN is issued |
| access_pin_hash | BCrypt hash of the 6-digit PIN, nullable; plaintext is never stored |
| access_pin_issued_at, access_pin_sent_at | issue time and time every current-generation email was accepted |
| requires_preflight | boolean, default true; supervised pre-exam window |
| terminate_on_strikes | boolean, default true (V12); false records focus-loss strikes without ending the attempt |
| created_at | |

### `exam_enrollment`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id | FK exam |
| email | trimmed and lower-cased |
| created_at | |
| unique | (exam_id, email) |

A non-empty roster limits new joins to these addresses and is the PIN email distribution list.

### `outbox_event`
Durable background jobs created in the same transaction as their domain change. PIN payloads are
AES-256-GCM envelope-encrypted; plaintext PINs are never stored here.

| Column | Notes |
| --- | --- |
| `id` | PK |
| `aggregate_type`, `aggregate_id`, `event_type` | owning domain object and handler key |
| `idempotency_key` | unique SHA-256 fingerprint of the logical delivery key |
| `recipient` | delivery address; no message body or PIN |
| `payload_ciphertext`, `key_id` | encrypted payload and master-key version; cleared after success or terminal failure |
| `status` | `PENDING`, `SENT`, `FAILED`, `DEAD_LETTER` |
| `attempt_count` | claims made; explicit operator retry resets it |
| `next_attempt_at` | due time or current claim lease expiry |
| `last_attempt_at`, `completed_at` | attempt and terminal timestamps |
| `claimed_by` | worker claim owner; stale workers cannot finalize a reclaimed lease |
| `error_code` | sanitized code such as `SMTP_ERROR` or `SUPERSEDED`; never a raw exception |
| `created_at`, `updated_at` | server timestamps |

`PENDING` and `FAILED` are retryable. Claims atomically move a due job to `PENDING` and advance
`next_attempt_at` as a lease. Expired leases are recoverable after a crash. PIN rotation marks older
pending and failed jobs `DEAD_LETTER/SUPERSEDED` and removes their ciphertext. Indexes support due-job
polling and per-exam delivery history.

### `exam_permission`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id | FK exam |
| user_id | FK app_user |
| level | `OWNER`, `REVIEWER`, `VIEWER` |
| unique | (exam_id, user_id) |

### `question`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id | FK exam |
| order_index | unique per exam |
| prompt | |
| max_words | |
| type | `SINGLE_CHOICE`, `MULTI_CHOICE`, `TRUE_FALSE`, `SHORT_ANSWER`, `ESSAY`, `CODE` |
| points | maximum marks |
| grading_mode | `AUTO` or `MANUAL` |
| content_json | typed-question content such as choices, language and starter code |
| answer_key_json | staff-only correct options, reference answer or coding tests |
| explanation | optional staff-facing rubric or explanation |

### `resource_rule`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id | FK exam |
| category | `PERMITTED`, `PROHIBITED`, `UNCLASSIFIED` |
| domain_pattern | exact, `*.suffix`, or `re:<regex>` |
| note | lecturer-facing explanation |

### `candidate`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id | FK exam |
| code | unique per exam |
| display_label | optional, still pseudonymous |
| unique | (exam_id, code) |

### `attempt`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id, candidate_id | unique pair; one attempt per candidate |
| student_user_id | nullable FK `app_user`; links a resume to the signed-in student account |
| status | `IN_PROGRESS`, `SUBMITTED`, `TERMINATED` |
| started_at | join time; rewritten when the preflight is confirmed |
| active_started_at | when the exam clock starts; nullable until the preflight is confirmed |
| preflight_completed_at | nullable; set with `active_started_at` |
| preflight_json | the 8 check booleans plus client diagnostics |
| profile_photo | legacy plaintext photo; always null after V9 (encrypted into `identity_photo` at startup) |
| photo_taken_at | nullable |
| duration_minutes | exam duration copied at join (V8); the deadline is `active_started_at + duration_minutes`, so editing the exam never moves a running attempt |
| auto_submitted | true when the deadline sweep or a late manual submit stopped the attempt |
| submitted_at, last_seen_at | server timestamps; deadline expiry uses the exact deadline |
| extension_connected | set by `EXTENSION_CONNECTED` event |
| late_submission | legacy compatibility flag; new canonical submissions set it false |
| strike_count, max_strikes | focus-loss count and configured limit |
| terminate_on_strikes | copied from the exam at join (V12); false records strikes past the limit without terminating |
| terminated_at, termination_reason | set when the strike limit ends the attempt |
| score_points, max_points, graded_at, released_at | result totals and release gate |
| created_at | |

The deadline is `active_started_at + duration_minutes`; the expiry sweep and the save path read the
same clock. Deadline expiry is canonicalized as `SUBMITTED` with `autoSubmitted=true`,
`submittedAt=deadline` and `lateSubmission=false`. Index `(status, active_started_at)` supports the sweep.

### `identity_photo`
| Column | Notes |
| --- | --- |
| attempt_id | PK and FK `attempt` (cascade delete) |
| key_id, ciphertext | AES-256-GCM envelope under the outbox master key with the `identity-photo` purpose bound into the AAD |
| taken_at | capture time |
| expires_at | `taken_at + PHOTO_RETENTION_DAYS` (default 90); expired photos are never returned and are deleted hourly |
| created_at | |

### `answer_revision`
Immutable. The current answer is the highest revision number for an attempt/question.

| Column | Notes |
| --- | --- |
| id | PK |
| attempt_id, question_id | FK |
| revision_no | unique per attempt/question |
| text | answer body (text) |
| selected_options | JSON text, for future MCQ snapshots |
| client_seq | client-provided monotonic sequence |
| saved_at | server timestamp |

### `answer_grade`
One current grade per attempt/question.

| Column | Notes |
| --- | --- |
| id | PK |
| attempt_id, question_id | FK; unique pair |
| awarded_points, max_points | awarded and possible marks |
| mode | `AUTO` or `MANUAL` |
| graded_by | nullable FK app_user for human marking |
| comment | optional feedback |
| graded_at | server timestamp |
| detail_json | coding judge results, including per-test status |

### `integrity_event`
Immutable integrity signal. `strike_index` is set only for strike-counted `FOCUS_LOSS` events.

| Column | Notes |
| --- | --- |
| id | PK |
| attempt_id | FK |
| episode_key | client correlation key for one loss/return episode |
| signal_type | integrity signal enum |
| strike_index | nullable focus-loss strike number |
| occurred_at, received_at | client event time and server receipt time |
| client_seq | optional monotonic client sequence |
| metadata_json | small signal metadata |
| unique | `(attempt_id, episode_key, signal_type)`; both loss and return survive, retries do not duplicate |

### `activity_event`
| Column | Notes |
| --- | --- |
| id | PK |
| attempt_id | FK |
| client_event_id | unique per attempt; idempotency key |
| event_type | `NAVIGATION`, `HEARTBEAT`, `TAB_HIDDEN`, `TAB_VISIBLE`, `EXTENSION_CONNECTED`, `EXTENSION_DISCONNECTED` |
| domain | registrable domain only; null for non-navigation events |
| occurred_at | client event time |
| received_at | server time |
| tab_id | optional |
| metadata_json | small, no page content |
| index | (attempt_id, occurred_at) |

No URL paths, page titles, keystrokes or screenshots are stored.

### `analysis_run`
| Column | Notes |
| --- | --- |
| id | PK |
| exam_id | FK |
| status | `PENDING`, `RUNNING`, `COMPLETED`, `FAILED` |
| model_version | returned by the AI service |
| input_hash | SHA-256 of both payloads, for reproducibility |
| error | nullable |
| created_by | FK app_user |
| started_at, finished_at | |

### `finding`
One table for both outputs; `type` and nullability encode the difference.

| Column | Notes |
| --- | --- |
| id | PK |
| exam_id, analysis_run_id | FK |
| type | `CANDIDATE_INCIDENT`, `CANDIDATE_PAIR`, `CANDIDATE_AUTHORSHIP` |
| candidate_a_id | FK candidate (always set) |
| candidate_b_id | FK candidate (pair only, else null) |
| question_id | optional focal question |
| priority_score | double 0-100, review priority |
| priority_band | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| coverage_warning | boolean |
| status | `OPEN`, `CONFIRMED`, `DISMISSED`, `NEEDS_INFO`, `ESCALATED`, `SUPERSEDED` |
| summary | short human-readable explanation |
| created_at | |

Invariant: `(type = 'CANDIDATE_PAIR') = (candidate_b_id IS NOT NULL)`.
Authorship findings carry one candidate and are capped at 54/MEDIUM.

### `evidence_item`
| Column | Notes |
| --- | --- |
| id | PK |
| finding_id | FK, cascade delete |
| source | `SIMILARITY`, `PATTERN`, `TIMING`, `ACTIVITY`, `ANSWER_CHANGE`, `COVERAGE`, `AUTHORSHIP` |
| weight | contribution to the priority score, 0-100 |
| question_id | optional |
| detail | human-readable explanation |
| metadata_json | raw feature values for audit |
| created_at | |

### `review_decision`
Append-only. A finding's status is derived from the latest decision, while history is retained.

| Column | Notes |
| --- | --- |
| id | PK |
| finding_id | FK |
| reviewer_id | FK app_user |
| outcome | `CONFIRMED`, `DISMISSED`, `NEEDS_INFO`, `ESCALATED` |
| rationale | required free text |
| created_at | |

### `audit_log`
| Column | Notes |
| --- | --- |
| id | PK |
| actor_user_id | FK app_user, nullable for system |
| action | e.g. `FINDING_DECISION`, `ANALYSIS_STARTED`, `EXAM_CREATED` |
| entity_type, entity_id | |
| detail_json | |
| created_at | |

## Row level security (PostgreSQL)

Migration V10 enables RLS on every application table without policies and without `FORCE`
(`flyway_schema_history` is skipped: Flyway locks it while migrating, and it holds only checksums). The schema owner
(the application and Flyway) keeps full access; any other role sees nothing. Every new PostgreSQL
migration that creates a table must run `ALTER TABLE … ENABLE ROW LEVEL SECURITY` for it, and
`PostgresSchemaTests.everyTableHasRowLevelSecurityEnabled` fails in the `backend-postgres` CI job
when one is missed. MySQL has no RLS; its V10 is a no-op that keeps the version numbers aligned.

## Python-side payload contracts

The analysis service receives **three distinct schemas**:

- `PairAnalysisRequest`: exam id, questions, candidates with answers and revisions. No events, no
  domains, no coverage fields.
- `IncidentAnalysisRequest`: one candidate's answers/revisions, activity events, monitoring window,
  exam duration and resource rules. No other candidate's answers.
- `AuthorshipAnalysisRequest`: one candidate's prose answers and revisions only. No events, resource
  rules or other candidates.

Pydantic models use `extra="forbid"`, so accidental cross-contamination fails loudly.

## Reproducibility

An analysis run stores `model_version` and `input_hash`. Evidence stores raw feature values in
`metadata_json`. Re-running the same input against the same model version should produce the same
findings; the hash makes that checkable.
