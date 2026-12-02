package com.examguard.exam;

import com.examguard.domain.Exam;
import com.examguard.domain.ExamEnrollment;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.OutboxEvent;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.outbox.OutboxDispatcher;
import com.examguard.outbox.OutboxService;
import com.examguard.outbox.OutboxStatus;
import com.examguard.repo.ExamEnrollmentRepository;
import com.examguard.repo.OutboxEventRepository;
import com.examguard.support.ApiTestBase;
import com.fasterxml.jackson.databind.JsonNode;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.mail.MailSendException;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.reset;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "app.mail.enabled=true",
        "app.outbox.worker-enabled=false",
        "app.outbox.max-attempts=2",
        "logging.level.com.examguard=INFO"
})
@AutoConfigureMockMvc
@ExtendWith(OutputCaptureExtension.class)
class PinOutboxApiTest extends ApiTestBase {

    @MockitoBean
    private JavaMailSender mailSender;
    @Autowired
    private ExamPinService examPinService;
    @Autowired
    private ExamEnrollmentRepository enrollmentRepository;
    @Autowired
    private OutboxEventRepository outboxRepository;
    @Autowired
    private OutboxService outboxService;
    @Autowired
    private OutboxDispatcher dispatcher;
    @Autowired
    private PlatformTransactionManager transactionManager;

    @AfterEach
    void cleanUp() {
        outboxRepository.deleteAll();
        reset(mailSender);
    }

    @Test
    void pinMailIsQueuedTransactionallyWithoutPlaintextLeakageAndCompletesAfterDispatch(
            CapturedOutput output) throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = openExam(owner, "ada@example.edu", "grace@example.edu");

        JsonNode issued = issue(owner, exam);
        String pin = issued.get("pin").asText();
        assertThat(pin).matches("\\d{6}");
        assertThat(issued.get("queued").asInt()).isEqualTo(2);
        assertThat(issued.get("emailed").asInt()).isZero();
        assertThat(issued.get("sentAt").isNull()).isTrue();
        assertThat(issued.get("mailConfigured").asBoolean()).isTrue();
        verifyNoInteractions(mailSender);

        List<OutboxEvent> events = deliveries();
        assertThat(events).hasSize(2);
        assertThat(events).allMatch(event -> event.getStatus() == OutboxStatus.PENDING);
        assertThat(events).allMatch(event -> event.getPayloadCiphertext() != null);
        assertThat(events).allMatch(event -> event.getKeyId().equals("test"));
        for (OutboxEvent event : events) {
            assertThat(new String(event.getPayloadCiphertext(), StandardCharsets.UTF_8)).doesNotContain(pin);
        }

        Exam stored = examRepository.findById(exam.getId()).orElseThrow();
        assertThat(stored.getAccessPinHash()).isNotEqualTo(pin);
        assertThat(passwordEncoder.matches(pin, stored.getAccessPinHash())).isTrue();
        assertThat(stored.getAccessPinSentAt()).isNull();
        assertThat(auditLogRepository.findByExamIdOrderByCreatedAtDesc(exam.getId()))
                .allSatisfy(audit -> assertThat(audit.getDetailJson()).doesNotContain(pin));
        assertThat(output.getAll()).doesNotContain(pin);

        assertThat(dispatcher.dispatchDue(Instant.now())).isEqualTo(2);
        verify(mailSender, times(2)).send(any(SimpleMailMessage.class));
        assertThat(deliveries()).allSatisfy(event -> {
            assertThat(event.getStatus()).isEqualTo(OutboxStatus.SENT);
            assertThat(event.getPayloadCiphertext()).isNull();
            assertThat(event.getKeyId()).isNull();
        });
        assertThat(examRepository.findById(exam.getId()).orElseThrow().getAccessPinSentAt()).isNotNull();
        assertThat(output.getAll()).doesNotContain(pin);
    }

    @Test
    void rollbackRemovesThePinHashEncryptedJobsAndAuditEntry() {
        User owner = staff(Role.LECTURER);
        Exam exam = openExam(owner, "rollback@example.edu");
        long auditsBefore = auditLogRepository.count();
        TransactionTemplate transactions = new TransactionTemplate(transactionManager);

        assertThatThrownBy(() -> transactions.execute(status -> {
            examPinServiceIssue(owner, exam.getId());
            throw new IllegalStateException("force rollback");
        })).isInstanceOf(IllegalStateException.class).hasMessage("force rollback");

        Exam stored = examRepository.findById(exam.getId()).orElseThrow();
        assertThat(stored.getAccessPinHash()).isNull();
        assertThat(stored.getAccessPinIssuedAt()).isNull();
        assertThat(outboxRepository.count()).isZero();
        assertThat(auditLogRepository.count()).isEqualTo(auditsBefore);
        verifyNoInteractions(mailSender);
    }

    @Test
    void rotationSupersedesPendingAndFailedJobsSoStalePinsAreNeverResurrected() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = openExam(owner, "ada@example.edu", "grace@example.edu");
        issue(owner, exam);
        List<OutboxEvent> firstGeneration = deliveries();
        List<OutboxEvent> claimed = outboxService.claimDue(Instant.now());
        assertThat(claimed).hasSize(2);
        outboxService.markFailed(claimed.get(0), "SMTP_ERROR");

        issue(owner, exam);

        assertThat(deliveries().stream().filter(event -> firstGeneration.stream()
                .anyMatch(old -> old.getId().equals(event.getId())))).allSatisfy(event -> {
            assertThat(event.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
            assertThat(event.getErrorCode()).isEqualTo("SUPERSEDED");
            assertThat(event.getPayloadCiphertext()).isNull();
        });
        assertThat(deliveries().stream().filter(event -> event.getStatus() == OutboxStatus.PENDING)).hasSize(2);
        verifyNoInteractions(mailSender);
    }

    @Test
    void rotationWaitsForAnInFlightSendAndNeverMarksTheNewGenerationAsSent() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = openExam(owner, "ada@example.edu");
        issue(owner, exam);
        Long oldEventId = deliveries().get(0).getId();
        CountDownLatch sending = new CountDownLatch(1);
        CountDownLatch releaseSend = new CountDownLatch(1);
        CountDownLatch rotationStarted = new CountDownLatch(1);
        doAnswer(invocation -> {
            sending.countDown();
            if (!releaseSend.await(5, TimeUnit.SECONDS)) {
                throw new MailSendException("test send was not released");
            }
            return null;
        }).when(mailSender).send(any(SimpleMailMessage.class));

        ExecutorService executor = Executors.newFixedThreadPool(2);
        try {
            Future<Integer> dispatch = executor.submit(() -> dispatcher.dispatchDue(Instant.now()));
            assertThat(sending.await(5, TimeUnit.SECONDS)).isTrue();
            Future<ExamDtos.ExamPinView> rotation = executor.submit(() -> {
                rotationStarted.countDown();
                return examPinService.issue(authentication(owner), exam.getId());
            });
            assertThat(rotationStarted.await(5, TimeUnit.SECONDS)).isTrue();
            assertThatThrownBy(() -> rotation.get(250, TimeUnit.MILLISECONDS))
                    .isInstanceOf(TimeoutException.class);

            releaseSend.countDown();
            assertThat(dispatch.get(10, TimeUnit.SECONDS)).isEqualTo(1);
            ExamDtos.ExamPinView rotated = rotation.get(10, TimeUnit.SECONDS);
            verify(mailSender).send(any(SimpleMailMessage.class));

            List<OutboxEvent> events = deliveries();
            assertThat(events).hasSize(2);
            OutboxEvent oldDelivery = events.stream()
                    .filter(event -> event.getId().equals(oldEventId))
                    .findFirst().orElseThrow();
            assertThat(oldDelivery.getStatus()).isIn(OutboxStatus.SENT, OutboxStatus.DEAD_LETTER);
            assertThat(oldDelivery.getPayloadCiphertext()).isNull();
            assertThat(events.stream().filter(event -> !event.getId().equals(oldEventId)))
                    .singleElement().satisfies(current -> {
                        assertThat(current.getStatus()).isEqualTo(OutboxStatus.PENDING);
                        assertThat(current.getPayloadCiphertext()).isNotNull();
                    });
            Exam stored = examRepository.findById(exam.getId()).orElseThrow();
            assertThat(passwordEncoder.matches(rotated.pin(), stored.getAccessPinHash())).isTrue();
            assertThat(stored.getAccessPinSentAt()).isNull();
        } finally {
            releaseSend.countDown();
            executor.shutdownNow();
        }
    }

    @Test
    void deliveryStatusAndRetryAreOwnerOnly() throws Exception {
        User owner = staff(Role.LECTURER);
        User outsider = staff(Role.LECTURER);
        Exam exam = openExam(owner, "ada@example.edu");
        issue(owner, exam);
        Long eventId = deliveries().get(0).getId();
        outboxService.markFailed(outboxService.claimDue(Instant.now()).get(0), "SMTP_ERROR");

        mvc.perform(get("/api/exams/" + exam.getId() + "/pin/deliveries")
                        .header("Authorization", bearer(outsider)))
                .andExpect(status().isForbidden());
        mvc.perform(post("/api/exams/" + exam.getId() + "/pin/deliveries/" + eventId + "/retry")
                        .header("Authorization", bearer(outsider)))
                .andExpect(status().isForbidden());

        mvc.perform(get("/api/exams/" + exam.getId() + "/pin/deliveries")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.failed").value(1))
                .andExpect(jsonPath("$.deliveries[0].errorCode").value("SMTP_ERROR"));
        mvc.perform(post("/api/exams/" + exam.getId() + "/pin/deliveries/" + eventId + "/retry")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.pending").value(1))
                .andExpect(jsonPath("$.deliveries[0].attempts").value(0));
        assertThat(outboxRepository.findById(eventId).orElseThrow().getPayloadCiphertext()).isNotNull();
    }

    @Test
    void smtpFailuresAreSanitizedAndAnOperatorCanRetryThem(CapturedOutput output)
            throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = openExam(owner, "ada@example.edu");
        issue(owner, exam);
        doThrow(new MailSendException("sensitive SMTP failure"))
                .when(mailSender).send(any(SimpleMailMessage.class));

        dispatcher.dispatchDue(Instant.now());
        OutboxEvent failed = deliveries().get(0);
        assertThat(failed.getStatus()).isEqualTo(OutboxStatus.FAILED);
        assertThat(failed.getErrorCode()).isEqualTo("SMTP_ERROR");
        assertThat(failed.getPayloadCiphertext()).isNotNull();
        assertThat(output.getAll()).doesNotContain("sensitive SMTP failure");

        reset(mailSender);
        mvc.perform(post("/api/exams/" + exam.getId() + "/pin/deliveries/" + failed.getId() + "/retry")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk());
        dispatcher.dispatchDue(Instant.now());
        assertThat(deliveries().get(0).getStatus()).isEqualTo(OutboxStatus.SENT);
        verify(mailSender).send(any(SimpleMailMessage.class));
    }

    private void examPinServiceIssue(User owner, Long examId) {
        examPinService.issue(authentication(owner), examId);
    }

    private Authentication authentication(User user) {
        return new UsernamePasswordAuthenticationToken(
                String.valueOf(user.getId()), null,
                List.of(new SimpleGrantedAuthority("ROLE_" + user.getRole().name())));
    }

    private JsonNode issue(User owner, Exam exam) throws Exception {
        String body = mvc.perform(post("/api/exams/" + exam.getId() + "/pin")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        return json.readTree(body);
    }

    private List<OutboxEvent> deliveries() {
        return outboxRepository.findAll().stream()
                .filter(event -> PinEmailHandler.AGGREGATE_TYPE.equals(event.getAggregateType()))
                .filter(event -> PinEmailHandler.EVENT_TYPE.equals(event.getEventType()))
                .toList();
    }

    private Exam openExam(User owner, String... emails) {
        Exam exam = exam(owner, "OUT-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase(),
                ExamStatus.OPEN);
        for (String email : emails) {
            ExamEnrollment enrollment = new ExamEnrollment();
            enrollment.setExam(exam);
            enrollment.setEmail(email);
            enrollmentRepository.save(enrollment);
        }
        return exam;
    }
}
