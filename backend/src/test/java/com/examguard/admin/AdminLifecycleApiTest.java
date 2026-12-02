package com.examguard.admin;

import com.examguard.account.PasswordResetEmailHandler;
import com.examguard.account.PasswordResetEmailPayload;
import com.examguard.admin.AdminDtos.ChangeRoleRequest;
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
import com.examguard.outbox.OutboxStatus;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.AuditLogRepository;
import com.examguard.repo.OutboxEventRepository;
import com.examguard.repo.PasswordResetTokenRepository;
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
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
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
import static org.mockito.Mockito.reset;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.springframework.http.MediaType.APPLICATION_JSON;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "app.mail.enabled=true",
        "app.outbox.worker-enabled=false"
})
@AutoConfigureMockMvc
@ExtendWith(OutputCaptureExtension.class)
class AdminLifecycleApiTest extends ApiTestBase {

    private static final String OLD_PASSWORD = "TestPassword123!";
    private static final String NEW_PASSWORD = "NewPassword123!";

    @MockitoBean
    private JavaMailSender mailSender;
    @Autowired
    private AdminService adminService;
    @Autowired
    private AuthSessionRepository sessionRepository;
    @Autowired
    private PasswordResetTokenRepository resetTokenRepository;
    @Autowired
    private OutboxEventRepository outboxRepository;
    @Autowired
    private AuditLogRepository auditRepository;
    @Autowired
    private EnvelopeCryptoService crypto;

    @AfterEach
    void cleanUp() {
        outboxRepository.deleteAll();
        resetTokenRepository.deleteAll();
        reset(mailSender);
    }

    @Test
    void onlyAdministratorsCanUseAccountLifecycleEndpoints() throws Exception {
        User target = staff(Role.STUDENT);
        User lecturer = staff(Role.LECTURER);
        User student = staff(Role.STUDENT);

        mvc.perform(get("/api/admin/users")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/admin/users").header("Authorization", bearer(lecturer)))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/admin/users").header("Authorization", bearer(student)))
                .andExpect(status().isForbidden());
        mvc.perform(patch("/api/admin/users/" + target.getId() + "/role")
                        .header("Authorization", bearer(lecturer))
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("role", "ADMIN"))))
                .andExpect(status().isForbidden());
        mvc.perform(post("/api/admin/users/" + target.getId() + "/disable")
                        .header("Authorization", bearer(student)))
                .andExpect(status().isForbidden());

        User unchanged = userRepository.findById(target.getId()).orElseThrow();
        assertThat(unchanged.getRole()).isEqualTo(Role.STUDENT);
        assertThat(unchanged.isEnabled()).isTrue();
        assertThat(unchanged.getTokenVersion()).isZero();
    }

    @Test
    void administratorsCannotLockThemselvesOut() throws Exception {
        User admin = staff(Role.ADMIN);
        String authorization = bearer(admin);

        mvc.perform(patch("/api/admin/users/" + admin.getId() + "/role")
                        .header("Authorization", authorization)
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("role", "STUDENT"))))
                .andExpect(status().isForbidden());
        mvc.perform(post("/api/admin/users/" + admin.getId() + "/disable")
                        .header("Authorization", authorization))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/auth/me").header("Authorization", authorization))
                .andExpect(status().isOk());

        User stored = userRepository.findById(admin.getId()).orElseThrow();
        assertThat(stored.getRole()).isEqualTo(Role.ADMIN);
        assertThat(stored.isEnabled()).isTrue();
        assertThat(stored.getTokenVersion()).isZero();
    }

    @Test
    void concurrentDemotionsCannotRemoveTheLastEnabledAdministrator() throws Exception {
        User first = staff(Role.ADMIN);
        User second = staff(Role.ADMIN);
        ExecutorService executor = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch start = new CountDownLatch(1);
        try {
            Future<Boolean> firstResult = executor.submit(() -> changeRole(first, second.getId(), ready, start));
            Future<Boolean> secondResult = executor.submit(() -> changeRole(second, first.getId(), ready, start));
            assertThat(ready.await(5, TimeUnit.SECONDS)).isTrue();
            start.countDown();

            List<Boolean> outcomes = List.of(firstResult.get(15, TimeUnit.SECONDS),
                    secondResult.get(15, TimeUnit.SECONDS));
            assertThat(outcomes).containsExactlyInAnyOrder(true, false);
        } finally {
            start.countDown();
            executor.shutdownNow();
        }

        List<User> enabledAdmins = userRepository.findAll().stream()
                .filter(user -> List.of(first.getId(), second.getId()).contains(user.getId()))
                .filter(User::isEnabled)
                .filter(user -> user.getRole() == Role.ADMIN)
                .toList();
        assertThat(enabledAdmins).hasSize(1);
    }

    @Test
    void roleChangeRevokesSessionsAndInvalidatesResetDeliveries() throws Exception {
        User target = staff(Role.LECTURER);
        String oldToken = bearer(target);
        ResetMail resetEvent = requestReset(target);
        int oldVersion = target.getTokenVersion();
        User admin = staff(Role.ADMIN);

        mvc.perform(patch("/api/admin/users/" + target.getId() + "/role")
                        .header("Authorization", bearer(admin))
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("role", "REVIEWER"))))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.role").value("REVIEWER"))
                .andExpect(jsonPath("$.enabled").value(true))
                .andExpect(jsonPath("$.createdAt").exists());

        assertUnauthorized(oldToken);
        assertRevoked(oldToken, SessionRevocationReason.ROLE_CHANGED);
        User stored = userRepository.findById(target.getId()).orElseThrow();
        assertThat(stored.getRole()).isEqualTo(Role.REVIEWER);
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion + 1);
        assertThat(passwordEncoder.matches(OLD_PASSWORD, stored.getPasswordHash())).isTrue();
        assertThat(resetTokensFor(target.getId())).isEmpty();
        OutboxEvent superseded = outboxRepository.findById(resetEvent.event().getId()).orElseThrow();
        assertThat(superseded.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(superseded.getErrorCode()).isEqualTo("SUPERSEDED");
        assertThat(superseded.getPayloadCiphertext()).isNull();

        mvc.perform(post("/api/auth/login")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "email", target.getEmail(), "password", OLD_PASSWORD))))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.user.role").value("REVIEWER"));
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "USER_ROLE_CHANGED".equals(audit.getAction())
                        && target.getId().equals(audit.getEntityId()))
                .toList())
                .singleElement()
                .satisfies(audit -> assertThat(audit.getDetailJson())
                        .contains("LECTURER", "REVIEWER")
                        .doesNotContain(OLD_PASSWORD));
    }

    @Test
    void disableAndEnableRevokeAccountAndAttemptSessions() throws Exception {
        User student = staff(Role.STUDENT);
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, "ADMIN-DISABLE-" + UUID.randomUUID(), ExamStatus.OPEN);
        Attempt attempt = attempt(exam, candidate(exam, "C-1"), AttemptStatus.IN_PROGRESS);
        attempt.setStudentUser(student);
        attemptRepository.save(attempt);
        String firstAccount = bearer(student);
        String secondAccount = bearer(student);
        String attemptToken = "Bearer " + authSessionService.issueAttemptToken(attempt).token();
        ResetMail resetEvent = requestReset(student);
        int oldVersion = student.getTokenVersion();
        User admin = staff(Role.ADMIN);

        mvc.perform(post("/api/admin/users/" + student.getId() + "/disable")
                        .header("Authorization", bearer(admin)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false))
                .andExpect(jsonPath("$.disabledAt").exists());

        assertUnauthorized(firstAccount);
        assertUnauthorized(secondAccount);
        assertUnauthorized(attemptToken);
        assertRevoked(firstAccount, SessionRevocationReason.USER_DISABLED);
        assertRevoked(secondAccount, SessionRevocationReason.USER_DISABLED);
        assertRevoked(attemptToken, SessionRevocationReason.USER_DISABLED);
        loginStudent(student.getEmail(), OLD_PASSWORD).andExpect(status().isUnauthorized());
        mvc.perform(post("/api/admin/users/" + student.getId() + "/force-password-reset")
                        .header("Authorization", bearer(admin)))
                .andExpect(status().isConflict());

        User disabled = userRepository.findById(student.getId()).orElseThrow();
        assertThat(disabled.isEnabled()).isFalse();
        assertThat(disabled.getDisabledAt()).isNotNull();
        assertThat(disabled.getTokenVersion()).isEqualTo(oldVersion + 1);
        assertThat(passwordEncoder.matches(OLD_PASSWORD, disabled.getPasswordHash())).isTrue();
        assertThat(resetTokensFor(student.getId())).isEmpty();
        OutboxEvent superseded = outboxRepository.findById(resetEvent.event().getId()).orElseThrow();
        assertThat(superseded.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(superseded.getPayloadCiphertext()).isNull();

        mvc.perform(post("/api/admin/users/" + student.getId() + "/enable")
                        .header("Authorization", bearer(admin)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(true));
        loginStudent(student.getEmail(), OLD_PASSWORD).andExpect(status().isOk());
        assertUnauthorized(firstAccount);

        User enabled = userRepository.findById(student.getId()).orElseThrow();
        assertThat(enabled.isEnabled()).isTrue();
        assertThat(enabled.getDisabledAt()).isNull();
        assertThat(enabled.getTokenVersion()).isEqualTo(oldVersion + 1);
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "USER_DISABLED".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId()))
                .toList()).hasSize(1);
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "USER_ENABLED".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId()))
                .toList()).hasSize(1);
    }

    @Test
    void activeExamOwnersCannotBeDemotedOrDisabled() throws Exception {
        User owner = staff(Role.LECTURER);
        User admin = staff(Role.ADMIN);
        String ownerToken = bearer(owner);
        String adminToken = bearer(admin);
        Exam exam = exam(owner, "ADMIN-OWNER-" + UUID.randomUUID(), ExamStatus.OPEN);

        mvc.perform(patch("/api/admin/users/" + owner.getId() + "/role")
                        .header("Authorization", adminToken)
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("role", "REVIEWER"))))
                .andExpect(status().isConflict());
        mvc.perform(post("/api/admin/users/" + owner.getId() + "/disable")
                        .header("Authorization", adminToken))
                .andExpect(status().isConflict());
        mvc.perform(get("/api/exams/" + exam.getId()).header("Authorization", ownerToken))
                .andExpect(status().isOk());

        exam.setStatus(ExamStatus.CLOSED);
        examRepository.save(exam);
        Attempt attempt = attempt(exam, candidate(exam, "C-1"), AttemptStatus.IN_PROGRESS);
        mvc.perform(post("/api/admin/users/" + owner.getId() + "/disable")
                        .header("Authorization", adminToken))
                .andExpect(status().isConflict());

        attempt.setStatus(AttemptStatus.SUBMITTED);
        attempt.setSubmittedAt(Instant.now());
        attemptRepository.save(attempt);
        mvc.perform(patch("/api/admin/users/" + owner.getId() + "/role")
                        .header("Authorization", adminToken)
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("role", "REVIEWER"))))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.role").value("REVIEWER"));
    }

    @Test
    void forcedPasswordResetRevokesSessionsAndQueuesEncryptedEmail(CapturedOutput output) throws Exception {
        User student = staff(Role.STUDENT);
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, "ADMIN-RESET-" + UUID.randomUUID(), ExamStatus.OPEN);
        Attempt attempt = attempt(exam, candidate(exam, "C-1"), AttemptStatus.IN_PROGRESS);
        attempt.setStudentUser(student);
        attemptRepository.save(attempt);
        String accountToken = bearer(student);
        String attemptToken = "Bearer " + authSessionService.issueAttemptToken(attempt).token();
        ResetMail first = requestReset(student);
        int oldVersion = student.getTokenVersion();
        User admin = staff(Role.ADMIN);

        mvc.perform(post("/api/admin/users/" + student.getId() + "/force-password-reset")
                        .header("Authorization", bearer(admin)))
                .andExpect(status().isAccepted())
                .andExpect(content().string(""));

        assertUnauthorized(accountToken);
        assertUnauthorized(attemptToken);
        assertRevoked(accountToken, SessionRevocationReason.ADMIN_REVOKED);
        assertRevoked(attemptToken, SessionRevocationReason.ADMIN_REVOKED);
        User stored = userRepository.findById(student.getId()).orElseThrow();
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion);
        assertThat(passwordEncoder.matches(OLD_PASSWORD, stored.getPasswordHash())).isTrue();

        List<OutboxEvent> events = eventsFor(student.getId());
        assertThat(events).hasSize(2);
        OutboxEvent oldEvent = outboxRepository.findById(first.event().getId()).orElseThrow();
        assertThat(oldEvent.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(oldEvent.getErrorCode()).isEqualTo("SUPERSEDED");
        ResetMail current = events.stream()
                .max(java.util.Comparator.comparing(OutboxEvent::getId))
                .map(event -> new ResetMail(event, decrypt(event)))
                .orElseThrow();
        assertThat(current.event().getStatus()).isEqualTo(OutboxStatus.PENDING);
        assertThat(current.event().getPayloadCiphertext()).isNotNull();
        assertThat(new String(current.event().getPayloadCiphertext(), StandardCharsets.UTF_8))
                .doesNotContain(current.payload().token());
        assertThat(output.getAll()).doesNotContain(current.payload().token());
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "PASSWORD_RESET_REQUESTED".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId())
                        && admin.getId().equals(audit.getActor().getId()))
                .toList())
                .singleElement()
                .satisfies(audit -> assertThat(audit.getDetailJson())
                        .contains("ADMIN")
                        .doesNotContain(current.payload().token()));
        verifyNoInteractions(mailSender);

        mvc.perform(post("/api/auth/reset-password")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "token", current.payload().token(), "newPassword", NEW_PASSWORD))))
                .andExpect(status().isNoContent());
        loginStudent(student.getEmail(), OLD_PASSWORD).andExpect(status().isUnauthorized());
        loginStudent(student.getEmail(), NEW_PASSWORD).andExpect(status().isOk());
    }

    @Test
    void explicitSessionRevocationDoesNotChangePasswordOrTokenVersion() throws Exception {
        User student = staff(Role.STUDENT);
        String firstAccount = bearer(student);
        String secondAccount = bearer(student);
        int oldVersion = student.getTokenVersion();
        User admin = staff(Role.ADMIN);

        mvc.perform(post("/api/admin/users/" + student.getId() + "/revoke-sessions")
                        .header("Authorization", bearer(admin)))
                .andExpect(status().isNoContent());

        assertUnauthorized(firstAccount);
        assertUnauthorized(secondAccount);
        assertRevoked(firstAccount, SessionRevocationReason.ADMIN_REVOKED);
        assertRevoked(secondAccount, SessionRevocationReason.ADMIN_REVOKED);
        User stored = userRepository.findById(student.getId()).orElseThrow();
        assertThat(stored.getTokenVersion()).isEqualTo(oldVersion);
        assertThat(passwordEncoder.matches(OLD_PASSWORD, stored.getPasswordHash())).isTrue();
        loginStudent(student.getEmail(), OLD_PASSWORD).andExpect(status().isOk());
        assertThat(auditRepository.findAll().stream()
                .filter(audit -> "SESSIONS_REVOKED".equals(audit.getAction())
                        && student.getId().equals(audit.getEntityId()))
                .toList())
                .singleElement()
                .satisfies(audit -> assertThat(audit.getDetailJson()).contains("ADMIN_REVOKED"));
    }

    @Test
    void createAndListExposeLifecycleStateWithoutSecrets() throws Exception {
        User admin = staff(Role.ADMIN);
        String email = "lifecycle-" + UUID.randomUUID() + "@test.local";
        String body = mvc.perform(post("/api/admin/users")
                        .header("Authorization", bearer(admin))
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "email", email,
                                "displayName", "Lifecycle Student",
                                "password", OLD_PASSWORD,
                                "role", "STUDENT"))))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.email").value(email))
                .andExpect(jsonPath("$.role").value("STUDENT"))
                .andExpect(jsonPath("$.enabled").value(true))
                .andExpect(jsonPath("$.createdAt").exists())
                .andExpect(jsonPath("$.password").doesNotExist())
                .andExpect(jsonPath("$.passwordHash").doesNotExist())
                .andReturn().getResponse().getContentAsString();
        long id = json.readTree(body).get("id").asLong();

        String listed = mvc.perform(get("/api/admin/users").header("Authorization", bearer(admin)))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        JsonNode users = json.readTree(listed);
        assertThat(users.findValuesAsText("email")).contains(email);
        assertThat(users.toString()).doesNotContain(OLD_PASSWORD);

        mvc.perform(post("/api/admin/users")
                        .header("Authorization", bearer(admin))
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "email", email,
                                "displayName", "Duplicate",
                                "password", OLD_PASSWORD,
                                "role", "STUDENT"))))
                .andExpect(status().isConflict());
        assertThat(userRepository.findById(id).orElseThrow().isEnabled()).isTrue();
    }

    @Test
    void unchangedRoleAndRepeatedLifecycleTransitionsReturnConflict() throws Exception {
        User target = staff(Role.STUDENT);
        User admin = staff(Role.ADMIN);
        String adminToken = bearer(admin);

        mvc.perform(patch("/api/admin/users/" + target.getId() + "/role")
                        .header("Authorization", adminToken)
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("role", "STUDENT"))))
                .andExpect(status().isConflict());
        mvc.perform(post("/api/admin/users/" + target.getId() + "/enable")
                        .header("Authorization", adminToken))
                .andExpect(status().isConflict());
        mvc.perform(post("/api/admin/users/" + target.getId() + "/disable")
                        .header("Authorization", adminToken))
                .andExpect(status().isOk());
        mvc.perform(post("/api/admin/users/" + target.getId() + "/disable")
                        .header("Authorization", adminToken))
                .andExpect(status().isConflict());
        mvc.perform(post("/api/admin/users/" + target.getId() + "/enable")
                        .header("Authorization", adminToken))
                .andExpect(status().isOk());
        mvc.perform(post("/api/admin/users/" + target.getId() + "/enable")
                        .header("Authorization", adminToken))
                .andExpect(status().isConflict());
    }

    private boolean changeRole(User actor, Long targetId, CountDownLatch ready, CountDownLatch start)
            throws Exception {
        List<GrantedAuthority> authorities = List.of(new SimpleGrantedAuthority("ROLE_ADMIN"));
        UsernamePasswordAuthenticationToken authentication = new UsernamePasswordAuthenticationToken(
                actor.getId().toString(), null, authorities);
        ready.countDown();
        if (!start.await(5, TimeUnit.SECONDS)) {
            throw new IllegalStateException("role changes did not start");
        }
        try {
            adminService.changeRole(authentication, targetId, new ChangeRoleRequest(Role.REVIEWER));
            return true;
        } catch (ResponseStatusException ex) {
            return false;
        }
    }

    private ResetMail requestReset(User user) throws Exception {
        mvc.perform(post("/api/auth/forgot-password")
                        .contentType(APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("email", user.getEmail()))))
                .andExpect(status().isAccepted());
        OutboxEvent event = eventsFor(user.getId()).stream()
                .max(java.util.Comparator.comparing(OutboxEvent::getId))
                .orElseThrow();
        return new ResetMail(event, decrypt(event));
    }

    private PasswordResetEmailPayload decrypt(OutboxEvent event) {
        try {
            return json.readValue(crypto.decrypt(
                    new EnvelopeCryptoService.EncryptedPayload(event.getKeyId(), event.getPayloadCiphertext())),
                    PasswordResetEmailPayload.class);
        } catch (com.fasterxml.jackson.core.JsonProcessingException ex) {
            throw new IllegalStateException("Could not read the test reset payload", ex);
        }
    }

    private List<PasswordResetToken> resetTokensFor(Long userId) {
        return resetTokenRepository.findAll().stream()
                .filter(token -> userId.equals(token.getUser().getId()))
                .toList();
    }

    private List<OutboxEvent> eventsFor(Long userId) {
        return outboxRepository.findAll().stream()
                .filter(event -> PasswordResetEmailHandler.AGGREGATE_TYPE.equals(event.getAggregateType()))
                .filter(event -> PasswordResetEmailHandler.EVENT_TYPE.equals(event.getEventType()))
                .filter(event -> userId.equals(event.getAggregateId()))
                .toList();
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

    private org.springframework.test.web.servlet.ResultActions loginStudent(String email, String password)
            throws Exception {
        return mvc.perform(post("/api/student/auth/login")
                .contentType(APPLICATION_JSON)
                .content(json.writeValueAsString(Map.of("email", email, "password", password))));
    }

    private record ResetMail(OutboxEvent event, PasswordResetEmailPayload payload) {
    }
}
