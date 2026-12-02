-- Each attempt keeps the duration it was joined with, so editing an exam never moves a running deadline.
ALTER TABLE attempt ADD COLUMN duration_minutes INT NULL;

UPDATE attempt a
JOIN exam e ON e.id = a.exam_id
SET a.duration_minutes = e.duration_minutes;

ALTER TABLE attempt MODIFY COLUMN duration_minutes INT NOT NULL;
