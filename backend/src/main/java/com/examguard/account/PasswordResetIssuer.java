package com.examguard.account;

import com.examguard.domain.PasswordResetToken;
import com.examguard.domain.User;
import com.examguard.outbox.OutboxService;
import com.examguard.repo.PasswordResetTokenRepository;
import com.examguard.service.AuditService;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.util.UriComponentsBuilder;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Map;

@Service
public class PasswordResetIssuer {

    private static final SecureRandom RANDOM = new SecureRandom();

    private final PasswordResetTokenRepository resetTokenRepository;
    private final OutboxService outboxService;
    private final AuditService auditService;
    private final ObjectMapper objectMapper;
    private final int resetTokenTtlMinutes;
    private final String resetUrl;

    public PasswordResetIssuer(
            PasswordResetTokenRepository resetTokenRepository,
            OutboxService outboxService,
            AuditService auditService,
            ObjectMapper objectMapper,
            @Value("${app.security.reset-token-ttl-minutes:30}") int resetTokenTtlMinutes,
            @Value("${app.security.reset-url:http://localhost:5173/reset-password}") String resetUrl) {
        if (resetTokenTtlMinutes < 1) {
            throw new IllegalStateException("app.security.reset-token-ttl-minutes must be positive");
        }
        if (resetUrl == null || resetUrl.isBlank()) {
            throw new IllegalStateException("app.security.reset-url must not be blank");
        }
        this.resetTokenRepository = resetTokenRepository;
        this.outboxService = outboxService;
        this.auditService = auditService;
        this.objectMapper = objectMapper;
        this.resetTokenTtlMinutes = resetTokenTtlMinutes;
        this.resetUrl = resetUrl.trim();
    }

    /** The caller must hold the user row write lock. */
    @Transactional
    public void issueForLockedUser(User user, User actor, Map<String, Object> auditDetail) {
        if (!user.isEnabled()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "User account is disabled");
        }
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        resetTokenRepository.invalidateActiveForUser(user.getId(), now);
        outboxService.supersedePending(PasswordResetEmailHandler.AGGREGATE_TYPE, user.getId(),
                PasswordResetEmailHandler.EVENT_TYPE);

        String token = generateToken();
        PasswordResetToken resetToken = new PasswordResetToken();
        resetToken.setUser(user);
        resetToken.setTokenHash(sha256(token));
        resetToken.setExpiresAt(now.plus(resetTokenTtlMinutes, ChronoUnit.MINUTES));
        resetToken = resetTokenRepository.saveAndFlush(resetToken);

        PasswordResetEmailPayload payload = new PasswordResetEmailPayload(
                user.getId(), resetToken.getId(), user.getEmail(), resetLink(token), token,
                resetToken.getExpiresAt());
        String plaintext;
        try {
            plaintext = objectMapper.writeValueAsString(payload);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Could not serialize the password reset email", ex);
        }
        outboxService.enqueue(PasswordResetEmailHandler.AGGREGATE_TYPE, user.getId(),
                PasswordResetEmailHandler.EVENT_TYPE,
                user.getId() + ":password-reset:" + resetToken.getId(), user.getEmail(), plaintext);
        auditService.record(actor, null, "PASSWORD_RESET_REQUESTED", "APP_USER", user.getId(), auditDetail);
    }

    private String resetLink(String token) {
        return UriComponentsBuilder.fromUriString(resetUrl)
                .queryParam("token", token)
                .build()
                .toUriString();
    }

    private static String generateToken() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is unavailable", ex);
        }
    }
}
