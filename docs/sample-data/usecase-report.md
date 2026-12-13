# ExamGuard use-case walkthrough report

Run: 12131324 · API http://localhost:8080/api · 128/128 checks passed

All people, emails and answers are fictional sample data.


## 0. Platform health

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | public | GET /health | HTTP 200; UP |
| PASS | public | GET /ready (database, analysis, runner) | HTTP 200; db UP, analysis UP, runner UP |

## 1. Administrator: accounts and access

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | admin | Sign in | HTTP 200; ADMIN |
| PASS | lecturer | Sign in | HTTP 200 |
| PASS | reviewer | Sign in | HTTP 200 |
| PASS | admin | Create lecturer account (Dr Tharindu Fernando) | HTTP 201; id 15 |
| PASS | admin | Create reviewer account (Ms Sachini Jayasinghe) | HTTP 201 |
| PASS | admin | Change her role REVIEWER -> LECTURER (sessions revoked) | HTTP 200 |
| PASS | admin | Duplicate email refused | HTTP 409 |
| PASS | admin | List users | HTTP 200; 16 accounts |
| PASS | viewer | New lecturer signs in | HTTP 200 |
| PASS | invigilator | New lecturer signs in | HTTP 200 |
| PASS | admin | Disable account | HTTP 200 |
| PASS | invigilator | Disabled account's session is refused | HTTP 401 |
| PASS | admin | Re-enable account | HTTP 200 |
| PASS | invigilator | Signs in again | HTTP 200 |
| PASS | admin | Force password reset (queues reset email) | HTTP 202 |
| PASS | lecturer | Lecturer cannot use admin endpoints | HTTP 403 |

## 2. Students: registration and sign-in

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | student | Register (Nadeesha Perera) | HTTP 201 |
| PASS | student | Register (Kasun Silva) | HTTP 201 |
| PASS | student | Register (not enrolled in NET-202) | HTTP 201 |
| PASS | student | Sign in at the student portal | HTTP 200 |
| PASS | student | Student cannot sign in at the staff login | HTTP 401 |
| PASS | student | Student token refused on staff endpoint | HTTP 403 |

## 3. Lecturer: authoring NET-201

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | lecturer | Create exam NET-201-12131324 (7 questions, 6 types, 4 resource rules) | HTTP 201; status DRAFT, 7 questions, terminateOnStrikes False |
| PASS | lecturer | Add an extra question | HTTP 201 |
| PASS | lecturer | Edit the extra question | HTTP 200 |
| PASS | lecturer | Delete the extra question | HTTP 204 |
| PASS | reviewer | Reviewer cannot edit settings (owner only) | HTTP 403 |
| PASS | lecturer | Grant VIEWER to Dr Fernando | HTTP 200 |
| PASS | lecturer | Grant INVIGILATOR to Ms Jayasinghe | HTTP 200 |
| PASS | lecturer | Grant REVIEWER to the reviewer | HTTP 200 |
| PASS | viewer | Viewer can open the exam | HTTP 200 |
| PASS | viewer | Viewer cannot change settings | HTTP 403 |
| PASS | student | Joining a DRAFT exam is refused | HTTP 409 |
| PASS | lecturer | Issue the exam PIN | HTTP 200; PIN shown once, recipients 0 |
| PASS | lecturer | Open the exam | HTTP 200 |

## 4. Candidates sit NET-201 (student account, guests, extension)

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | guest | Wrong PIN refused | HTTP 403 |
| PASS | student | Join with PIN via student account | HTTP 200; attempt 24, requiresPreflight True |
| PASS | student | Answering before pre-exam checks is refused | HTTP 409 |
| PASS | student | Pre-exam checks + identity photo start the clock | HTTP 200; deadline 2026-12-13T08:54:06.643693Z |
| PASS | student | Resume without PIN through the account | HTTP 200 |
| PASS | student | Answer all 7 questions (choice, short, 2 essays, code) |  |
| PASS | student | 4 focus losses on a record-only exam: still IN_PROGRESS | strikes 4, terminated False |
| PASS | student | Retired camera signal refused | HTTP 400 |
| PASS | student | Attempt token refused for extension events | HTTP 403 |
| PASS | guest | G01 joins with PIN and completes pre-exam checks | HTTP 200 |
| PASS | guest | G02 joins with PIN and completes pre-exam checks | HTTP 200 |
| PASS | guest | G03 joins with PIN and completes pre-exam checks | HTTP 200 |
| PASS | guest | G04 joins with PIN and completes pre-exam checks | HTTP 200 |
| PASS | guest | G05 joins with PIN and completes pre-exam checks | HTTP 200 |
| PASS | guest | G06 joins with PIN and completes pre-exam checks | HTTP 200 |
| PASS | guest | Resume needs the attempt token, not the PIN | HTTP 403 |
| PASS | guest | Resume with the attempt token | HTTP 200 |
| PASS | guest | G02 and G03 write and revise matching essays |  |
| PASS | extension | G04 visits homework-help.example (domain only) | HTTP 200; accepted 3 |
| PASS | extension | Duplicate event ids are de-duplicated | HTTP 200; accepted 1, duplicates 1 |
| PASS | invigilator | Invigilator watches the live attempts list | HTTP 200; 7 attempts, 7 in progress |
| PASS | invigilator | Invigilator cannot grade | HTTP 403 |
| PASS | student | S-ACCOUNT submits | HTTP 200 |
| PASS | guest | G01 submits | HTTP 200 |
| PASS | guest | G02 submits | HTTP 200 |
| PASS | guest | G03 submits | HTTP 200 |
| PASS | guest | G04 submits | HTTP 200 |
| PASS | guest | G05 submits | HTTP 200 |
| PASS | guest | G06 submits | HTTP 200 |
| PASS | student | Saving after submission is refused | HTTP 409 |
| PASS | student | Report before release is refused | HTTP 403 |

## 5. NET-202: roster, PIN email and automatic termination

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | lecturer | Create NET-202-12131324 (default strike rule) | HTTP 201 |
| PASS | lecturer | Enrol n.perera.12131324 | HTTP 201 |
| PASS | lecturer | Enrol k.silva.12131324 | HTTP 201 |
| PASS | lecturer | Duplicate enrolment refused | HTTP 409 |
| PASS | lecturer | Issue PIN: emails queued to the roster | HTTP 200; recipients 2, queued 2, mail True |
| PASS | mail | Both PIN emails reach the Mailpit inbox | 2 delivered |
| PASS | lecturer | PIN delivery status | HTTP 200; sent 2, pending 0, failed 0 |
| PASS | student | Non-enrolled student refused | HTTP 403 |
| PASS | guest | Guest refused on a rostered exam | HTTP 403 |
| PASS | student | Enrolled exam appears on Kasun's dashboard | HTTP 200; upcoming ['NET-202-12131324'] |
| PASS | student | Kasun joins (no pre-exam checks on this exam) | HTTP 200 |
| PASS | student | Third focus loss terminates the attempt | strikes 3, status TERMINATED |
| PASS | student | Answers after termination refused | HTTP 409 |

## 6. Analysis and integrity review (NET-201)

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | lecturer | Close the exam | HTTP 200 |
| PASS | lecturer | Run analysis | HTTP 200; COMPLETED, model rules-1.0, findings 10 |
| PASS | reviewer | Exam findings queue (highest priority first) | HTTP 200; 10 findings |
| PASS | system | Collusion pair G02 & G03 is queued for review | priority 86.2 CRITICAL |
| PASS | system | Prohibited-site incident for G04 is queued | priority 34.87 MEDIUM |
| PASS | system | No HIGH/CRITICAL pair involving independent writers | 0 high pairs |
| PASS | admin | Cross-exam review queue | HTTP 200; 10 rows |
| PASS | viewer | Viewer can read findings | HTTP 200 |
| PASS | reviewer | Open pair evidence and answer revisions | HTTP 200; 3 evidence items, 2 candidates |
| PASS | viewer | Viewer cannot record a decision | HTTP 403 |
| PASS | reviewer | Rationale under 10 characters refused | HTTP 400 |
| PASS | reviewer | Decision NEEDS_INFO | HTTP 200 |
| PASS | lecturer | Decision ESCALATED after the follow-up | HTTP 200 |
| PASS | reviewer | Open incident timeline | HTTP 200; 5 events |
| PASS | reviewer | Decision CONFIRMED | HTTP 200 |
| PASS | reviewer | Decision DISMISSED on CANDIDATE_AUTHORSHIP | HTTP 200 |

## 7. Grading, code judging and results release

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | lecturer | Re-run the code judge | HTTP 200; attempts 7, questions 7 |
| PASS | lecturer | Grading sheet | HTTP 200; 49 rows, 21 need a mark |
| PASS | runner | Sandbox judged the coding answers | S-ACCOUNT 2/2, G01 2/2, G02 2/2, G03 2/2 |
| PASS | lecturer | Release refused while answers are ungraded | HTTP 409 |
| PASS | viewer | Viewer cannot grade | HTTP 403 |
| PASS | lecturer+reviewer | Mark every essay and short answer | 21 answers marked |
| PASS | lecturer | Release results | HTTP 200; 7 attempts released |
| PASS | student | Student reads the released report | HTTP 200; 24.4/33.0, reviewSignals 0 (always empty for students) |
| PASS | student | Download own PDF report | HTTP 200, 31640 bytes |
| PASS | student | Cannot read another candidate's report | HTTP 403 |
| PASS | student | Student dashboard | HTTP 200; attempts 1, released 1 |

## 8. Reports, dashboards and audit trail

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | lecturer | Exam report (JSON) | HTTP 200 |
| PASS | lecturer | Exam report (PDF) | HTTP 200, 34313 bytes |
| PASS | lecturer | Exam report (CSV) | HTTP 200, 484 bytes |
| PASS | lecturer | Lecturer dashboard | HTTP 200; funnel [('Attempts', 30), ('Submitted', 28), ('Graded', 18), ('Released', 16)] |
| PASS | admin | Admin dashboard | HTTP 200 |
| PASS | admin | Platform overview report | HTTP 200 |
| PASS | admin | Platform overview PDF | HTTP 200 |
| PASS | lecturer | Overview report is admin only | HTTP 403 |
| PASS | lecturer | Audit trail | HTTP 200; 53 entries: ['ANALYSIS_COMPLETED', 'ANALYSIS_STARTED', 'ANSWER_GRADED', 'ATTEMPT_LINKED', 'CANDIDATE_ADDED', 'EXAM_CREATED', 'EXAM_PIN_ISSUED', 'EXAM_STATUS_CHANGED', 'FINDING_DECISION', 'GRADES_RELEASED', 'PERMISSION_GRANTED', 'PREFLIGHT_COMPLETED'] |

## 9. Privacy: photos and erasure

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | lecturer | View a candidate's pre-exam photo and checks | HTTP 200; photo stored, expires 2027-03-13T07:54:06.643693Z |
| PASS | lecturer | Delete one photo | HTTP 204 |
| PASS | lecturer | Delete every photo for the exam | HTTP 200; deleted 6 |
| PASS | lecturer | Erase refused with a wrong confirmation code | HTTP 400 |
| PASS | lecturer | Erase NET-202-12131324 completely | HTTP 200; deleted {'reviewDecisions': 0, 'evidenceItems': 0, 'findings': 0, 'analysisRuns': 0, 'answerGrades': 3, 'answerRevisions': 1, 'activityEvents': 0, 'integrityEvents': 3, 'sessions': 2, 'identityPhotos': 0, 'attempts': 1, 'candidates': 1, 'questions': 3, 'resourceRules': 0, 'enrollments': 2, 'permissions': 1, 'queuedEmails': 2, 'auditEntries': 9, 'exam': 1} |
| PASS | lecturer | Erased exam is gone (no access, nothing returned) | HTTP 403 |

## 10. Sessions and passwords

| Result | Role | Step | Detail |
| --- | --- | --- | --- |
| PASS | student | Change password (ends every session) | HTTP 204 |
| PASS | student | Old session refused | HTTP 401 |
| PASS | public | Forgot password always answers 202 | HTTP 202 |
| PASS | viewer | Log out | HTTP 204 |
| PASS | viewer | Token unusable after logout | HTTP 401 |

## Observations

- Finding CANDIDATE_PAIR G02 & G03: priority 86.2 (CRITICAL), coverage warning False - Strongest lexical overlap is on question 31 (normalized excess 0.99); both answers contain distinctive shared wording; 2 answer changes alig
- Finding CANDIDATE_AUTHORSHIP G03: priority 48.59 (MEDIUM), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 2 revision(s) supplied. Capped priority 48.6/100, b
- Finding CANDIDATE_AUTHORSHIP G05: priority 48.53 (MEDIUM), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 1 revision(s) supplied. Capped priority 48.5/100, b
- Finding CANDIDATE_AUTHORSHIP G02: priority 46.51 (MEDIUM), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 2 revision(s) supplied. Capped priority 46.5/100, b
- Finding CANDIDATE_INCIDENT G04: priority 34.87 (MEDIUM), coverage warning False - 1 prohibited-domain visit(s) across 1 domain(s); 1 answer change(s) followed a visit. Resource-policy evidence only; review the timeline and
- Finding CANDIDATE_AUTHORSHIP G03: priority 32.27 (MEDIUM), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 2 revision(s) supplied. Capped priority 32.3/100, b
- Finding CANDIDATE_AUTHORSHIP G02: priority 30.59 (MEDIUM), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 2 revision(s) supplied. Capped priority 30.6/100, b
- Finding CANDIDATE_AUTHORSHIP S-ACCOUNT: priority 25.15 (LOW), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 1 revision(s) supplied. Capped priority 25.1/100, b
- Finding CANDIDATE_AUTHORSHIP G01: priority 22.52 (LOW), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 1 revision(s) supplied. Capped priority 22.5/100, b
- Finding CANDIDATE_AUTHORSHIP G04: priority 13.75 (LOW), coverage warning False - Stylometric review flag: contractions are absent; paragraphs have near-identical length. 2 revision(s) supplied. Capped priority 13.8/100, b
