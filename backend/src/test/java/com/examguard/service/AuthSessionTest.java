package com.examguard.service;

import com.examguard.domain.Attempt;
import com.examguard.domain.AttemptStatus;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.CandidateRepository;
import com.examguard.support.ApiTestBase;
import com.fasterxml.jackson.databind.JsonNode;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;

import java.time.Instant;
import java.util.Map;
import java.util.UUID;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class AuthSessionTest extends ApiTestBase {

    @Autowired
    private AuthSessionRepository sessionRepository;
    @Autowired
    private CandidateRepository candidateRepository;

    @Test
    void logoutRevokesOnlyTheCurrentSessionAndLogoutAllRevokesTheRest() throws Exception {
        User lecturer = staff(Role.LECTURER);
        String first = bearer(lecturer);
        String second = bearer(lecturer);

        mvc.perform(post("/api/auth/logout").header("Authorization", first))
                .andExpect(status().isNoContent());
        mvc.perform(get("/api/auth/me").header("Authorization", first))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/auth/me").header("Authorization", second))
                .andExpect(status().isOk());

        mvc.perform(post("/api/auth/logout-all").header("Authorization", second))
                .andExpect(status().isNoContent());
        mvc.perform(get("/api/auth/me").header("Authorization", second))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/auth/me").header("Authorization", bearer(lecturer)))
                .andExpect(status().isOk());
    }

    @Test
    void studentLogoutAliasesRevokeAccountSessions() throws Exception {
        User student = staff(Role.STUDENT);
        String first = bearer(student);
        String second = bearer(student);

        mvc.perform(post("/api/student/auth/logout").header("Authorization", first))
                .andExpect(status().isNoContent());
        mvc.perform(get("/api/student/me").header("Authorization", first))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/student/me").header("Authorization", second))
                .andExpect(status().isOk());

        mvc.perform(post("/api/student/auth/logout-all").header("Authorization", second))
                .andExpect(status().isNoContent());
        mvc.perform(get("/api/student/me").header("Authorization", second))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void disabledUsersAndStaleTokenVersionsAreRejectedImmediately() throws Exception {
        User admin = staff(Role.ADMIN);
        String token = bearer(admin);

        admin.setEnabled(false);
        userRepository.save(admin);
        mvc.perform(get("/api/admin/users").header("Authorization", token))
                .andExpect(status().isUnauthorized());

        admin.setEnabled(true);
        admin.setTokenVersion(admin.getTokenVersion() + 1);
        userRepository.save(admin);
        mvc.perform(get("/api/admin/users").header("Authorization", token))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void currentDatabaseRoleReplacesTheRoleCapturedAtLogin() throws Exception {
        User admin = staff(Role.ADMIN);
        String token = bearer(admin);

        admin.setRole(Role.LECTURER);
        userRepository.save(admin);

        mvc.perform(get("/api/admin/users").header("Authorization", token))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/auth/me").header("Authorization", token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.role").value("LECTURER"));
    }

    @Test
    void tokenTypeMustMatchTheCurrentUserRole() throws Exception {
        User student = staff(Role.STUDENT);
        User admin = staff(Role.ADMIN);

        String staffTokenForStudent = authSessionService.issueStaffToken(student).token();
        String accountTokenForAdmin = authSessionService.issueStudentToken(admin).token();

        mvc.perform(get("/api/student/me").header("Authorization", "Bearer " + staffTokenForStudent))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/auth/me").header("Authorization", "Bearer " + accountTokenForAdmin))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void linkedAttemptSessionsFollowAccountDisablementAndTokenVersion() throws Exception {
        User owner = staff(Role.LECTURER);
        User student = staff(Role.STUDENT);
        Exam exam = exam(owner, "SESSION-" + UUID.randomUUID(), ExamStatus.OPEN);
        Attempt attempt = attempt(exam, candidate(exam, "C-1"), AttemptStatus.IN_PROGRESS);
        attempt.setStudentUser(student);
        attemptRepository.save(attempt);
        String attemptToken = "Bearer " + authSessionService.issueAttemptToken(attempt).token();
        String collectorToken = "Bearer " + authSessionService.issueCollectorToken(attempt).token();

        mvc.perform(get("/api/attempts/" + attempt.getId()).header("Authorization", attemptToken))
                .andExpect(status().isOk());

        student.setEnabled(false);
        userRepository.save(student);
        mvc.perform(get("/api/attempts/" + attempt.getId()).header("Authorization", attemptToken))
                .andExpect(status().isUnauthorized());
        mvc.perform(post("/api/attempts/" + attempt.getId() + "/heartbeat")
                        .header("Authorization", collectorToken))
                .andExpect(status().isUnauthorized());

        student.setEnabled(true);
        student.setTokenVersion(student.getTokenVersion() + 1);
        userRepository.save(student);
        mvc.perform(get("/api/attempts/" + attempt.getId()).header("Authorization", attemptToken))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void revokedAttemptTokenCannotReadOrResumeTheAttempt() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, "RESUME-" + UUID.randomUUID(), ExamStatus.OPEN);
        question(exam, 1);
        JsonNode joined = guestJoin(exam);
        long attemptId = joined.get("attemptId").asLong();
        String candidateCode = candidateCode(attemptId);
        String token = "Bearer " + joined.get("sessionToken").asText();

        mvc.perform(post("/api/auth/logout").header("Authorization", token))
                .andExpect(status().isNoContent());
        mvc.perform(get("/api/attempts/" + attemptId).header("Authorization", token))
                .andExpect(status().isUnauthorized());
        mvc.perform(post("/api/public/join")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "examCode", exam.getCode(),
                                "candidateCode", candidateCode,
                                "resumeToken", joined.get("sessionToken").asText()))))
                .andExpect(status().isForbidden());
    }

    @Test
    void expiredDatabaseSessionIsRejectedBeforeItsJwtExpires() throws Exception {
        User lecturer = staff(Role.LECTURER);
        String token = bearer(lecturer);
        String jti = jwtService.parse(token.substring(7)).getId();
        var session = sessionRepository.findByJti(jti).orElseThrow();
        session.setExpiresAt(Instant.now().minusSeconds(1));
        sessionRepository.save(session);

        mvc.perform(get("/api/auth/me").header("Authorization", token))
                .andExpect(status().isUnauthorized());
    }

    private JsonNode guestJoin(Exam exam) throws Exception {
        String body = mvc.perform(post("/api/public/join")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of(
                                "examCode", exam.getCode(), "candidateCode", "C-" + UUID.randomUUID()))))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        return json.readTree(body);
    }

    private String candidateCode(long attemptId) {
        Attempt attempt = attemptRepository.findById(attemptId).orElseThrow();
        return candidateRepository.findById(attempt.getCandidate().getId()).orElseThrow().getCode();
    }
}
