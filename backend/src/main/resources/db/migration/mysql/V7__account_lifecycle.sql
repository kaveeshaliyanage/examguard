ALTER TABLE app_user
    ADD COLUMN token_version       INT         NOT NULL DEFAULT 0,
    ADD COLUMN password_changed_at DATETIME(6) NULL,
    ADD COLUMN disabled_at         DATETIME(6) NULL,
    ADD COLUMN last_login_at       DATETIME(6) NULL,
    ADD COLUMN email_verified_at   DATETIME(6) NULL;

UPDATE app_user SET password_changed_at = created_at WHERE password_changed_at IS NULL;
ALTER TABLE app_user MODIFY COLUMN password_changed_at DATETIME(6) NOT NULL;

CREATE TABLE auth_session (
    id                BIGINT       NOT NULL AUTO_INCREMENT,
    jti               VARCHAR(64)  NOT NULL,
    token_type        VARCHAR(32)  NOT NULL,
    user_id           BIGINT       NULL,
    attempt_id        BIGINT       NULL,
    token_version     INT          NOT NULL,
    expires_at        DATETIME(6)  NOT NULL,
    revoked_at        DATETIME(6)  NULL,
    revocation_reason VARCHAR(64)  NULL,
    created_at        DATETIME(6)  NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_auth_session_jti (jti),
    KEY idx_auth_session_user (user_id, revoked_at, expires_at),
    KEY idx_auth_session_attempt (attempt_id),
    KEY idx_auth_session_expiry (expires_at),
    CONSTRAINT fk_auth_session_user FOREIGN KEY (user_id) REFERENCES app_user (id) ON DELETE CASCADE,
    CONSTRAINT fk_auth_session_attempt FOREIGN KEY (attempt_id) REFERENCES attempt (id) ON DELETE CASCADE,
    CONSTRAINT ck_auth_session_binding CHECK (
        (token_type IN ('STAFF', 'ACCOUNT') AND user_id IS NOT NULL AND attempt_id IS NULL)
        OR
        (token_type IN ('ATTEMPT', 'COLLECTOR') AND attempt_id IS NOT NULL)
    )
) ENGINE = InnoDB;

CREATE TABLE password_reset_token (
    id         BIGINT      NOT NULL AUTO_INCREMENT,
    user_id    BIGINT      NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    used_at    DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_password_reset_token_hash (token_hash),
    KEY idx_password_reset_user (user_id, created_at),
    KEY idx_password_reset_expiry (expires_at),
    CONSTRAINT fk_password_reset_user FOREIGN KEY (user_id) REFERENCES app_user (id) ON DELETE CASCADE
) ENGINE = InnoDB;

CREATE TABLE auth_throttle (
    id               BIGINT      NOT NULL AUTO_INCREMENT,
    action           VARCHAR(32) NOT NULL,
    bucket_key_hash  VARCHAR(64) NOT NULL,
    failure_count    INT         NOT NULL DEFAULT 0,
    window_started_at DATETIME(6) NOT NULL,
    blocked_until    DATETIME(6) NULL,
    last_failure_at  DATETIME(6) NOT NULL,
    updated_at       DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_auth_throttle_bucket (action, bucket_key_hash),
    KEY idx_auth_throttle_blocked (blocked_until),
    KEY idx_auth_throttle_updated (updated_at)
) ENGINE = InnoDB;
