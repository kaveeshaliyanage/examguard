package com.examguard.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.PrePersist;
import jakarta.persistence.Table;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

import java.time.Instant;

/**
 * The pre-exam identity photo, envelope-encrypted and kept apart from the attempt row so it is never
 * loaded with ordinary attempt reads. A row is deleted on request or when {@code expiresAt} passes.
 */
@Entity
@Table(name = "identity_photo")
@Getter
@Setter
@NoArgsConstructor
public class IdentityPhoto {

    @Id
    @Column(name = "attempt_id")
    private Long attemptId;

    @Column(name = "key_id", nullable = false, length = 64)
    private String keyId;

    @JdbcTypeCode(SqlTypes.LONGVARBINARY)
    @Column(name = "ciphertext", nullable = false)
    private byte[] ciphertext;

    @Column(name = "taken_at", nullable = false)
    private Instant takenAt;

    @Column(name = "expires_at", nullable = false)
    private Instant expiresAt;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @PrePersist
    void onCreate() {
        if (createdAt == null) {
            createdAt = Instant.now();
        }
    }
}
