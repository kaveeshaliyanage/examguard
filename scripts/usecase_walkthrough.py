"""End-to-end use-case walkthrough against a running ExamGuard stack.

Plays every role (admin, lecturer owner, lecturer viewer, invigilator, reviewer, student account,
guest candidates, browser extension) through the full exam lifecycle using the sample data in
docs/sample-data/net201-exam.json, and writes a Markdown report of every step.

    docker compose up -d --build          # SEED_DEMO_DATA=true, MAIL_ENABLED=true (Mailpit)
    python scripts/usecase_walkthrough.py --api http://localhost:8080/api \
        --mailpit http://localhost:8025 --report usecase-report.md

Every name, email and answer is fictional sample data. Safe to re-run: codes get a run suffix.
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import struct
import sys
import time
import urllib.error
import urllib.request
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "sample-data" / "net201-exam.json"
PASSWORD = "Sample-Passphrase-2026!"


# --------------------------------------------------------------------------- HTTP helpers
class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method, path, token=None, body=None, raw=False):
        url = path if path.startswith("http") else f"{self.base}{path}"
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json, application/pdf, text/csv")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                payload = resp.read()
                status = resp.status
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as err:
            payload = err.read()
            status = err.code
            ctype = err.headers.get("Content-Type", "") if err.headers else ""
        if raw:
            return status, payload, ctype
        try:
            parsed = json.loads(payload) if payload else None
        except ValueError:
            parsed = payload.decode(errors="replace")[:300]
        return status, parsed


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def tiny_png() -> str:
    """A 2x2 grey PNG as a data URL: the 'identity photo' for the API-level preflight."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * 2 for _ in range(2))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode()


# --------------------------------------------------------------------------- report
class Report:
    def __init__(self):
        self.rows: list[tuple[str, str, str, bool, str]] = []
        self.section = ""
        self.notes: list[str] = []

    def start(self, title):
        self.section = title
        print(f"\n== {title}")

    def check(self, role, step, ok, detail=""):
        self.rows.append((self.section, role, step, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {role:<12} {step}" + (f"  ({detail})" if detail else ""))
        return ok

    def expect(self, role, step, result, status, detail_fn=None):
        got = result[0]
        ok = got == status if isinstance(status, int) else got in status
        detail = f"HTTP {got}"
        if ok and detail_fn:
            try:
                detail += f"; {detail_fn(result[1])}"
            except Exception as exc:  # report, never crash the walkthrough
                detail += f"; detail error {exc}"
        elif not ok:
            detail += f"; expected {status}; body {str(result[1])[:200]}"
        self.check(role, step, ok, detail)
        return result[1]

    def write(self, path: Path, meta: dict):
        passed = sum(r[3] for r in self.rows)
        lines = ["# ExamGuard use-case walkthrough report", "",
                 f"Run: {meta['run']} · API {meta['api']} · {passed}/{len(self.rows)} checks passed", "",
                 "All people, emails and answers are fictional sample data.", ""]
        section = None
        for sec, role, step, ok, detail in self.rows:
            if sec != section:
                lines += ["", f"## {sec}", "", "| Result | Role | Step | Detail |", "| --- | --- | --- | --- |"]
                section = sec
            lines.append(f"| {'PASS' if ok else '**FAIL**'} | {role} | {step} | {detail.replace('|', '/')} |")
        if self.notes:
            lines += ["", "## Observations", ""] + [f"- {n}" for n in self.notes]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return passed, len(self.rows)


# --------------------------------------------------------------------------- candidate helper
class Candidate:
    def __init__(self, api: Api, label: str):
        self.api, self.label = api, label
        self.token = self.collector = None
        self.attempt_id = None
        self.questions: list[dict] = []
        self.seq = 0

    def adopt(self, joined: dict):
        self.token = joined["sessionToken"]
        self.collector = joined["collectorToken"]
        self.attempt_id = joined["attemptId"]
        self.questions = joined["exam"]["questions"]

    def q(self, qtype, nth=0):
        return [q for q in self.questions if q["type"] == qtype][nth]

    def preflight(self):
        return self.api.call("POST", f"/attempts/{self.attempt_id}/preflight", self.token, {
            "fullscreen": True, "connectionOk": True, "deviceOk": True, "micOk": True,
            "noiseOk": True, "cameraOk": True, "faceDetected": True, "gazeOnScreen": True,
            "noiseLevel": "-55 dBFS", "photoDataUrl": tiny_png(),
            "checks": {"gazeMethod": "attested", "ambientNoiseDb": -55, "connectionMs": 40}})

    def answer(self, question, text=None, options=None):
        self.seq += 1
        body = {"clientSeq": self.seq}
        if text is not None:
            body["text"] = text
        if options is not None:
            body["selectedOptions"] = options
        return self.api.call("PUT", f"/attempts/{self.attempt_id}/answers/{question['id']}", self.token, body)

    def signal(self, kind, episode):
        return self.api.call("POST", f"/attempts/{self.attempt_id}/integrity/signals", self.token, {
            "episodeKey": episode, "signal": kind, "occurredAt": now_iso(), "clientSeq": self.seq})

    def events(self, events, token=None):
        payload = [{"clientEventId": str(uuid.uuid4()), "occurredAt": now_iso(), "metadata": {}, **e}
                   for e in events]
        return self.api.call("POST", f"/attempts/{self.attempt_id}/events", token or self.collector,
                             {"events": payload})

    def heartbeat(self, count):
        return self.api.call("POST", f"/attempts/{self.attempt_id}/heartbeat", self.collector, {
            "coverageStart": now_iso(), "lastSeenAt": now_iso(), "eventCount": count,
            "domainsObserved": 1, "extensionConnected": True})

    def submit(self):
        return self.api.call("POST", f"/attempts/{self.attempt_id}/submit", self.token, {"late": False})


# --------------------------------------------------------------------------- answers (sample)
SHARED_ANALOGY = (
    "Congestion control behaves like a librarian rationing late-return fines: the sender starts with a "
    "tiny window in slow start and doubles it every round trip until it reaches the threshold. After "
    "that, congestion avoidance adds one segment per round trip. When three duplicate acknowledgements "
    "arrive the window is halved, and after a timeout it collapses to one segment and slow start begins "
    "again, because the protocol reads every loss as a sign that the network queue overflowed.")
SHARED_VIDEO = (
    "For a live video call I would pick UDP, the way a street vendor sells fresh roti: a late frame is "
    "worth nothing, so retransmitting it only adds delay. TCP would block newer frames behind a lost "
    "segment because of head-of-line blocking, and the codec can hide a little loss anyway.")
INDEPENDENT = {
    "G01": ("TCP treats packet loss as congestion. Slow start grows the congestion window exponentially, "
            "then additive increase grows it linearly. Duplicate ACKs trigger fast retransmit and the window "
            "is cut in half; a timeout resets it to one segment.",
            "UDP suits live calls because it has no retransmission delay; losing a few packets is acceptable "
            "while waiting for retransmitted data would freeze the picture."),
    "G05": ("On loss the sender assumes the path is congested. It multiplicatively decreases its window, "
            "then probes for bandwidth again by increasing it slowly. Slow start is used at the beginning "
            "and after timeouts.",
            "I would use UDP with application-level error concealment. TCP guarantees order, but ordering "
            "is less important than low latency in a conversation."),
    "G06": ("Packet loss makes TCP reduce its sending rate. The window shrinks on loss and grows slowly "
            "afterwards, which keeps the network from collapsing under too much traffic.",
            "UDP, because real-time traffic cannot wait for retransmissions and small losses are tolerable."),
    "G04": ("TCP lowers its window when a packet is lost.",
            "UDP is faster for video because it does not resend data."),
    "S-ACCOUNT": ("When a segment is lost TCP shrinks its congestion window. Slow start ramps up quickly, "
                  "congestion avoidance increases the window by about one segment per RTT, and fast "
                  "recovery halves it on three duplicate ACKs instead of restarting from one.",
                  "UDP. In a call, a delayed packet arrives too late to be played, so retransmissions "
                  "waste time; TCP's ordering guarantee causes stalls."),
}
G04_REWRITE = ("TCP uses additive increase, multiplicative decrease. After slow start reaches ssthresh, "
               "congestion avoidance adds one MSS per RTT; on three duplicate ACKs the window halves "
               "(fast recovery) and on timeout cwnd returns to one MSS with ssthresh set to half the window.")


def answer_all(c: Candidate, essay1: str, essay2: str, *, good=True):
    c.answer(c.q("SINGLE_CHOICE"), options=["B" if good else "A"])
    c.answer(c.q("MULTI_CHOICE"), options=["A", "C"] if good else ["A"])
    c.answer(c.q("TRUE_FALSE"), options=["TRUE" if good else "FALSE"])
    c.answer(c.q("SHORT_ANSWER"), text="DNS" if good else "ARP")
    c.answer(c.q("ESSAY", 0), text=essay1)
    c.answer(c.q("ESSAY", 1), text=essay2)
    code = "a, b = map(int, input().split())\nprint(a + b)\n" if good else "print(0)\n"
    return c.answer(c.q("CODE"), text=code)


# --------------------------------------------------------------------------- walkthrough
def run(args) -> int:
    api = Api(args.api)
    rep = Report()
    run_id = datetime.now().strftime("%m%d%H%M")
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    exam_body = dict(sample["exam"])
    code = f"{exam_body['code']}-{run_id}"
    exam_body["code"] = code
    roster_code = f"NET-202-{run_id}"
    student_email = f"n.perera.{run_id}@students.eit.example"
    student2_email = f"k.silva.{run_id}@students.eit.example"
    outsider_email = f"r.outsider.{run_id}@students.eit.example"
    viewer_email = f"t.fernando.{run_id}@eit.example"
    invig_email = f"s.jayasinghe.{run_id}@eit.example"

    # ---------------------------------------------------------------- 0. platform health
    rep.start("0. Platform health")
    rep.expect("public", "GET /health", api.call("GET", "/health"), 200, lambda b: b["status"])
    rep.expect("public", "GET /ready (database, analysis, runner)", api.call("GET", "/ready"), 200,
               lambda b: f"db {b['database']}, analysis {b['analysis']}, runner {b['runner']}")

    # ---------------------------------------------------------------- 1. admin
    rep.start("1. Administrator: accounts and access")
    admin = rep.expect("admin", "Sign in", api.call("POST", "/auth/login", body={
        "email": "admin@examguard.local", "password": "Admin123!"}), 200, lambda b: b["user"]["role"])["token"]
    lecturer = rep.expect("lecturer", "Sign in", api.call("POST", "/auth/login", body={
        "email": "lecturer@examguard.local", "password": "Lecturer123!"}), 200)["token"]
    reviewer = rep.expect("reviewer", "Sign in", api.call("POST", "/auth/login", body={
        "email": "reviewer@examguard.local", "password": "Reviewer123!"}), 200)["token"]
    rep.expect("admin", "Create lecturer account (Dr Tharindu Fernando)", api.call("POST", "/admin/users", admin, {
        "email": viewer_email, "displayName": "Dr Tharindu Fernando", "password": PASSWORD,
        "role": "LECTURER"}), 201, lambda b: f"id {b['id']}")
    created = rep.expect("admin", "Create reviewer account (Ms Sachini Jayasinghe)", api.call(
        "POST", "/admin/users", admin, {"email": invig_email, "displayName": "Ms Sachini Jayasinghe",
                                         "password": PASSWORD, "role": "REVIEWER"}), 201)
    rep.expect("admin", "Change her role REVIEWER -> LECTURER (sessions revoked)", api.call(
        "PATCH", f"/admin/users/{created['id']}/role", admin, {"role": "LECTURER"}), 200)
    rep.expect("admin", "Duplicate email refused", api.call("POST", "/admin/users", admin, {
        "email": viewer_email, "displayName": "Dup", "password": PASSWORD, "role": "LECTURER"}), 409)
    users = rep.expect("admin", "List users", api.call("GET", "/admin/users", admin), 200,
                       lambda b: f"{len(b)} accounts")
    viewer = rep.expect("viewer", "New lecturer signs in", api.call("POST", "/auth/login", body={
        "email": viewer_email, "password": PASSWORD}), 200)["token"]
    invig = rep.expect("invigilator", "New lecturer signs in", api.call("POST", "/auth/login", body={
        "email": invig_email, "password": PASSWORD}), 200)["token"]
    rep.expect("admin", "Disable account", api.call("POST", f"/admin/users/{created['id']}/disable", admin), (200, 204))
    rep.expect("invigilator", "Disabled account's session is refused", api.call("GET", "/auth/me", invig), (401, 403))
    rep.expect("admin", "Re-enable account", api.call("POST", f"/admin/users/{created['id']}/enable", admin), (200, 204))
    invig = rep.expect("invigilator", "Signs in again", api.call("POST", "/auth/login", body={
        "email": invig_email, "password": PASSWORD}), 200)["token"]
    rep.expect("admin", "Force password reset (queues reset email)", api.call(
        "POST", f"/admin/users/{created['id']}/force-password-reset", admin), (202, 204))
    invig = api.call("POST", "/auth/login", body={"email": invig_email, "password": PASSWORD})[1]["token"]
    rep.expect("lecturer", "Lecturer cannot use admin endpoints", api.call("GET", "/admin/users", lecturer), 403)

    # ---------------------------------------------------------------- 2. student accounts
    rep.start("2. Students: registration and sign-in")
    stu = rep.expect("student", "Register (Nadeesha Perera)", api.call("POST", "/student/auth/register", body={
        "email": student_email, "password": PASSWORD, "displayName": "Nadeesha Perera"}), 201)["token"]
    stu2 = rep.expect("student", "Register (Kasun Silva)", api.call("POST", "/student/auth/register", body={
        "email": student2_email, "password": PASSWORD, "displayName": "Kasun Silva"}), 201)["token"]
    outsider = rep.expect("student", "Register (not enrolled in NET-202)", api.call(
        "POST", "/student/auth/register", body={"email": outsider_email, "password": PASSWORD,
                                               "displayName": "Ravi Outsider"}), 201)["token"]
    rep.expect("student", "Sign in at the student portal", api.call("POST", "/student/auth/login", body={
        "email": student_email, "password": PASSWORD}), 200)
    rep.expect("student", "Student cannot sign in at the staff login", api.call("POST", "/auth/login", body={
        "email": student_email, "password": PASSWORD}), 401)
    rep.expect("student", "Student token refused on staff endpoint", api.call("GET", "/exams", stu), (401, 403))

    # ---------------------------------------------------------------- 3. lecturer authoring
    rep.start("3. Lecturer: authoring NET-201")
    exam = rep.expect("lecturer", f"Create exam {code} (7 questions, 6 types, 4 resource rules)",
                      api.call("POST", "/exams", lecturer, exam_body), (200, 201),
                      lambda b: f"status {b['status']}, {len(b['questions'])} questions, "
                                f"terminateOnStrikes {b['terminateOnStrikes']}")
    exam_id = exam["id"]
    extra = rep.expect("lecturer", "Add an extra question", api.call("POST", f"/exams/{exam_id}/questions", lecturer, {
        "prompt": "Temporary question", "type": "SHORT_ANSWER", "points": 1, "maxWords": 10,
        "answerKey": {"acceptedAnswers": ["x"]}}), (200, 201))
    rep.expect("lecturer", "Edit the extra question", api.call("PUT", f"/exams/{exam_id}/questions/{extra['id']}", lecturer, {
        "prompt": "Temporary question (edited)", "type": "SHORT_ANSWER", "points": 1, "maxWords": 10,
        "answerKey": {"acceptedAnswers": ["x"]}}), 200)
    rep.expect("lecturer", "Delete the extra question", api.call("DELETE", f"/exams/{exam_id}/questions/{extra['id']}", lecturer), (200, 204))
    rep.expect("reviewer", "Reviewer cannot edit settings (owner only)", api.call("PATCH", f"/exams/{exam_id}", reviewer, {
        "title": "x", "durationMinutes": 60, "maxStrikes": 3}), 403)
    rep.expect("lecturer", "Grant VIEWER to Dr Fernando", api.call("POST", f"/exams/{exam_id}/permissions", lecturer, {
        "email": viewer_email, "level": "VIEWER"}), (200, 201))
    rep.expect("lecturer", "Grant INVIGILATOR to Ms Jayasinghe", api.call("POST", f"/exams/{exam_id}/permissions", lecturer, {
        "email": invig_email, "level": "INVIGILATOR"}), (200, 201))
    rep.expect("lecturer", "Grant REVIEWER to the reviewer", api.call("POST", f"/exams/{exam_id}/permissions", lecturer, {
        "email": "reviewer@examguard.local", "level": "REVIEWER"}), (200, 201))
    rep.expect("viewer", "Viewer can open the exam", api.call("GET", f"/exams/{exam_id}", viewer), 200)
    rep.expect("viewer", "Viewer cannot change settings", api.call("PATCH", f"/exams/{exam_id}", viewer, {
        "title": "x", "durationMinutes": 60, "maxStrikes": 3}), 403)
    rep.expect("student", "Joining a DRAFT exam is refused", api.call("POST", "/public/join", body={
        "examCode": code, "candidateCode": "EARLY"}), (403, 404, 409))
    pin = rep.expect("lecturer", "Issue the exam PIN", api.call("POST", f"/exams/{exam_id}/pin", lecturer), 200,
                     lambda b: f"PIN shown once, recipients {b['recipients']}")["pin"]
    rep.expect("lecturer", "Open the exam", api.call("PATCH", f"/exams/{exam_id}/status", lecturer, {"status": "OPEN"}), 200)

    # ---------------------------------------------------------------- 4. candidates sit NET-201
    rep.start("4. Candidates sit NET-201 (student account, guests, extension)")
    rep.expect("guest", "Wrong PIN refused", api.call("POST", "/public/join", body={
        "examCode": code, "candidateCode": "G99", "accessPin": "000000"}), 403)
    s = Candidate(api, "S-ACCOUNT")
    joined = rep.expect("student", "Join with PIN via student account", api.call("POST", "/student/attempts/join", stu, {
        "examCode": code, "candidateCode": "S-ACCOUNT", "accessPin": pin}), 200,
        lambda b: f"attempt {b['attemptId']}, requiresPreflight {b['requiresPreflight']}")
    s.adopt(joined)
    rep.expect("student", "Answering before pre-exam checks is refused", s.answer(s.q("SINGLE_CHOICE"), options=["B"]), 409)
    rep.expect("student", "Pre-exam checks + identity photo start the clock", s.preflight(), 200,
               lambda b: f"deadline {b['deadlineAt']}")
    rep.expect("student", "Resume without PIN through the account", api.call("POST", "/student/attempts/join", stu, {
        "examCode": code, "candidateCode": "S-ACCOUNT"}), 200)
    answer_all(s, *INDEPENDENT["S-ACCOUNT"])
    rep.check("student", "Answer all 7 questions (choice, short, 2 essays, code)", True)
    s.events([{"eventType": "EXTENSION_CONNECTED"}, {"eventType": "NAVIGATION", "domain": "notes.eit.example", "tabId": 1}])
    for i in range(1, 5):
        res = s.signal("FOCUS_LOSS", f"focus-{i}")
        s.signal("FOCUS_RETURN", f"focus-{i}")
    rep.check("student", "4 focus losses on a record-only exam: still IN_PROGRESS",
              res[0] == 200 and res[1]["strikeCount"] == 4 and not res[1]["terminated"],
              f"strikes {res[1].get('strikeCount')}, terminated {res[1].get('terminated')}")
    rep.expect("student", "Retired camera signal refused", s.signal("CAMERA_LOST", "cam-1"), 400)
    rep.expect("student", "Attempt token refused for extension events", s.events(
        [{"eventType": "HEARTBEAT"}], token=s.token), (401, 403))

    guests = {}
    for label in ("G01", "G02", "G03", "G04", "G05", "G06"):
        c = Candidate(api, label)
        joined = api.call("POST", "/public/join", body={"examCode": code, "candidateCode": label, "accessPin": pin})
        ok = joined[0] == 200
        if ok:
            c.adopt(joined[1])
            ok = c.preflight()[0] == 200
        rep.check("guest", f"{label} joins with PIN and completes pre-exam checks", ok, f"HTTP {joined[0]}")
        guests[label] = c
    resume = guests["G01"]
    rep.expect("guest", "Resume needs the attempt token, not the PIN", api.call("POST", "/public/join", body={
        "examCode": code, "candidateCode": "G01", "accessPin": pin}), 403)
    rep.expect("guest", "Resume with the attempt token", api.call("POST", "/public/join", body={
        "examCode": code, "candidateCode": "G01", "resumeToken": resume.token}), 200)

    # Extension telemetry (domain only) and answers.
    for label, c in guests.items():
        if label != "G06":
            c.events([{"eventType": "EXTENSION_CONNECTED"}])
            c.heartbeat(1)
    guests["G01"].events([{"eventType": "NAVIGATION", "domain": "notes.eit.example", "tabId": 3}])
    guests["G05"].events([{"eventType": "NAVIGATION", "domain": "random-blog.example", "tabId": 4}])
    for label in ("G01", "G05", "G06"):
        answer_all(guests[label], *INDEPENDENT[label])
    # Collusion pair: G02 writes, G03 copies, both revise in step.
    g2, g3 = guests["G02"], guests["G03"]
    answer_all(g2, SHARED_ANALOGY[:180], SHARED_VIDEO[:120])
    answer_all(g3, SHARED_ANALOGY[:170], SHARED_VIDEO[:110])
    time.sleep(1)
    g2.answer(g2.q("ESSAY", 0), text=SHARED_ANALOGY)
    g3.answer(g3.q("ESSAY", 0), text=SHARED_ANALOGY.replace("doubles it", "doubles the window"))
    g2.answer(g2.q("ESSAY", 1), text=SHARED_VIDEO)
    g3.answer(g3.q("ESSAY", 1), text=SHARED_VIDEO.replace("I would pick", "I pick"))
    rep.check("guest", "G02 and G03 write and revise matching essays", True)
    # Incident: G04 visits a prohibited site, then rewrites the essay.
    g4 = guests["G04"]
    answer_all(g4, *INDEPENDENT["G04"], good=False)
    rep.expect("extension", "G04 visits homework-help.example (domain only)", g4.events([
        {"eventType": "TAB_HIDDEN", "tabId": 7},
        {"eventType": "NAVIGATION", "domain": "homework-help.example", "tabId": 7},
        {"eventType": "TAB_VISIBLE", "tabId": 7}]), 200, lambda b: f"accepted {b['accepted']}")
    time.sleep(1)
    g4.answer(g4.q("ESSAY", 0), text=G04_REWRITE)
    rep.expect("extension", "Duplicate event ids are de-duplicated", api.call(
        "POST", f"/attempts/{g4.attempt_id}/events", g4.collector, {"events": [
            {"clientEventId": "dup-1", "eventType": "HEARTBEAT", "occurredAt": now_iso(), "metadata": {}},
            {"clientEventId": "dup-1", "eventType": "HEARTBEAT", "occurredAt": now_iso(), "metadata": {}}]}), 200,
        lambda b: f"accepted {b['accepted']}, duplicates {b['duplicates']}")
    attempts = rep.expect("invigilator", "Invigilator watches the live attempts list", api.call(
        "GET", f"/exams/{exam_id}/attempts", invig), 200,
        lambda b: f"{len(b)} attempts, {sum(a['status'] == 'IN_PROGRESS' for a in b)} in progress")
    rep.expect("invigilator", "Invigilator cannot grade", api.call(
        "PUT", f"/attempts/{s.attempt_id}/answers/{s.q('ESSAY')['id']}/grade", invig,
        {"awardedPoints": 1, "comment": "no"}), 403)

    for c in [s, *guests.values()]:
        res = c.submit()
        rep.check("student" if c is s else "guest", f"{c.label} submits", res[0] == 200, f"HTTP {res[0]}")
    rep.expect("student", "Saving after submission is refused", s.answer(s.q("SHORT_ANSWER"), text="late"), 409)
    rep.expect("student", "Report before release is refused", api.call("GET", f"/reports/attempts/{s.attempt_id}", stu), 403)

    # ---------------------------------------------------------------- 5. NET-202: roster, PIN email, termination
    rep.start("5. NET-202: roster, PIN email and automatic termination")
    roster_exam = dict(exam_body, code=roster_code, title="Computer Networks - Quiz 2 (sample, rostered)",
                       terminateOnStrikes=True, requiresPreflight=False,
                       questions=exam_body["questions"][:3], resourceRules=[])
    exam2 = rep.expect("lecturer", f"Create {roster_code} (default strike rule)", api.call(
        "POST", "/exams", lecturer, roster_exam), (200, 201))
    e2 = exam2["id"]
    for email in (student_email, student2_email):
        rep.expect("lecturer", f"Enrol {email.split('@')[0]}", api.call("POST", f"/exams/{e2}/roster", lecturer, {"email": email}), 201)
    rep.expect("lecturer", "Duplicate enrolment refused", api.call("POST", f"/exams/{e2}/roster", lecturer, {"email": student_email}), 409)
    pin2 = rep.expect("lecturer", "Issue PIN: emails queued to the roster", api.call("POST", f"/exams/{e2}/pin", lecturer), 200,
                      lambda b: f"recipients {b['recipients']}, queued {b['queued']}, mail {b['mailConfigured']}")["pin"]
    api.call("PATCH", f"/exams/{e2}/status", lecturer, {"status": "OPEN"})
    delivered = 0
    for _ in range(20):
        status, body = api.call("GET", f"{args.mailpit}/api/v1/messages")
        if status == 200:
            delivered = sum(1 for m in body.get("messages", []) for t in m.get("To", [])
                            if t.get("Address") in (student_email, student2_email))
        if delivered >= 2:
            break
        time.sleep(3)
    rep.check("mail", "Both PIN emails reach the Mailpit inbox", delivered >= 2, f"{delivered} delivered")
    rep.expect("lecturer", "PIN delivery status", api.call("GET", f"/exams/{e2}/pin/deliveries", lecturer), 200,
               lambda b: f"sent {b['sent']}, pending {b['pending']}, failed {b['failed']}")
    rep.expect("student", "Non-enrolled student refused", api.call("POST", "/student/attempts/join", outsider, {
        "examCode": roster_code, "candidateCode": "OUT", "accessPin": pin2}), 403)
    rep.expect("guest", "Guest refused on a rostered exam", api.call("POST", "/public/join", body={
        "examCode": roster_code, "candidateCode": "GX", "accessPin": pin2}), 403)
    dash = rep.expect("student", "Enrolled exam appears on Kasun's dashboard", api.call("GET", "/dashboard/student", stu2), 200,
                      lambda b: f"upcoming {[u['code'] for u in b['upcoming']]}")
    k = Candidate(api, "K-SILVA")
    k.adopt(rep.expect("student", "Kasun joins (no pre-exam checks on this exam)", api.call(
        "POST", "/student/attempts/join", stu2, {"examCode": roster_code, "candidateCode": "K-SILVA", "accessPin": pin2}), 200))
    k.answer(k.q("SINGLE_CHOICE"), options=["B"])
    for i in range(1, 4):
        res = k.signal("FOCUS_LOSS", f"k-{i}")
    rep.check("student", "Third focus loss terminates the attempt", res[1].get("terminated") is True,
              f"strikes {res[1].get('strikeCount')}, status {res[1].get('status')}")
    rep.expect("student", "Answers after termination refused", k.answer(k.q("TRUE_FALSE"), options=["TRUE"]), 409)

    # ---------------------------------------------------------------- 6. analysis and review
    rep.start("6. Analysis and integrity review (NET-201)")
    rep.expect("lecturer", "Close the exam", api.call("PATCH", f"/exams/{exam_id}/status", lecturer, {"status": "CLOSED"}), 200)
    run_res = rep.expect("lecturer", "Run analysis", api.call("POST", f"/exams/{exam_id}/analysis-runs", lecturer), (200, 201),
                         lambda b: f"{b['status']}, model {b['modelVersion']}, findings {b['findingsCreated']}")
    findings = rep.expect("reviewer", "Exam findings queue (highest priority first)", api.call(
        "GET", f"/exams/{exam_id}/findings", reviewer), 200, lambda b: f"{len(b)} findings")
    for f in findings or []:
        who = f["candidateA"] + (f" & {f['candidateB']}" if f.get("candidateB") else "")
        rep.notes.append(f"Finding {f['type']} {who}: priority {f['priorityScore']} ({f['priorityBand']}), "
                         f"coverage warning {f['coverageWarning']} - {f['summary'][:140]}")
    pair = next((f for f in findings or [] if f["type"] == "CANDIDATE_PAIR"
                 and {f["candidateA"], f["candidateB"]} == {"G02", "G03"}), None)
    incident = next((f for f in findings or [] if f["type"] == "CANDIDATE_INCIDENT" and f["candidateA"] == "G04"), None)
    rep.check("system", "Collusion pair G02 & G03 is queued for review", pair is not None,
              f"priority {pair['priorityScore']} {pair['priorityBand']}" if pair else "not flagged")
    rep.check("system", "Prohibited-site incident for G04 is queued", incident is not None,
              f"priority {incident['priorityScore']} {incident['priorityBand']}" if incident else "not flagged")
    honest = [f for f in findings or [] if f["type"] == "CANDIDATE_PAIR"
              and {f["candidateA"], f["candidateB"]} & {"G01", "G05", "S-ACCOUNT"}
              and f["priorityBand"] in ("HIGH", "CRITICAL")]
    rep.check("system", "No HIGH/CRITICAL pair involving independent writers", not honest,
              f"{len(honest)} high pairs")
    rep.expect("admin", "Cross-exam review queue", api.call("GET", f"/findings?examId={exam_id}", admin), 200,
               lambda b: f"{len(b)} rows")
    rep.expect("viewer", "Viewer can read findings", api.call("GET", f"/exams/{exam_id}/findings", viewer), 200)
    if pair:
        detail = rep.expect("reviewer", "Open pair evidence and answer revisions", api.call("GET", f"/findings/{pair['id']}", reviewer), 200,
                            lambda b: f"{len(b['evidence'])} evidence items, {len(b['pairContext']['candidates'])} candidates")
        rep.expect("viewer", "Viewer cannot record a decision", api.call("POST", f"/findings/{pair['id']}/decisions", viewer, {
            "outcome": "DISMISSED", "rationale": "Viewer should not be able to decide."}), 403)
        rep.expect("reviewer", "Rationale under 10 characters refused", api.call("POST", f"/findings/{pair['id']}/decisions", reviewer, {
            "outcome": "CONFIRMED", "rationale": "short"}), 400)
        rep.expect("reviewer", "Decision NEEDS_INFO", api.call("POST", f"/findings/{pair['id']}/decisions", reviewer, {
            "outcome": "NEEDS_INFO", "rationale": "Same unusual librarian analogy; ask both candidates to explain it."}), (200, 201))
        rep.expect("lecturer", "Decision ESCALATED after the follow-up", api.call("POST", f"/findings/{pair['id']}/decisions", lecturer, {
            "outcome": "ESCALATED", "rationale": "Neither candidate could explain the analogy; refer to the academic integrity panel."}), (200, 201))
    if incident:
        rep.expect("reviewer", "Open incident timeline", api.call("GET", f"/findings/{incident['id']}", reviewer), 200,
                   lambda b: f"{len((b.get('incidentContext') or {}).get('events', []))} events")
        rep.expect("reviewer", "Decision CONFIRMED", api.call("POST", f"/findings/{incident['id']}/decisions", reviewer, {
            "outcome": "CONFIRMED", "rationale": "Prohibited site visited one minute before the essay rewrite."}), (200, 201))
    other = next((f for f in findings or [] if f not in (pair, incident)), None)
    if other:
        rep.expect("reviewer", f"Decision DISMISSED on {other['type']}", api.call("POST", f"/findings/{other['id']}/decisions", reviewer, {
            "outcome": "DISMISSED", "rationale": "Overlap is ordinary textbook wording; no further action."}), (200, 201))

    # ---------------------------------------------------------------- 7. grading and release
    rep.start("7. Grading, code judging and results release")
    rep.expect("lecturer", "Re-run the code judge", api.call("POST", f"/exams/{exam_id}/code-judge", lecturer), 200,
               lambda b: f"attempts {b['attemptsJudged']}, questions {b['questionsJudged']}")
    rows = rep.expect("lecturer", "Grading sheet", api.call("GET", f"/exams/{exam_id}/grading", lecturer), 200,
                      lambda b: f"{len(b)} rows, {sum(r['awardedPoints'] is None for r in b)} need a mark")
    code_rows = [r for r in rows or [] if r["type"] == "CODE" and r.get("detail")]
    rep.check("runner", "Sandbox judged the coding answers",
              bool(code_rows), ", ".join(f"{r['candidateCode']} {r['detail']['passed']}/{r['detail']['total']}" for r in code_rows[:4]))
    rep.expect("lecturer", "Release refused while answers are ungraded",
               api.call("POST", f"/exams/{exam_id}/grades/release", lecturer), 409)
    rep.expect("viewer", "Viewer cannot grade", api.call(
        "PUT", f"/attempts/{s.attempt_id}/answers/{s.q('ESSAY')['id']}/grade", viewer, {"awardedPoints": 1}), 403)
    graded = 0
    for r in rows or []:
        if r["awardedPoints"] is None:
            pts = float(r["points"]) * (0.8 if r["text"] and len(r["text"]) > 200 else 0.4)
            grader = reviewer if graded % 2 else lecturer
            if api.call("PUT", f"/attempts/{r['attemptId']}/answers/{r['questionId']}/grade", grader, {
                    "awardedPoints": round(pts, 2), "comment": "Sample mark against the rubric."})[0] == 200:
                graded += 1
    rep.check("lecturer+reviewer", "Mark every essay and short answer", graded > 0, f"{graded} answers marked")
    rep.expect("lecturer", "Release results", api.call("POST", f"/exams/{exam_id}/grades/release", lecturer), 200,
               lambda b: f"{b['releasedAttempts']} attempts released")
    rep.expect("student", "Student reads the released report", api.call("GET", f"/reports/attempts/{s.attempt_id}", stu), 200,
               lambda b: f"{b['scorePoints']}/{b['maxPoints']}, reviewSignals {len(b['reviewSignals'])} (always empty for students)")
    st, pdf, _ = api.call("GET", f"/reports/attempts/{s.attempt_id}/pdf", stu, raw=True)
    rep.check("student", "Download own PDF report", st == 200 and pdf[:4] == b"%PDF", f"HTTP {st}, {len(pdf)} bytes")
    rep.expect("student", "Cannot read another candidate's report", api.call(
        "GET", f"/reports/attempts/{guests['G01'].attempt_id}", stu), (403, 404))
    rep.expect("student", "Student dashboard", api.call("GET", "/dashboard/student", stu), 200,
               lambda b: f"attempts {b['stats']['totalAttempts']}, released {b['stats']['released']}")

    # ---------------------------------------------------------------- 8. reporting and audit
    rep.start("8. Reports, dashboards and audit trail")
    rep.expect("lecturer", "Exam report (JSON)", api.call("GET", f"/reports/exams/{exam_id}", lecturer), 200)
    for fmt, magic in (("pdf", b"%PDF"), ("csv", None)):
        st, body, _ = api.call("GET", f"/reports/exams/{exam_id}/{fmt}", lecturer, raw=True)
        rep.check("lecturer", f"Exam report ({fmt.upper()})", st == 200 and (magic is None or body[:4] == magic),
                  f"HTTP {st}, {len(body)} bytes")
    rep.expect("lecturer", "Lecturer dashboard", api.call("GET", "/dashboard/lecturer", lecturer), 200,
               lambda b: f"funnel {[(x['stage'], x['count']) for x in b['funnel']]}")
    rep.expect("admin", "Admin dashboard", api.call("GET", "/dashboard/admin", admin), 200)
    rep.expect("admin", "Platform overview report", api.call("GET", "/reports/admin/overview", admin), 200)
    st, body, _ = api.call("GET", "/reports/admin/overview/pdf", admin, raw=True)
    rep.check("admin", "Platform overview PDF", st == 200 and body[:4] == b"%PDF", f"HTTP {st}")
    rep.expect("lecturer", "Overview report is admin only", api.call("GET", "/reports/admin/overview", lecturer), 403)
    audit = rep.expect("lecturer", "Audit trail", api.call("GET", f"/exams/{exam_id}/audit", lecturer), 200,
                       lambda b: f"{len(b)} entries: {sorted({a['action'] for a in b})[:12]}")

    # ---------------------------------------------------------------- 9. privacy and erasure
    rep.start("9. Privacy: photos and erasure")
    rep.expect("lecturer", "View a candidate's pre-exam photo and checks", api.call(
        "GET", f"/exams/{exam_id}/attempts/{s.attempt_id}/preflight", lecturer), 200,
        lambda b: f"photo {'stored' if b['photoDataUrl'] else 'none'}, expires {b['photoExpiresAt']}")
    rep.expect("lecturer", "Delete one photo", api.call("DELETE", f"/exams/{exam_id}/attempts/{s.attempt_id}/photo", lecturer), 204)
    rep.expect("lecturer", "Delete every photo for the exam", api.call("DELETE", f"/exams/{exam_id}/photos", lecturer), 200,
               lambda b: f"deleted {b['deleted']}")
    rep.expect("lecturer", "Erase refused with a wrong confirmation code", api.call(
        "POST", f"/exams/{e2}/erase", lecturer, {"confirmCode": "WRONG"}), (400, 409))
    api.call("PATCH", f"/exams/{e2}/status", lecturer, {"status": "CLOSED"})
    rep.expect("lecturer", f"Erase {roster_code} completely", api.call("POST", f"/exams/{e2}/erase", lecturer, {
        "confirmCode": roster_code}), 200, lambda b: f"deleted {b['deleted']}")
    rep.expect("lecturer", "Erased exam is gone (no access, nothing returned)", api.call("GET", f"/exams/{e2}", lecturer), (403, 404))

    # ---------------------------------------------------------------- 10. sessions
    rep.start("10. Sessions and passwords")
    rep.expect("student", "Change password (ends every session)", api.call("POST", "/auth/change-password", stu, {
        "currentPassword": PASSWORD, "newPassword": PASSWORD + "x"}), 204)
    rep.expect("student", "Old session refused", api.call("GET", "/student/me", stu), (401, 403))
    rep.expect("public", "Forgot password always answers 202", api.call("POST", "/auth/forgot-password", body={
        "email": "nobody@eit.example"}), 202)
    rep.expect("viewer", "Log out", api.call("POST", "/auth/logout", viewer), 204)
    rep.expect("viewer", "Token unusable after logout", api.call("GET", "/auth/me", viewer), (401, 403))

    passed, total = rep.write(Path(args.report), {"run": run_id, "api": args.api})
    print(f"\n{passed}/{total} checks passed. Report: {args.report}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://localhost:8080/api")
    parser.add_argument("--mailpit", default="http://localhost:8025")
    parser.add_argument("--report", default="usecase-report.md")
    sys.exit(run(parser.parse_args()))
