-- Identity photos move out of the attempt row into an encrypted, expiring store. The application
-- encrypts any legacy attempt.profile_photo values on startup and then clears the plaintext column.
CREATE TABLE identity_photo (
    attempt_id BIGINT                      NOT NULL,
    key_id     VARCHAR(64)                 NOT NULL,
    ciphertext BYTEA                       NOT NULL,
    taken_at   TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    expires_at TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    CONSTRAINT pk_identity_photo PRIMARY KEY (attempt_id),
    CONSTRAINT fk_identity_photo_attempt FOREIGN KEY (attempt_id) REFERENCES attempt (id) ON DELETE CASCADE
);
CREATE INDEX idx_identity_photo_expiry ON identity_photo (expires_at);
