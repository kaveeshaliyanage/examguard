package com.examguard.account;

import com.examguard.crypto.EnvelopeCryptoService;
import com.examguard.domain.Attempt;
import com.examguard.domain.AttemptStatus;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.OutboxEvent;
import com.examguard.domain.PasswordResetToken;
import com.examguard.domain.Role;
import com.examguard.domain.SessionRevocationReason;
import com.examguard.domain.User;
import com.examguard.dto.AuthDtos.ForgotPasswordRequest;
import com.examguard.dto.AuthDtos.ResetPasswordRequest;
import com.examguard.outbox.OutboxDispatcher;
import com.examguard.outbox.OutboxStatus;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.AuditLogRepository;
import com.examguard.repo.OutboxEventRepository;
import com.examguard.repo.PasswordResetTokenRepository;
import com.examguard.support.ApiTestBase;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.reset;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.springframework.http.MediaType.APPLICATION_JSON;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "app.mail.enabled=true",
        "app.outbox.worker-enabled=false"
})
@AutoConfigureMockMvc
@ExtendWith(OutputCaptureExtension.class)
class AccountSecurityApiTest extends ApiTestBase {

    private static final String OLD_PASSWORD = "TestPassword123!";
    private static final String NEW_PASSWORD = "NewPassword123!";

    @MockitoBean
    private JavaMailSender mailSender;
    @Autowired
    private AuthSessionRepository sessionRepository;
    @Autowired
    private PasswordResetTokenRepository resetTokenRepository;
    @Autowired
    private OutboxEventRepository outboxRepository;
    @Autowired
    private OutboxDispatcher outboxDispatcher;
    @Autowired
    private EnvelopeCryptoService crypto;
    @Autowired
    private AccountSecurityService accountSecurityService;
    @Autowired
    private AuditLogRepository auditRepository;
    @Autowired
    private PlatformTransactionManager transactionManager;

    @AfterEach
    void cleanUp() {
        outboxRepository.deleteAll();
        resetTokenRepository.deleteAll();
        reset(mailSender);
    }

    @Test
    void passwordChangeValidatesPasswordsAndRevokesAccountAndAttemptSessions() throws Exception {
        User student = staff(Role.STUDENT);
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, "PASSWORD-" + UUID.randomUUID(), ExamStatus.OPEN);
        Attempt attempt = attempt(exam, candidate(exam, "C-1"), AttemptStatus.IN_PROGRESS);
        attempt.setStudentUser(student);
        attemptRepository.save(attempt);
        String firstAccount = bearer(student);
        String secondAccount = bearer(student);
        String attemptToken = "Bearer " + authSessionService.issueAttemptToken(attempt).token();
        int oldVersion = student.getTokenVersion();

        mvc.perform(post("/api/auth/change-password")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "currentPassword", OLD_PASSWORD, "newPassword", NEW_PASSWORD))))
                .andExpect(status().isUnauthorized());
        change(attemptToken, OLD_PASSWORD, NEW_PASSWORD).andExpect(status().isForbidden());
        change(firstAccount, "WrongPassword123!", NEW_PASSWORD).andExpect(status().isBadRequest());
        change(firstAccount, OLD_PASSWORD, "short").andExpect(status().isBadRequest());
        change(firstAccount, OLD_PASSWORD, "😀".repeat(20)).andExpect(status().isBadRequest());
        mvc.perform(get("/api/student/me").header("Authorization", firstAccount))
                .andExpect(status().isOk());

        change(firstAccount, OLD_PASSWORD, NEW_PASSWORD).andExpect(status().isNoContent());

        assertUnauthorized(firstAccount);
        assertUnauthorized(secondAccount);
        assertUnauthorized(attemptToken);
        assertRevoked(firstAccount, SessionRevocationReason.PASSWORD_CHANGED);
        assertRevoked(secondAccount, SessionRevocationReason.PASSWORD_CHANGED);
        assertRevoked(attemptToken, SessionRevocationReason.PASSWORD_CHANGED);
        loginStudent(student.getEmail(), OLD_PASSWORD).andExpect(status().isUnauthorized());
        loginStudent(student.getEmail(), NEW_PASSWORD).andExpect(status().isOk());

        User stored = userRepository.findById(student.getId()).orElseThrow();
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion + 1);
        assertThat(stored.getPasswordChangedAt()).isAfter(student.getPasswordChangedAt());
        assertThat(passwordEncoder.matches(NEW_PASSWORD, stored.getPasswordHash())).isTrue();
        assertThat(passwordEncoder.matches(OLD_PASSWORD, stored.getPasswordHash())).isFalse();
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "PASSWORD_CHANGED".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId()))
                .toList())
                .singleElement()
                .satisfies(audit -> assertThat(audit.getDetailJson())
                        .doesNotContain(OLD_PASSWORD).doesNotContain(NEW_PASSWORD));
    }

    @Test
    void forgotPasswordDoesNotRevealAccountExistenceAndQueuesOnlyHashedTokens(
            CapturedOutput output) throws Exception {
        User student = staff(Role.STUDENT);
        User disabled = staff(Role.STUDENT);
        disabled.setEnabled(false);
        userRepository.save(disabled);
        String unknownEmail = "missing-" + UUID.randomUUID() + "@example.edu";

        forgot(student.getEmail().toUpperCase(Locale.ROOT)).andExpect(content().string(""));
        forgot(unknownEmail).andExpect(content().string(""));
        forgot(disabled.getEmail()).andExpect(content().string(""));

        assertThat(eventsFor(student.getId())).singleElement().satisfies(event -> {
            assertThat(event.getStatus()).isEqualTo(OutboxStatus.PENDING);
            assertThat(event.getPayloadCiphertext()).isNotNull();
        });
        assertThat(eventsFor(disabled.getId())).isEmpty();
        assertThat(outboxRepository.findAll()).hasSize(1);
        assertThat(resetTokenRepository.findAll()).hasSize(1);

        OutboxEvent event = eventsFor(student.getId()).get(0);
        PasswordResetEmailPayload payload = decrypt(event);
        assertThat(payload.recipient()).isEqualTo(student.getEmail());
        assertThat(payload.resetUrl()).contains("token=" + payload.token());
        assertThat(payload.expiresAt()).isBetween(Instant.now().plusSeconds(29 * 60),
                Instant.now().plusSeconds(31 * 60));
        assertThat(new String(event.getPayloadCiphertext(), StandardCharsets.UTF_8))
                .doesNotContain(payload.token());
        PasswordResetToken stored = resetTokenRepository.findByTokenHash(sha256(payload.token())).orElseThrow();
        assertThat(stored.getTokenHash()).hasSize(64).isEqualTo(sha256(payload.token()));
        assertThat(stored.getUsedAt()).isNull();
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "PASSWORD_RESET_REQUESTED".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId()))
                .toList())
                .singleElement()
                .satisfies(audit -> assertThat(audit.getDetailJson()).doesNotContain(payload.token()));
        assertThat(output.getAll()).doesNotContain(payload.token());
        verifyNoInteractions(mailSender);
    }

    @Test
    void resetEmailIsSentAfterCommitAndItsCiphertextIsRemoved(CapturedOutput output) throws Exception {
        User student = staff(Role.STUDENT);
        ResetMail resetMail = requestReset(student);
        verifyNoInteractions(mailSender);

        assertThat(outboxDispatcher.dispatchDue(Instant.now())).isEqualTo(1);

        ArgumentCaptor<SimpleMailMessage> sent = ArgumentCaptor.forClass(SimpleMailMessage.class);
        verify(mailSender).send(sent.capture());
        SimpleMailMessage message = sent.getValue();
        assertThat(message.getTo()).containsExactly(student.getEmail());
        assertThat(message.getSubject()).isEqualTo("Reset your ExamGuard password");
        assertThat(message.getText()).contains(resetMail.payload().resetUrl())
                .contains(resetMail.payload().expiresAt().toString());
        OutboxEvent delivered = outboxRepository.findById(resetMail.event().getId()).orElseThrow();
        assertThat(delivered.getStatus()).isEqualTo(OutboxStatus.SENT);
        assertThat(delivered.getPayloadCiphertext()).isNull();
        assertThat(delivered.getKeyId()).isNull();
        assertThat(output.getAll()).doesNotContain(resetMail.payload().token());
    }

    @Test
    void expiredResetTokenIsRejectedWithoutChangingThePasswordOrRevokingSessions() throws Exception {
        User student = staff(Role.STUDENT);
        String account = bearer(student);
        int oldVersion = student.getTokenVersion();
        ResetMail resetMail = requestReset(student);
        PasswordResetToken resetToken = resetTokenRepository
                .findByTokenHash(sha256(resetMail.payload().token())).orElseThrow();
        resetToken.setExpiresAt(Instant.now().minusSeconds(1));
        resetTokenRepository.saveAndFlush(resetToken);

        resetPassword(resetMail.payload().token(), NEW_PASSWORD).andExpect(status().isBadRequest());

        mvc.perform(get("/api/student/me").header("Authorization", account))
                .andExpect(status().isOk());
        User stored = userRepository.findById(student.getId()).orElseThrow();
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion);
        assertThat(passwordEncoder.matches(OLD_PASSWORD, stored.getPasswordHash())).isTrue();
        PasswordResetToken unchanged = resetTokenRepository
                .findByTokenHash(sha256(resetMail.payload().token())).orElseThrow();
        assertThat(unchanged.getUsedAt()).isNull();
        assertThat(eventsFor(student.getId())).singleElement()
                .satisfies(event -> assertThat(event.getStatus()).isEqualTo(OutboxStatus.PENDING));
    }

    @Test
    void successfulResetIsSingleUseRevokesEverySessionAndSupersedesQueuedEmail() throws Exception {
        User student = staff(Role.STUDENT);
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, "RESET-" + UUID.randomUUID(), ExamStatus.OPEN);
        Attempt attempt = attempt(exam, candidate(exam, "C-1"), AttemptStatus.IN_PROGRESS);
        attempt.setStudentUser(student);
        attemptRepository.save(attempt);
        String firstAccount = bearer(student);
        String secondAccount = bearer(student);
        String attemptToken = "Bearer " + authSessionService.issueAttemptToken(attempt).token();
        int oldVersion = student.getTokenVersion();
        ResetMail resetMail = requestReset(student);

        resetPassword(resetMail.payload().token(), NEW_PASSWORD).andExpect(status().isNoContent());
        resetPassword(resetMail.payload().token(), NEW_PASSWORD).andExpect(status().isBadRequest());

        assertUnauthorized(firstAccount);
        assertUnauthorized(secondAccount);
        assertUnauthorized(attemptToken);
        assertRevoked(firstAccount, SessionRevocationReason.PASSWORD_RESET);
        assertRevoked(secondAccount, SessionRevocationReason.PASSWORD_RESET);
        assertRevoked(attemptToken, SessionRevocationReason.PASSWORD_RESET);
        loginStudent(student.getEmail(), OLD_PASSWORD).andExpect(status().isUnauthorized());
        loginStudent(student.getEmail(), NEW_PASSWORD).andExpect(status().isOk());
        assertThat(resetTokenRepository.findByTokenHash(sha256(resetMail.payload().token()))).isEmpty();
        OutboxEvent superseded = outboxRepository.findById(resetMail.event().getId()).orElseThrow();
        assertThat(superseded.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(superseded.getErrorCode()).isEqualTo("SUPERSEDED");
        assertThat(superseded.getPayloadCiphertext()).isNull();
        User stored = userRepository.findById(student.getId()).orElseThrow();
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion + 1);
        assertThat(passwordEncoder.matches(NEW_PASSWORD, stored.getPasswordHash())).isTrue();
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "PASSWORD_RESET".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId()))
                .toList())
                .singleElement()
                .satisfies(audit -> assertThat(audit.getDetailJson()).isNull());
        verifyNoInteractions(mailSender);
    }

    @Test
    void requestingAnotherResetInvalidatesThePreviousTokenAndDelivery() throws Exception {
        User student = staff(Role.STUDENT);
        String account = bearer(student);
        ResetMail first = requestReset(student);
        ResetMail second = requestReset(student);

        OutboxEvent oldDelivery = outboxRepository.findById(first.event().getId()).orElseThrow();
        assertThat(oldDelivery.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(oldDelivery.getErrorCode()).isEqualTo("SUPERSEDED");
        assertThat(oldDelivery.getPayloadCiphertext()).isNull();
        assertThat(eventsFor(student.getId())).hasSize(2);
        PasswordResetToken oldToken = resetTokenRepository
                .findByTokenHash(sha256(first.payload().token())).orElseThrow();
        PasswordResetToken currentToken = resetTokenRepository
                .findByTokenHash(sha256(second.payload().token())).orElseThrow();
        assertThat(oldToken.getUsedAt()).isNotNull();
        assertThat(currentToken.getUsedAt()).isNull();

        resetPassword(first.payload().token(), "SupersededPassword123!").andExpect(status().isBadRequest());
        mvc.perform(get("/api/student/me").header("Authorization", account))
                .andExpect(status().isOk());
        resetPassword(second.payload().token(), NEW_PASSWORD).andExpect(status().isNoContent());
        verifyNoInteractions(mailSender);
    }

    @Test
    void resetRequestRollsBackTheTokenEncryptedJobAndAuditEntryTogether() {
        User student = staff(Role.STUDENT);
        long tokensBefore = resetTokenRepository.count();
        long eventsBefore = outboxRepository.count();
        long auditsBefore = auditRepository.count();
        TransactionTemplate transactions = new TransactionTemplate(transactionManager);

        assertThatThrownBy(() -> transactions.execute(status -> {
            accountSecurityService.requestReset(new ForgotPasswordRequest(student.getEmail()), "203.0.113.10");
            throw new IllegalStateException("force rollback");
        })).isInstanceOf(IllegalStateException.class).hasMessage("force rollback");

        assertThat(resetTokenRepository.count()).isEqualTo(tokensBefore);
        assertThat(outboxRepository.count()).isEqualTo(eventsBefore);
        assertThat(auditRepository.count()).isEqualTo(auditsBefore);
        verifyNoInteractions(mailSender);
    }

    @Test
    void concurrentResetRequestsConsumeTheTokenExactlyOnce() throws Exception {
        User student = staff(Role.STUDENT);
        int oldVersion = student.getTokenVersion();
        ResetMail resetMail = requestReset(student);
        ExecutorService executor = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch start = new CountDownLatch(1);
        try {
            Future<Boolean> first = executor.submit(() -> consumeReset(resetMail.payload().token(), ready, start));
            Future<Boolean> second = executor.submit(() -> consumeReset(resetMail.payload().token(), ready, start));
            assertThat(ready.await(5, TimeUnit.SECONDS)).isTrue();
            start.countDown();

            List<Boolean> outcomes = List.of(first.get(10, TimeUnit.SECONDS), second.get(10, TimeUnit.SECONDS));
            assertThat(outcomes).containsExactlyInAnyOrder(true, false);
        } finally {
            start.countDown();
            executor.shutdownNow();
        }

        assertThat(resetTokenRepository.findByTokenHash(sha256(resetMail.payload().token()))).isEmpty();
        User stored = userRepository.findById(student.getId()).orElseThrow();
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion + 1);
        assertThat(passwordEncoder.matches(NEW_PASSWORD, stored.getPasswordHash())).isTrue();
    }

    private boolean consumeReset(String token, CountDownLatch ready, CountDownLatch start) throws Exception {
        ready.countDown();
        if (!start.await(5, TimeUnit.SECONDS)) {
            throw new IllegalStateException("reset requests did not start");
        }
        try {
            accountSecurityService.resetPassword(new ResetPasswordRequest(token, NEW_PASSWORD), "203.0.113.11");
            return true;
        } catch (ResponseStatusException ex) {
            return false;
        }
    }

    private ResultActions forgot(String email) throws Exception {
        return mvc.perform(post("/api/auth/forgot-password")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("email", email))))
                .andExpect(status().isAccepted());
    }

    private ResetMail requestReset(User user) throws Exception {
        forgot(user.getEmail());
        OutboxEvent event = eventsFor(user.getId()).stream()
                .max(java.util.Comparator.comparing(OutboxEvent::getId))
                .orElseThrow();
        return new ResetMail(event, decrypt(event));
    }

    private PasswordResetEmailPayload decrypt(OutboxEvent event) {
        try {
            return json.readValue(crypto.decrypt(new EnvelopeCryptoService.EncryptedPayload(
                    event.getKeyId(), event.getPayloadCiphertext())), PasswordResetEmailPayload.class);
        } catch (com.fasterxml.jackson.core.JsonProcessingException ex) {
            throw new IllegalStateException("Could not read the test reset payload", ex);
        }
    }

    private ResultActions change(String authorization, String currentPassword, String newPassword) throws Exception {
        return mvc.perform(post("/api/auth/change-password")
                        .header("Authorization", authorization)
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "currentPassword", currentPassword, "newPassword", newPassword))));
    }

    private ResultActions resetPassword(String token, String newPassword) throws Exception {
        return mvc.perform(post("/api/auth/reset-password")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "token", token, "newPassword", newPassword))));
    }

    private ResultActions loginStudent(String email, String password) throws Exception {
        return mvc.perform(post("/api/student/auth/login")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("email", email, "password", password))));
    }

    private void assertUnauthorized(String token) throws Exception {
        mvc.perform(get("/api/auth/me").header("Authorization", token))
                .andExpect(status().isUnauthorized());
    }

    private void assertRevoked(String token, SessionRevocationReason reason) {
        String jti = jwtService.parse(token.substring(7)).getId();
        var session = sessionRepository.findByJti(jti).orElseThrow();
        assertThat(session.getRevokedAt()).isNotNull();
        assertThat(session.getRevocationReason()).isEqualTo(reason);
    }

    private List<OutboxEvent> eventsFor(Long userId) {
        return outboxRepository.findAll().stream()
                .filter(event -> PasswordResetEmailHandler.AGGREGATE_TYPE.equals(event.getAggregateType()))
                .filter(event -> PasswordResetEmailHandler.EVENT_TYPE.equals(event.getEventType()))
                .filter(event -> userId.equals(event.getAggregateId()))
                .toList();
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is unavailable", ex);
        }
    }

    private record ResetMail(OutboxEvent event, PasswordResetEmailPayload payload) {
    }
}
