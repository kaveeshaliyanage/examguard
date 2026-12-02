package com.examguard.repo;

import com.examguard.domain.OutboxEvent;
import com.examguard.outbox.OutboxStatus;
import jakarta.persistence.LockModeType;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;

public interface OutboxEventRepository extends JpaRepository<OutboxEvent, Long> {

    Optional<OutboxEvent> findByIdempotencyKey(String idempotencyKey);

    @Query("""
            select e.id from OutboxEvent e
            where e.status in :statuses and e.nextAttemptAt <= :now
            order by e.nextAttemptAt asc, e.id asc
            """)
    List<Long> findDueIds(@Param("statuses") Collection<OutboxStatus> statuses,
                          @Param("now") Instant now,
                          Pageable pageable);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select e from OutboxEvent e where e.id = :id")
    Optional<OutboxEvent> findByIdForUpdate(@Param("id") Long id);

    @Modifying(flushAutomatically = true, clearAutomatically = true)
    @Query("""
            update OutboxEvent e
            set e.status = :pending,
                e.attemptCount = e.attemptCount + 1,
                e.nextAttemptAt = :leaseUntil,
                e.lastAttemptAt = :now,
                e.claimedBy = :owner,
                e.updatedAt = :now
            where e.id = :id and e.status in :retryable and e.nextAttemptAt <= :now
            """)
    int claim(@Param("id") Long id,
              @Param("retryable") Collection<OutboxStatus> retryable,
              @Param("pending") OutboxStatus pending,
              @Param("now") Instant now,
              @Param("leaseUntil") Instant leaseUntil,
              @Param("owner") String owner);

    @Modifying(flushAutomatically = true, clearAutomatically = true)
    @Query("""
            update OutboxEvent e
            set e.status = :terminal,
                e.payloadCiphertext = null,
                e.keyId = null,
                e.nextAttemptAt = null,
                e.completedAt = :now,
                e.claimedBy = null,
                e.errorCode = :errorCode,
                e.updatedAt = :now
            where e.aggregateType = :aggregateType
              and e.aggregateId = :aggregateId
              and e.eventType = :eventType
              and e.status in :retryable
            """)
    int supersedePending(@Param("aggregateType") String aggregateType,
                         @Param("aggregateId") Long aggregateId,
                         @Param("eventType") String eventType,
                         @Param("retryable") Collection<OutboxStatus> retryable,
                         @Param("terminal") OutboxStatus terminal,
                         @Param("errorCode") String errorCode,
                         @Param("now") Instant now);

    List<OutboxEvent> findByAggregateTypeAndAggregateIdAndEventTypeOrderByCreatedAtDescIdDesc(
            String aggregateType, Long aggregateId, String eventType);

    List<OutboxEvent> findByAggregateTypeAndAggregateIdAndEventTypeAndCreatedAtGreaterThanEqualOrderByCreatedAtAscIdAsc(
            String aggregateType, Long aggregateId, String eventType, Instant createdAt);
}
