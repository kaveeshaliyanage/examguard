-- Expired attempts, including late manual submissions, are auto-submitted at their exact deadline.
UPDATE attempt a
SET status = 'SUBMITTED',
    auto_submitted = TRUE,
    submitted_at = COALESCE(a.active_started_at, a.started_at)
        + make_interval(mins => e.duration_minutes),
    late_submission = FALSE
FROM exam e
WHERE e.id = a.exam_id
  AND (a.status = 'EXPIRED'
       OR (a.status = 'SUBMITTED'
           AND (a.late_submission = TRUE
                OR a.submitted_at >= COALESCE(a.active_started_at, a.started_at)
                    + make_interval(mins => e.duration_minutes))));

-- Keep focus loss and focus return for the same episode while deduplicating retries.
ALTER TABLE integrity_event
    DROP CONSTRAINT uk_integrity_attempt_episode,
    ADD CONSTRAINT uk_integrity_attempt_episode_signal UNIQUE (attempt_id, episode_key, signal_type);
