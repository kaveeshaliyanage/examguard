package com.examguard.repo;

import com.examguard.domain.AuthThrottle;
import com.examguard.domain.AuthThrottleAction;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.Optional;

public interface AuthThrottleRepository extends JpaRepository<AuthThrottle, Long> {

    Optional<AuthThrottle> findByActionAndBucketKeyHash(AuthThrottleAction action, String bucketKeyHash);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select t from AuthThrottle t where t.action = :action and t.bucketKeyHash = :bucketKeyHash")
    Optional<AuthThrottle> findByActionAndBucketKeyHashForUpdate(
            @Param("action") AuthThrottleAction action,
            @Param("bucketKeyHash") String bucketKeyHash);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select t from AuthThrottle t where t.id = :id")
    Optional<AuthThrottle> findByIdForUpdate(@Param("id") Long id);

    @Transactional
    @Modifying
    @Query("delete from AuthThrottle t where t.updatedAt < :cutoff")
    int deleteInactiveBefore(@Param("cutoff") Instant cutoff);
}
