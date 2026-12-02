package com.examguard.exam;

import com.examguard.domain.AttemptStatus;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.repo.AttemptRepository;
import com.examguard.repo.ExamRepository;
import com.examguard.repo.UserRepository;
import com.examguard.service.AccessService;
import com.examguard.service.AuditService;
import jakarta.persistence.EntityManager;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Permanently erases an exam and everything recorded for it: questions, candidates, attempts, answers,
 * grades, activity, integrity signals, sessions, identity photos, analysis runs, findings, decisions,
 * queued PIN mail and the exam's audit trail. One {@code EXAM_ERASED} audit entry is kept so the
 * erasure itself stays accountable; it holds counts, never candidate data.
 */
@Service
public class ExamErasureService {

    /** Children first, so every statement satisfies the foreign keys on MySQL, PostgreSQL and H2. */
    private static final String[][] STEPS = {
            {"reviewDecisions", "DELETE FROM review_decision WHERE finding_id IN (SELECT id FROM finding WHERE exam_id = ?)"},
            {"evidenceItems", "DELETE FROM evidence_item WHERE finding_id IN (SELECT id FROM finding WHERE exam_id = ?)"},
            {"findings", "DELETE FROM finding WHERE exam_id = ?"},
            {"analysisRuns", "DELETE FROM analysis_run WHERE exam_id = ?"},
            {"answerGrades", "DELETE FROM answer_grade WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id = ?)"},
            {"answerRevisions", "DELETE FROM answer_revision WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id = ?)"},
            {"activityEvents", "DELETE FROM activity_event WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id = ?)"},
            {"integrityEvents", "DELETE FROM integrity_event WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id = ?)"},
            {"sessions", "DELETE FROM auth_session WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id = ?)"},
            {"identityPhotos", "DELETE FROM identity_photo WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id = ?)"},
            {"attempts", "DELETE FROM attempt WHERE exam_id = ?"},
            {"candidates", "DELETE FROM candidate WHERE exam_id = ?"},
            {"questions", "DELETE FROM question WHERE exam_id = ?"},
            {"resourceRules", "DELETE FROM resource_rule WHERE exam_id = ?"},
            {"enrollments", "DELETE FROM exam_enrollment WHERE exam_id = ?"},
            {"permissions", "DELETE FROM exam_permission WHERE exam_id = ?"},
            {"queuedEmails", "DELETE FROM outbox_event WHERE aggregate_type = 'EXAM' AND aggregate_id = ?"},
            {"auditEntries", "DELETE FROM audit_log WHERE exam_id = ?"},
            {"exam", "DELETE FROM exam WHERE id = ?"},
    };

    private final ExamRepository examRepository;
    private final AttemptRepository attemptRepository;
    private final UserRepository userRepository;
    private final AccessService accessService;
    private final AuditService auditService;
    private final JdbcTemplate jdbc;
    private final EntityManager entityManager;

    public ExamErasureService(ExamRepository examRepository, AttemptRepository attemptRepository,
                              UserRepository userRepository, AccessService accessService,
                              AuditService auditService, JdbcTemplate jdbc, EntityManager entityManager) {
        this.examRepository = examRepository;
        this.attemptRepository = attemptRepository;
        this.userRepository = userRepository;
        this.accessService = accessService;
        this.auditService = auditService;
        this.jdbc = jdbc;
        this.entityManager = entityManager;
    }

    @Transactional
    public ErasureResult erase(Authentication auth, Long examId, String confirmCode) {
        accessService.requireExamOwner(auth, examId);
        Long actorId = accessService.currentUser(auth).getId();
        Exam exam = examRepository.findByIdForUpdate(examId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Exam not found"));
        if (confirmCode == null || !exam.getCode().equals(confirmCode.trim())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,
                    "Type the exam code exactly to confirm the erasure");
        }
        if (exam.getStatus() == ExamStatus.OPEN) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Close the exam before erasing it");
        }
        if (attemptRepository.countByExamIdAndStatus(examId, AttemptStatus.IN_PROGRESS) > 0) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "An attempt is still in progress; wait for it to be submitted or expire");
        }
        String code = exam.getCode();
        String title = exam.getTitle();

        // Push pending ORM changes, run the deletes in SQL, then drop the now-stale managed entities.
        entityManager.flush();
        Map<String, Integer> deleted = new LinkedHashMap<>();
        for (String[] step : STEPS) {
            deleted.put(step[0], jdbc.update(step[1], examId));
        }
        entityManager.clear();

        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("examCode", code);
        detail.put("title", title);
        detail.put("deleted", deleted);
        auditService.record(userRepository.getReferenceById(actorId), examId, "EXAM_ERASED", "EXAM", examId, detail);
        return new ErasureResult(code, deleted);
    }

    public record ErasureResult(String examCode, Map<String, Integer> deleted) {
    }
}
