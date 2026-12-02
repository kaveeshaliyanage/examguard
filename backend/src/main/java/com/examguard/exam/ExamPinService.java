package com.examguard.exam;

import com.examguard.domain.Exam;
import com.examguard.domain.ExamEnrollment;
import com.examguard.domain.OutboxEvent;
import com.examguard.exam.ExamDtos.ExamPinView;
import com.examguard.exam.ExamDtos.PinDeliverySummary;
import com.examguard.exam.ExamDtos.PinDeliveryView;
import com.examguard.outbox.OutboxService;
import com.examguard.outbox.OutboxStatus;
import com.examguard.repo.ExamEnrollmentRepository;
import com.examguard.repo.ExamRepository;
import com.examguard.service.AccessService;
import com.examguard.service.AuditService;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.security.core.Authentication;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.security.SecureRandom;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;

@Service
public class ExamPinService {

    private static final Logger log = LoggerFactory.getLogger(ExamPinService.class);
    private static final String AGGREGATE_TYPE = PinEmailHandler.AGGREGATE_TYPE;

    private final ExamRepository examRepository;
    private final ExamEnrollmentRepository enrollmentRepository;
    private final PasswordEncoder passwordEncoder;
    private final AccessService accessService;
    private final AuditService auditService;
    private final OutboxService outboxService;
    private final ObjectMapper objectMapper;
    private final ObjectProvider<JavaMailSender> mailSender;
    private final SecureRandom random = new SecureRandom();
    private final boolean mailEnabled;

    public ExamPinService(
            ExamRepository examRepository,
            ExamEnrollmentRepository enrollmentRepository,
            PasswordEncoder passwordEncoder,
            AccessService accessService,
            AuditService auditService,
            OutboxService outboxService,
            ObjectMapper objectMapper,
            ObjectProvider<JavaMailSender> mailSender,
            @Value("${app.mail.enabled:false}") boolean mailEnabled) {
        this.examRepository = examRepository;
        this.enrollmentRepository = enrollmentRepository;
        this.passwordEncoder = passwordEncoder;
        this.accessService = accessService;
        this.auditService = auditService;
        this.outboxService = outboxService;
        this.objectMapper = objectMapper;
        this.mailSender = mailSender;
        this.mailEnabled = mailEnabled;
    }

    @Transactional
    public ExamPinView issue(Authentication auth, Long examId) {
        accessService.requireExamOwner(auth, examId);
        Exam exam = examRepository.findByIdForUpdate(examId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Exam not found"));

        String pin = String.format("%06d", random.nextInt(1_000_000));
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        exam.setRequiresPin(true);
        exam.setAccessPinHash(passwordEncoder.encode(pin));
        exam.setAccessPinIssuedAt(now);
        exam.setAccessPinSentAt(null);

        outboxService.supersedePending(AGGREGATE_TYPE, examId, PinEmailHandler.EVENT_TYPE);
        List<String> recipients = enrollmentRepository.findByExamIdOrderByEmailAsc(examId).stream()
                .map(ExamEnrollment::getEmail)
                .toList();
        boolean mailConfigured = mailEnabled && mailSender.getIfAvailable() != null;
        int queued = 0;
        if (mailConfigured) {
            for (String recipient : recipients) {
                PinEmailPayload payload = new PinEmailPayload(examId, now, exam.getCode(), exam.getTitle(),
                        exam.getOpensAt(), exam.getClosesAt(), recipient, pin);
                String encryptedSource;
                try {
                    encryptedSource = objectMapper.writeValueAsString(payload);
                } catch (JsonProcessingException ex) {
                    throw new IllegalStateException("Could not serialize the PIN email payload", ex);
                }
                outboxService.enqueue(AGGREGATE_TYPE, examId, PinEmailHandler.EVENT_TYPE,
                        examId + ":" + now + ":" + recipient, recipient, encryptedSource);
                queued++;
            }
        }
        examRepository.save(exam);

        auditService.record(accessService.currentUser(auth), examId, "EXAM_PIN_ISSUED", "EXAM", examId,
                Map.of("recipients", recipients.size(), "queued", queued));

        log.info("Issued an exam PIN for {} to {} enrolled student(s) ({} queued)",
                exam.getCode(), recipients.size(), queued);
        return new ExamPinView(pin, recipients.size(), 0, List.of(), now, null, true, mailConfigured, queued);
    }

    @Transactional(readOnly = true)
    public PinDeliverySummary deliveries(Authentication auth, Long examId) {
        accessService.requireExamOwner(auth, examId);
        List<OutboxEvent> events = outboxService.deliveries(AGGREGATE_TYPE, examId, PinEmailHandler.EVENT_TYPE);
        List<PinDeliveryView> deliveries = events.stream().map(this::view).toList();
        return new PinDeliverySummary(
                count(events, OutboxStatus.PENDING),
                count(events, OutboxStatus.SENT),
                count(events, OutboxStatus.FAILED),
                count(events, OutboxStatus.DEAD_LETTER),
                deliveries);
    }

    @Transactional
    public PinDeliverySummary retry(Authentication auth, Long examId, Long eventId) {
        accessService.requireExamOwner(auth, examId);
        Exam exam = examRepository.findByIdForUpdate(examId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Exam not found"));
        OutboxEvent event = outboxService.deliveries(AGGREGATE_TYPE, examId, PinEmailHandler.EVENT_TYPE).stream()
                .filter(item -> item.getId().equals(eventId))
                .findFirst()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Delivery not found"));
        if (exam.getAccessPinIssuedAt() == null
                || event.getCreatedAt().isBefore(exam.getAccessPinIssuedAt())) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "This delivery belongs to a superseded PIN; issue a new PIN instead");
        }
        outboxService.retry(event.getId());
        auditService.record(accessService.currentUser(auth), examId, "EXAM_PIN_DELIVERY_RETRY", "OUTBOX_EVENT",
                eventId, Map.of("recipient", event.getRecipient()));
        return deliveries(auth, examId);
    }

    private PinDeliveryView view(OutboxEvent event) {
        return new PinDeliveryView(event.getId(), event.getRecipient(), event.getStatus(), event.getAttemptCount(),
                event.getNextAttemptAt(), event.getLastAttemptAt(), event.getCompletedAt(), event.getErrorCode(),
                event.getCreatedAt());
    }

    private int count(List<OutboxEvent> events, OutboxStatus status) {
        return (int) events.stream().filter(event -> event.getStatus() == status).count();
    }
}
