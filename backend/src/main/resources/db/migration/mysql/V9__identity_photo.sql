-- Identity photos move out of the attempt row into an encrypted, expiring store. The application
-- encrypts any legacy attempt.profile_photo values on startup and then clears the plaintext column.
CREATE TABLE identity_photo (
    attempt_id BIGINT       NOT NULL,
    key_id     VARCHAR(64)  NOT NULL,
    ciphertext LONGBLOB     NOT NULL,
    taken_at   DATETIME(6)  NOT NULL,
    expires_at DATETIME(6)  NOT NULL,
    created_at DATETIME(6)  NOT NULL,
    PRIMARY KEY (attempt_id),
    CONSTRAINT fk_identity_photo_attempt FOREIGN KEY (attempt_id) REFERENCES attempt (id) ON DELETE CASCADE
);
CREATE INDEX idx_identity_photo_expiry ON identity_photo (expires_at);
