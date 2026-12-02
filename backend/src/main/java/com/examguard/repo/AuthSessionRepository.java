package com.examguard.repo;

import com.examguard.domain.AuthSession;
import com.examguard.domain.SessionRevocationReason;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.EntityGraph;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

public interface AuthSessionRepository extends JpaRepository<AuthSession, Long> {

    @EntityGraph(attributePaths = {"user", "attempt", "attempt.studentUser"})
    Optional<AuthSession> findByJti(String jti);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select s from AuthSession s where s.id = :id")
    Optional<AuthSession> findByIdForUpdate(@Param("id") Long id);

    List<AuthSession> findByUserIdAndRevokedAtIsNullOrderByCreatedAtDescIdDesc(Long userId);

    List<AuthSession> findByAttemptIdAndRevokedAtIsNullOrderByCreatedAtDescIdDesc(Long attemptId);

    @Transactional
    @Modifying
    @Query("""
            update AuthSession s
            set s.revokedAt = :now,
                s.revocationReason = :reason
            where s.jti = :jti and s.revokedAt is null
            """)
    int revokeByJti(@Param("jti") String jti,
                    @Param("now") Instant now,
                    @Param("reason") SessionRevocationReason reason);

    @Transactional
    @Modifying(flushAutomatically = true)
    @Query("""
            update AuthSession s
            set s.revokedAt = :now,
                s.revocationReason = :reason
            where s.user.id = :userId and s.revokedAt is null
            """)
    int revokeActiveForUser(@Param("userId") Long userId,
                            @Param("now") Instant now,
                            @Param("reason") SessionRevocationReason reason);

    @Transactional
    @Modifying(flushAutomatically = true, clearAutomatically = true)
    @Query("""
            update AuthSession s
            set s.revokedAt = :now,
                s.revocationReason = :reason
            where s.attempt.id = :attemptId and s.revokedAt is null
            """)
    int revokeActiveForAttempt(@Param("attemptId") Long attemptId,
                               @Param("now") Instant now,
                               @Param("reason") SessionRevocationReason reason);

    @Transactional
    @Modifying
    @Query("delete from AuthSession s where s.expiresAt < :cutoff")
    int deleteExpiredBefore(@Param("cutoff") Instant cutoff);
}
