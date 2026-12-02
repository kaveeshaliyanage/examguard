-- Expired attempts, including late manual submissions, are auto-submitted at their exact deadline.
UPDATE attempt a
JOIN exam e ON e.id = a.exam_id
SET a.status = 'SUBMITTED',
    a.auto_submitted = b'1',
    a.submitted_at = DATE_ADD(
        COALESCE(a.active_started_at, a.started_at),
        INTERVAL e.duration_minutes MINUTE
    ),
    a.late_submission = b'0'
WHERE a.status = 'EXPIRED'
   OR (a.status = 'SUBMITTED'
       AND (a.late_submission = b'1'
            OR a.submitted_at >= DATE_ADD(
                COALESCE(a.active_started_at, a.started_at),
                INTERVAL e.duration_minutes MINUTE
            )));

-- Keep focus loss and focus return for the same episode while deduplicating retries.
ALTER TABLE integrity_event
    DROP INDEX uk_integrity_attempt_episode,
    ADD UNIQUE KEY uk_integrity_attempt_episode_signal (attempt_id, episode_key, signal_type);
