package com.examguard.exam;

import com.examguard.domain.Attempt;
import com.examguard.domain.AttemptStatus;
import com.examguard.domain.AuditLog;
import com.examguard.domain.Candidate;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.Finding;
import com.examguard.domain.PermissionLevel;
import com.examguard.domain.Question;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.repo.IdentityPhotoRepository;
import com.examguard.support.ApiTestBase;
import com.fasterxml.jackson.databind.JsonNode;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.Instant;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class ExamErasureApiTest extends ApiTestBase {

    private static final List<String> EXAM_TABLES = List.of(
            "question", "resource_rule", "candidate", "attempt", "analysis_run", "finding", "exam_permission");

    @Autowired
    private JdbcTemplate jdbc;
    @Autowired
    private IdentityPhotoRepository photoRepository;

    @Test
    void ownerErasesEveryRecordOfAClosedExamAndLeavesOtherExamsAlone() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam doomed = populatedExam(owner);
        Exam kept = populatedExam(owner);
        long keptAttempts = attemptRepository.countByExamIdAndStatus(kept.getId(), AttemptStatus.SUBMITTED);
        List<Long> doomedAttemptIds = jdbc.queryForList("SELECT id FROM attempt WHERE exam_id = ?", Long.class, doomed.getId());
        assertThat(photoRepository.findStoredAttemptIds(doomedAttemptIds)).isNotEmpty();

        mvc.perform(post("/api/exams/" + doomed.getId() + "/erase")
                        .header("Authorization", bearer(owner))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("confirmCode", doomed.getCode()))))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.examCode").value(doomed.getCode()))
                .andExpect(jsonPath("$.deleted.exam").value(1))
                .andExpect(jsonPath("$.deleted.attempts").value(2))
                .andExpect(jsonPath("$.deleted.reviewDecisions").value(1));

        for (String table : EXAM_TABLES) {
            assertThat(count(table, doomed.getId())).as(table).isZero();
        }
        assertThat(examRepository.findById(doomed.getId())).isEmpty();
        assertThat(photoRepository.findStoredAttemptIds(doomedAttemptIds)).isEmpty();
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM answer_revision WHERE attempt_id IN (" +
                String.join(",", doomedAttemptIds.stream().map(String::valueOf).toList()) + ")", Long.class)).isZero();
        // Only the erasure record itself survives for the erased exam.
        List<AuditLog> audit = auditLogRepository.findAll().stream()
                .filter(entry -> doomed.getId().equals(entry.getExamId())).toList();
        assertThat(audit).extracting(AuditLog::getAction).containsExactly("EXAM_ERASED");
        assertThat(audit.get(0).getDetailJson()).contains(doomed.getCode()).doesNotContain("E-001");

        assertThat(attemptRepository.countByExamIdAndStatus(kept.getId(), AttemptStatus.SUBMITTED)).isEqualTo(keptAttempts);
        mvc.perform(get("/api/exams/" + kept.getId()).header("Authorization", bearer(owner))).andExpect(status().isOk());
        // The owner's permission went with the exam, so only an administrator can still ask about it.
        mvc.perform(get("/api/exams/" + doomed.getId()).header("Authorization", bearer(staff(Role.ADMIN))))
                .andExpect(status().isNotFound());
    }

    @Test
    void erasureIsRefusedWithoutTheCodeForOpenExamsRunningAttemptsAndNonOwners() throws Exception {
        User owner = staff(Role.LECTURER);
        User viewer = staff(Role.LECTURER);
        Exam exam = populatedExam(owner);
        grant(exam, viewer, PermissionLevel.VIEWER);

        erase(viewer, exam, exam.getCode()).andExpect(status().isForbidden());
        erase(owner, exam, "WRONG").andExpect(status().isBadRequest());

        exam.setStatus(ExamStatus.OPEN);
        examRepository.save(exam);
        erase(owner, exam, exam.getCode()).andExpect(status().isConflict());

        exam.setStatus(ExamStatus.CLOSED);
        examRepository.save(exam);
        attempt(exam, candidate(exam, "E-RUN"), AttemptStatus.IN_PROGRESS);
        erase(owner, exam, exam.getCode()).andExpect(status().isConflict());
        assertThat(examRepository.findById(exam.getId())).isPresent();
    }

    private org.springframework.test.web.servlet.ResultActions erase(User user, Exam exam, String code) throws Exception {
        return mvc.perform(post("/api/exams/" + exam.getId() + "/erase")
                .header("Authorization", bearer(user))
                .contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(Map.of("confirmCode", code))));
    }

    private long count(String table, Long examId) {
        return jdbc.queryForObject("SELECT COUNT(*) FROM " + table + " WHERE exam_id = ?", Long.class, examId);
    }

    /** A closed exam with answers, a decided finding, a session-backed attempt with a photo, and audit rows. */
    private Exam populatedExam(User owner) throws Exception {
        Exam exam = exam(owner, "ER-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase(), ExamStatus.OPEN);
        Question question = question(exam, 1);
        exam.setRequiresPreflight(true);
        examRepository.save(exam);

        Candidate seeded = candidate(exam, "E-001");
        Attempt attempt = attempt(exam, seeded, AttemptStatus.SUBMITTED);
        revision(attempt, question, 1, "Seeded answer text", Instant.now());
        Finding finding = finding(exam, seeded, null, 60);
        mvc.perform(post("/api/findings/" + finding.getId() + "/decisions")
                        .header("Authorization", bearer(owner))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("outcome", "DISMISSED",
                                "rationale", "Reviewed and dismissed for the test"))))
                .andExpect(status().isOk());

        JsonNode joined = json.readTree(mvc.perform(post("/api/public/join")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("examCode", exam.getCode(), "candidateCode", "E-002"))))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString());
        String token = "Bearer " + joined.get("sessionToken").asText();
        long attemptId = joined.get("attemptId").asLong();
        Map<String, Object> preflight = new HashMap<>();
        for (String check : new String[] {"fullscreen", "connectionOk", "deviceOk", "micOk", "noiseOk",
                "cameraOk", "faceDetected", "gazeOnScreen"}) {
            preflight.put(check, true);
        }
        preflight.put("noiseLevel", "-50 dBFS");
        preflight.put("photoDataUrl", "data:image/jpeg;base64,AAAA");
        mvc.perform(post("/api/attempts/" + attemptId + "/preflight").header("Authorization", token)
                        .contentType(MediaType.APPLICATION_JSON).content(json.writeValueAsString(preflight)))
                .andExpect(status().isOk());
        mvc.perform(post("/api/attempts/" + attemptId + "/submit").header("Authorization", token))
                .andExpect(status().isOk());

        exam.setStatus(ExamStatus.CLOSED);
        return examRepository.save(exam);
    }
}
