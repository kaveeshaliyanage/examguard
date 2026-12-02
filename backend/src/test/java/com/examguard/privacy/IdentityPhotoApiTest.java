package com.examguard.privacy;

import com.examguard.domain.Attempt;
import com.examguard.domain.AuditLog;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.IdentityPhoto;
import com.examguard.domain.PermissionLevel;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.repo.IdentityPhotoRepository;
import com.examguard.support.ApiTestBase;
import com.fasterxml.jackson.databind.JsonNode;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.MediaType;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Identity photos are encrypted at rest, expire after the retention period, and can be deleted by owners. */
class IdentityPhotoApiTest extends ApiTestBase {

    private static final String PHOTO = "data:image/jpeg;base64,SURFTlRJVFktUEhPVE8tUExBSU5URVhU";

    @Autowired
    private IdentityPhotoRepository photoRepository;
    @Autowired
    private IdentityPhotoRetentionJob retentionJob;
    @Autowired
    private LegacyIdentityPhotoMigrator legacyMigrator;
    @Autowired
    private IdentityPhotoKeyRotator keyRotator;

    @Test
    void preflightPhotoIsStoredEncryptedOutsideTheAttemptAndShownToStaff() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = preflightExam(owner);
        long attemptId = joinAndCompletePreflight(exam, "P-001");

        Attempt attempt = attemptRepository.findById(attemptId).orElseThrow();
        assertThat(attempt.getProfilePhoto()).isNull();
        IdentityPhoto stored = photoRepository.findById(attemptId).orElseThrow();
        assertThat(new String(stored.getCiphertext(), StandardCharsets.ISO_8859_1)).doesNotContain("SURFTlRJVFk");
        assertThat(Duration.between(stored.getTakenAt(), stored.getExpiresAt())).isEqualTo(Duration.ofDays(90));

        mvc.perform(get("/api/exams/" + exam.getId() + "/attempts/" + attemptId + "/preflight")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.photoDataUrl").value(PHOTO))
                .andExpect(jsonPath("$.photoExpiresAt").isNotEmpty());
        mvc.perform(get("/api/exams/" + exam.getId() + "/attempts").header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].hasPhoto").value(true));
    }

    @Test
    void retentionSweepDeletesExpiredPhotosAndAuditsTheCount() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = preflightExam(owner);
        long expiredId = joinAndCompletePreflight(exam, "P-010");
        long freshId = joinAndCompletePreflight(exam, "P-011");
        IdentityPhoto expired = photoRepository.findById(expiredId).orElseThrow();
        expired.setExpiresAt(Instant.now().minus(1, ChronoUnit.MINUTES).truncatedTo(ChronoUnit.MICROS));
        photoRepository.save(expired);

        // An expired photo is never shown, even before the sweep runs.
        mvc.perform(get("/api/exams/" + exam.getId() + "/attempts/" + expiredId + "/preflight")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.photoDataUrl").doesNotExist());

        assertThat(retentionJob.purge(Instant.now())).isEqualTo(1);
        assertThat(photoRepository.existsById(expiredId)).isFalse();
        assertThat(photoRepository.existsById(freshId)).isTrue();
        assertThat(auditLogRepository.findAll()).extracting(AuditLog::getAction).contains("IDENTITY_PHOTOS_EXPIRED");
        assertThat(retentionJob.purge(Instant.now())).isZero();
    }

    @Test
    void ownersDeleteOnePhotoOrEveryPhotoForAnExamAndOthersCannot() throws Exception {
        User owner = staff(Role.LECTURER);
        User viewer = staff(Role.LECTURER);
        Exam exam = preflightExam(owner);
        grant(exam, viewer, PermissionLevel.VIEWER);
        long first = joinAndCompletePreflight(exam, "P-020");
        long second = joinAndCompletePreflight(exam, "P-021");
        long third = joinAndCompletePreflight(exam, "P-022");
        String path = "/api/exams/" + exam.getId() + "/attempts/" + first + "/photo";

        mvc.perform(delete(path).header("Authorization", bearer(viewer))).andExpect(status().isForbidden());
        mvc.perform(delete(path).header("Authorization", bearer(owner))).andExpect(status().isNoContent());
        mvc.perform(delete(path).header("Authorization", bearer(owner))).andExpect(status().isNotFound());
        assertThat(photoRepository.existsById(first)).isFalse();

        mvc.perform(delete("/api/exams/" + exam.getId() + "/photos").header("Authorization", bearer(viewer)))
                .andExpect(status().isForbidden());
        mvc.perform(delete("/api/exams/" + exam.getId() + "/photos").header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.deleted").value(2));
        assertThat(photoRepository.existsById(second)).isFalse();
        assertThat(photoRepository.existsById(third)).isFalse();
        assertThat(auditLogRepository.findAll()).extracting(AuditLog::getAction)
                .contains("IDENTITY_PHOTO_DELETED", "IDENTITY_PHOTOS_DELETED");
    }

    @Test
    void legacyPlaintextPhotosAreEncryptedAndClearedKeepingTheirCaptureTime() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, code(), ExamStatus.OPEN);
        Attempt legacy = attempt(exam, candidate(exam, "L-001"), com.examguard.domain.AttemptStatus.SUBMITTED);
        Instant takenAt = Instant.now().minus(10, ChronoUnit.DAYS).truncatedTo(ChronoUnit.MICROS);
        legacy.setProfilePhoto(PHOTO);
        legacy.setPhotoTakenAt(takenAt);
        attemptRepository.save(legacy);

        legacyMigrator.run(null);
        legacyMigrator.run(null);

        assertThat(attemptRepository.findById(legacy.getId()).orElseThrow().getProfilePhoto()).isNull();
        IdentityPhoto stored = photoRepository.findById(legacy.getId()).orElseThrow();
        assertThat(stored.getTakenAt()).isEqualTo(takenAt);
        assertThat(stored.getExpiresAt()).isEqualTo(takenAt.plus(90, ChronoUnit.DAYS));
        mvc.perform(get("/api/exams/" + exam.getId() + "/attempts/" + legacy.getId() + "/preflight")
                        .header("Authorization", bearer(owner)))
                .andExpect(jsonPath("$.photoDataUrl").value(PHOTO));
    }

    @Test
    void photosUnderARetiredKeyAreReEncryptedWithTheActiveKeyOnStartup() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = preflightExam(owner);
        long attemptId = joinAndCompletePreflight(exam, "P-030");
        // Simulate a photo written before the rotation, under the key now listed as retired.
        com.examguard.crypto.EnvelopeCryptoService oldService = new com.examguard.crypto.EnvelopeCryptoService(
                "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE=", "", "old-test");
        var old = oldService.encrypt(PHOTO, "identity-photo");
        IdentityPhoto stored = photoRepository.findById(attemptId).orElseThrow();
        stored.setKeyId(old.keyId());
        stored.setCiphertext(old.ciphertext());
        photoRepository.save(stored);

        keyRotator.run(null);

        assertThat(photoRepository.findById(attemptId).orElseThrow().getKeyId()).isEqualTo("test");
        mvc.perform(get("/api/exams/" + exam.getId() + "/attempts/" + attemptId + "/preflight")
                        .header("Authorization", bearer(owner)))
                .andExpect(jsonPath("$.photoDataUrl").value(PHOTO));
    }

    private String code() {
        return "IP-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase();
    }

    private Exam preflightExam(User owner) {
        Exam exam = exam(owner, code(), ExamStatus.OPEN);
        question(exam, 1);
        exam.setRequiresPreflight(true);
        return examRepository.save(exam);
    }

    private long joinAndCompletePreflight(Exam exam, String candidateCode) throws Exception {
        String joined = mvc.perform(post("/api/public/join")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(Map.of("examCode", exam.getCode(), "candidateCode", candidateCode))))
                .andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        JsonNode body = json.readTree(joined);
        long attemptId = body.get("attemptId").asLong();
        Map<String, Object> payload = new HashMap<>();
        for (String check : new String[] {"fullscreen", "connectionOk", "deviceOk", "micOk", "noiseOk",
                "cameraOk", "faceDetected", "gazeOnScreen"}) {
            payload.put(check, true);
        }
        payload.put("noiseLevel", "-54 dBFS");
        payload.put("photoDataUrl", PHOTO);
        payload.put("checks", Map.of("gazeMethod", "native"));
        mvc.perform(post("/api/attempts/" + attemptId + "/preflight")
                        .header("Authorization", "Bearer " + body.get("sessionToken").asText())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json.writeValueAsString(payload)))
                .andExpect(status().isOk());
        return attemptId;
    }
}
