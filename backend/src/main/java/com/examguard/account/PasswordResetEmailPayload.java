package com.examguard.account;

import java.time.Instant;

public record PasswordResetEmailPayload(
        Long userId,
        Long resetTokenId,
        String recipient,
        String resetUrl,
        String token,
        Instant expiresAt) {
}
