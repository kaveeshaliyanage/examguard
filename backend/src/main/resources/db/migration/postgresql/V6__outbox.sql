CREATE TABLE outbox_event (
    id                  BIGSERIAL    PRIMARY KEY,
    aggregate_type      VARCHAR(64)  NOT NULL,
    aggregate_id        BIGINT       NOT NULL,
    event_type          VARCHAR(64)  NOT NULL,
    idempotency_key     VARCHAR(64)  NOT NULL,
    recipient           VARCHAR(320) NULL,
    payload_ciphertext  BYTEA        NULL,
    key_id              VARCHAR(64)  NULL,
    status              VARCHAR(32)  NOT NULL,
    attempt_count       INTEGER      NOT NULL DEFAULT 0,
    next_attempt_at     TIMESTAMP(6) WITH TIME ZONE NULL,
    last_attempt_at     TIMESTAMP(6) WITH TIME ZONE NULL,
    completed_at        TIMESTAMP(6) WITH TIME ZONE NULL,
    claimed_by          VARCHAR(64)  NULL,
    error_code          VARCHAR(64)  NULL,
    created_at          TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    updated_at          TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    CONSTRAINT uk_outbox_idempotency UNIQUE (idempotency_key)
);

CREATE INDEX idx_outbox_status_next ON outbox_event (status, next_attempt_at);
CREATE INDEX idx_outbox_aggregate
    ON outbox_event (aggregate_type, aggregate_id, event_type, created_at);
