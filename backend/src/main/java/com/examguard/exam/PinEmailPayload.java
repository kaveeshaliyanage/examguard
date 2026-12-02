package com.examguard.exam;

import java.time.Instant;

public record PinEmailPayload(
        Long examId,
        Instant issuedAt,
        String examCode,
        String examTitle,
        Instant opensAt,
        Instant closesAt,
        String recipient,
        String pin) {
}
