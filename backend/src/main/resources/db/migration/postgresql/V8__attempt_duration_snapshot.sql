-- Each attempt keeps the duration it was joined with, so editing an exam never moves a running deadline.
ALTER TABLE attempt ADD COLUMN duration_minutes INTEGER NULL;

UPDATE attempt a
SET duration_minutes = e.duration_minutes
FROM exam e
WHERE e.id = a.exam_id;

ALTER TABLE attempt ALTER COLUMN duration_minutes SET NOT NULL;
