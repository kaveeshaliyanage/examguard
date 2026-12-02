package com.examguard.repo;

import com.examguard.domain.PasswordResetToken;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.Optional;

public interface PasswordResetTokenRepository extends JpaRepository<PasswordResetToken, Long> {

    Optional<PasswordResetToken> findByTokenHash(String tokenHash);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select t from PasswordResetToken t where t.id = :id")
    Optional<PasswordResetToken> findByIdForUpdate(@Param("id") Long id);

    @Transactional
    @Modifying(flushAutomatically = true)
    @Query("""
            update PasswordResetToken t
            set t.usedAt = :now
            where t.id = :id and t.usedAt is null and t.expiresAt > :now
            """)
    int consume(@Param("id") Long id, @Param("now") Instant now);

    @Transactional
    @Modifying(flushAutomatically = true)
    @Query("""
            update PasswordResetToken t
            set t.usedAt = :now
            where t.user.id = :userId and t.usedAt is null
            """)
    int invalidateActiveForUser(@Param("userId") Long userId, @Param("now") Instant now);

    @Transactional
    @Modifying(flushAutomatically = true)
    @Query("delete from PasswordResetToken t where t.user.id = :userId")
    int deleteForUser(@Param("userId") Long userId);

    @Transactional
    @Modifying
    @Query("""
            delete from PasswordResetToken t
            where t.expiresAt < :cutoff or (t.usedAt is not null and t.usedAt < :cutoff)
            """)
    int deleteInactiveBefore(@Param("cutoff") Instant cutoff);
}
