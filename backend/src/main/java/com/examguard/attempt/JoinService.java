package com.examguard.attempt;

import com.examguard.attempt.AttemptDtos.AnswerView;
import com.examguard.attempt.AttemptDtos.AttemptQuestionView;
import com.examguard.attempt.AttemptDtos.ExamForAttempt;
import com.examguard.attempt.AttemptDtos.JoinRequest;
import com.examguard.attempt.AttemptDtos.JoinResponse;
import com.examguard.config.InvalidAuthSessionException;
import com.examguard.config.JwtService;
import com.examguard.domain.AnswerRevision;
import com.examguard.domain.Attempt;
import com.examguard.domain.AttemptStatus;
import com.examguard.domain.AuthThrottleAction;
import com.examguard.domain.Candidate;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.Question;
import com.examguard.domain.User;
import com.examguard.exam.QuestionJson;
import com.examguard.repo.AnswerRevisionRepository;
import com.examguard.repo.AttemptRepository;
import com.examguard.repo.CandidateRepository;
import com.examguard.repo.ExamEnrollmentRepository;
import com.examguard.repo.ExamRepository;
import com.examguard.repo.QuestionRepository;
import com.examguard.security.AuthThrottleService;
import com.examguard.service.AccessService;
import com.examguard.service.AuditService;
import com.examguard.service.AuthSessionService;
import io.jsonwebtoken.JwtException;
import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

@Service
public class JoinService {

    private final ExamRepository examRepository;
    private final CandidateRepository candidateRepository;
    private final AttemptRepository attemptRepository;
    private final QuestionRepository questionRepository;
    private final AnswerRevisionRepository revisionRepository;
    private final ExamEnrollmentRepository enrollmentRepository;
    private final JwtService jwtService;
    private final AuthSessionService authSessionService;
    private final AuditService auditService;
    private final QuestionJson questionJson;
    private final AnswerJson answerJson;
    private final PasswordEncoder passwordEncoder;
    private final AuthThrottleService throttleService;

    public JoinService(
            ExamRepository examRepository,
            CandidateRepository candidateRepository,
            AttemptRepository attemptRepository,
            QuestionRepository questionRepository,
            AnswerRevisionRepository revisionRepository,
            ExamEnrollmentRepository enrollmentRepository,
            JwtService jwtService,
            AuthSessionService authSessionService,
            AuditService auditService,
            QuestionJson questionJson,
            AnswerJson answerJson,
            PasswordEncoder passwordEncoder,
            AuthThrottleService throttleService) {
        this.examRepository = examRepository;
        this.candidateRepository = candidateRepository;
        this.attemptRepository = attemptRepository;
        this.questionRepository = questionRepository;
        this.revisionRepository = revisionRepository;
        this.enrollmentRepository = enrollmentRepository;
        this.jwtService = jwtService;
        this.authSessionService = authSessionService;
        this.auditService = auditService;
        this.questionJson = questionJson;
        this.answerJson = answerJson;
        this.passwordEncoder = passwordEncoder;
        this.throttleService = throttleService;
    }

    @Transactional
    public JoinResponse join(JoinRequest request, User student, String client) {
        Exam exam = examRepository.findByCodeIgnoreCase(request.examCode().trim())
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Exam code not recognised"));
        if (exam.getStatus() != ExamStatus.OPEN) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This exam is not open for participants");
        }

        String candidateCode = request.candidateCode().trim();
        if (candidateCode.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Candidate code is required");
        }
        Candidate candidate = candidateRepository
                .findByExamIdAndCodeIgnoreCase(exam.getId(), candidateCode).orElse(null);
        Attempt attempt = candidate == null ? null
                : attemptRepository.findByExamIdAndCandidateId(exam.getId(), candidate.getId()).orElse(null);

        // Window and roster gate opening a new attempt only. An existing attempt can be
        // resumed so no answers are stranded, but it needs proof that the caller owns it.
        if (attempt == null) {
            enforceJoinWindow(exam);
            verifyPin(exam, request.accessPin(), client);
            enforceRoster(exam, student);
        } else {
            requireResumeProof(request.resumeToken(), attempt, student);
        }
        if (candidate == null) {
            candidate = createCandidate(exam, candidateCode);
        }
        if (attempt == null) {
            attempt = createAttempt(exam, candidate);
        }
        if (attempt.getStatus() == AttemptStatus.SUBMITTED) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This attempt has already been submitted");
        }
        if (attempt.getStatus() == AttemptStatus.TERMINATED) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This attempt has been terminated");
        }
        if (student != null) {
            linkStudent(attempt, student);
        }
        attempt.setLastSeenAt(Instant.now());
        attemptRepository.save(attempt);
        String attemptToken = authSessionService.issueAttemptToken(attempt).token();
        String collectorToken = authSessionService.issueCollectorToken(attempt).token();
        return new JoinResponse(
                attempt.getId(),
                attemptToken,
                collectorToken,
                attempt.getStatus().name(),
                attempt.getStartedAt(),
                attempt.getActiveStartedAt(),
                attempt.getPreflightCompletedAt(),
                exam.isRequiresPreflight(),
                attempt.isAutoSubmitted(),
                attempt.getSubmittedAt(),
                Instant.now(),
                attempt.isExtensionConnected(),
                examForAttempt(attempt),
                latestAnswers(attempt));
    }

    /**
     * The PIN is checked only when a new attempt is opened. Resuming an existing attempt instead
     * requires its token or owning account, so a rotated PIN never strands saved answers.
     */
    private void verifyPin(Exam exam, String supplied, String client) {
        if (!exam.isRequiresPin() && exam.getAccessPinHash() == null) {
            return;
        }
        String key = "exam|" + exam.getId() + "|ip|" + client;
        if (exam.getAccessPinHash() == null) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "The exam PIN has not been issued yet. Contact your lecturer.");
        }
        throttleService.acquire(AuthThrottleAction.PIN_JOIN, key);
        String candidate = supplied == null ? "" : supplied.trim();
        if (candidate.isEmpty() || !passwordEncoder.matches(candidate, exam.getAccessPinHash())) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                    "The exam PIN is incorrect or has been replaced by a newer PIN");
        }
        throttleService.clear(AuthThrottleAction.PIN_JOIN, key);
    }

    /**
     * A candidate code is not a secret: it is printed on the paper. Resuming therefore needs the
     * token issued at join, or an account that already owns the attempt.
     */
    private void requireResumeProof(String resumeToken, Attempt attempt, User student) {
        User owner = attempt.getStudentUser();
        if (student != null && owner != null && !owner.getId().equals(student.getId())) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                    "This attempt belongs to another student account");
        }
        if (resumeToken == null || resumeToken.isBlank()) {
            if (student != null) {
                return;
            }
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                    "A resume token is required to continue this attempt");
        }
        AuthSessionService.ValidatedSession session;
        try {
            session = authSessionService.validate(jwtService.parse(resumeToken.trim()));
        } catch (JwtException | IllegalArgumentException | InvalidAuthSessionException ex) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "The resume token is not valid");
        }
        boolean matches = AccessService.SCOPE_ATTEMPT.equals(session.scope())
                && session.attemptId() != null
                && session.attemptId().equals(attempt.getId())
                && session.examId() != null
                && session.examId().equals(attempt.getExam().getId());
        if (!matches) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                    "The resume token does not match this attempt");
        }
    }

    private void linkStudent(Attempt attempt, User student) {
        User current = attempt.getStudentUser();
        if (current != null) {
            if (!current.getId().equals(student.getId())) {
                throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                        "This attempt belongs to another student account");
            }
            return;
        }
        attempt.setStudentUser(student);
        auditService.record(student, attempt.getExam().getId(), "ATTEMPT_LINKED", "ATTEMPT", attempt.getId(),
                Map.of("userId", student.getId(), "candidateCode", attempt.getCandidate().getCode()));
    }

    private Candidate createCandidate(Exam exam, String code) {
        Candidate candidate = new Candidate();
        candidate.setExam(exam);
        candidate.setCode(code);
        candidate = candidateRepository.save(candidate);
        auditService.record(null, exam.getId(), "CANDIDATE_ADDED", "CANDIDATE", candidate.getId(),
                Map.of("code", code, "source", "public_join"));
        return candidate;
    }

    private void enforceJoinWindow(Exam exam) {
        Instant now = Instant.now();
        if (exam.getOpensAt() != null && now.isBefore(exam.getOpensAt())) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "This exam opens at " + exam.getOpensAt());
        }
        if (exam.getClosesAt() != null && now.isAfter(exam.getClosesAt())) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "This exam closed at " + exam.getClosesAt());
        }
    }

    private void enforceRoster(Exam exam, User student) {
        if (enrollmentRepository.countByExamId(exam.getId()) == 0) {
            return;
        }
        if (student == null) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                    "This exam has a participant list. Sign in with your enrolled email to join.");
        }
        if (!enrollmentRepository.existsByExamIdAndEmailIgnoreCase(exam.getId(), student.getEmail())) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN,
                    "Your account is not on the participant list for this exam");
        }
    }

    private Attempt createAttempt(Exam exam, Candidate candidate) {
        Attempt attempt = new Attempt();
        attempt.setExam(exam);
        attempt.setCandidate(candidate);
        attempt.setStatus(AttemptStatus.IN_PROGRESS);
        Instant now = Instant.now();
        attempt.setStartedAt(now);
        attempt.setLastSeenAt(now);
        attempt.setMaxStrikes(exam.getMaxStrikes());
        attempt.setTerminateOnStrikes(exam.isTerminateOnStrikes());
        attempt.setDurationMinutes(exam.getDurationMinutes());
        if (!exam.isRequiresPreflight()) {
            attempt.setActiveStartedAt(now);
            attempt.setPreflightCompletedAt(now);
        }
        return attemptRepository.save(attempt);
    }

    ExamForAttempt examForAttempt(Attempt attempt) {
        Exam exam = attempt.getExam();
        List<AttemptQuestionView> questions = questionRepository
                .findByExamIdOrderByOrderIndexAsc(exam.getId()).stream()
                .map(question -> new AttemptQuestionView(
                        question.getId(),
                        question.getOrderIndex(),
                        question.getPrompt(),
                        question.getType(),
                        question.getPoints(),
                        question.getMaxWords(),
                        questionJson.content(question)))
                .toList();
        return new ExamForAttempt(exam.getId(), exam.getCode(), exam.getTitle(),
                AttemptClock.durationMinutes(attempt), exam.getInstructions(), exam.getMaxStrikes(),
                attempt.isTerminateOnStrikes(), questions);
    }

    List<AnswerView> latestAnswers(Attempt attempt) {
        Map<Long, AnswerView> latest = new HashMap<>();
        for (AnswerRevision revision : revisionRepository
                .findByAttemptIdOrderByQuestionIdAscRevisionNoAsc(attempt.getId())) {
            AnswerView view = new AnswerView(revision.getQuestion().getId(), revision.getText(),
                    answerJson.read(revision.getSelectedOptions()),
                    revision.getRevisionNo(), revision.getSavedAt());
            latest.put(revision.getQuestion().getId(), view);
        }
        List<Question> questions = questionRepository.findByExamIdOrderByOrderIndexAsc(attempt.getExam().getId());
        List<AnswerView> ordered = new ArrayList<>();
        for (Question question : questions) {
            AnswerView view = latest.get(question.getId());
            ordered.add(view != null ? view : new AnswerView(question.getId(), "", List.of(), 0, null));
        }
        return ordered;
    }
}
