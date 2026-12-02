package com.examguard.attempt;

import com.examguard.domain.Attempt;

import java.time.Instant;
import java.time.temporal.ChronoUnit;

/** One source of truth for when the exam clock started and when it must stop. */
public final class AttemptClock {

    private AttemptClock() {
    }

    /**
     * The clock starts when the supervised pre-exam window is confirmed. Attempts created before
     * that window existed fall back to their join time, which the V5 migration also backfills.
     */
    public static Instant start(Attempt attempt) {
        return attempt.getActiveStartedAt() != null ? attempt.getActiveStartedAt() : attempt.getStartedAt();
    }

    /**
     * The duration the attempt was joined with. Editing the exam afterwards only affects new attempts;
     * the exam value is a fallback for an entity that has not been persisted yet.
     */
    public static int durationMinutes(Attempt attempt) {
        Integer snapshot = attempt.getDurationMinutes();
        return snapshot != null ? snapshot : attempt.getExam().getDurationMinutes();
    }

    public static Instant deadline(Attempt attempt) {
        return start(attempt).plus(durationMinutes(attempt), ChronoUnit.MINUTES);
    }

    public static boolean isPastDeadline(Attempt attempt, Instant now) {
        return !now.isBefore(deadline(attempt));
    }
}
