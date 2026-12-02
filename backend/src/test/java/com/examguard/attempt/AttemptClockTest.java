package com.examguard.attempt;

import com.examguard.domain.Attempt;
import com.examguard.domain.Exam;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.time.temporal.ChronoUnit;

import static org.assertj.core.api.Assertions.assertThat;

class AttemptClockTest {

    private Attempt attempt(Instant activeStartedAt) {
        Exam exam = new Exam();
        exam.setDurationMinutes(60);
        Attempt attempt = new Attempt();
        attempt.setExam(exam);
        attempt.setStartedAt(activeStartedAt.minus(5, ChronoUnit.MINUTES));
        attempt.setActiveStartedAt(activeStartedAt);
        return attempt;
    }

    @Test
    void deadlineEqualityCountsAsExpired() {
        Attempt attempt = attempt(Instant.parse("2026-11-28T10:00:00Z"));
        Instant deadline = Instant.parse("2026-11-28T11:00:00Z");

        assertThat(AttemptClock.isPastDeadline(attempt, deadline.minusNanos(1))).isFalse();
        assertThat(AttemptClock.isPastDeadline(attempt, deadline)).isTrue();
        assertThat(AttemptClock.isPastDeadline(attempt, deadline.plusNanos(1))).isTrue();
    }

    @Test
    void deadlineFallsBackToJoinTimeBeforeTheTimerStarts() {
        Attempt attempt = attempt(Instant.parse("2026-11-28T10:00:00Z"));
        attempt.setActiveStartedAt(null);

        assertThat(AttemptClock.deadline(attempt))
                .isEqualTo(Instant.parse("2026-11-28T10:55:00Z"));
    }

    @Test
    void theJoinTimeDurationSnapshotWinsOverLaterExamEdits() {
        Attempt attempt = attempt(Instant.parse("2026-11-28T10:00:00Z"));
        attempt.setDurationMinutes(60);
        attempt.getExam().setDurationMinutes(15);

        assertThat(AttemptClock.durationMinutes(attempt)).isEqualTo(60);
        assertThat(AttemptClock.deadline(attempt)).isEqualTo(Instant.parse("2026-11-28T11:00:00Z"));
    }
}
