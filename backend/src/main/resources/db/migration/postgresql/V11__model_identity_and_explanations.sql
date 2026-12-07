-- Record which verified learned-model bundle served an analysis run (null when rules scored it)
-- and keep each finding's exact learned-model explanation (null for rule-scored findings).
ALTER TABLE analysis_run ADD COLUMN model_bundle_sha256 VARCHAR(64) NULL;
ALTER TABLE finding ADD COLUMN explanation_json TEXT NULL;
