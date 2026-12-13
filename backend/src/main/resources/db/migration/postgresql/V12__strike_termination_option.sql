-- Per-exam choice to record focus-loss strikes without ending the attempt (research and
-- practice exams). Existing exams and attempts keep the current behaviour: terminate at the limit.
ALTER TABLE exam ADD COLUMN terminate_on_strikes BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE attempt ADD COLUMN terminate_on_strikes BOOLEAN NOT NULL DEFAULT TRUE;
