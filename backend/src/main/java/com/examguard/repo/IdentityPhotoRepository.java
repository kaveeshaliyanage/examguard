package com.examguard.repo;

import com.examguard.domain.IdentityPhoto;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.Instant;
import java.util.Collection;
import java.util.List;

public interface IdentityPhotoRepository extends JpaRepository<IdentityPhoto, Long> {

    @Query("select p.attemptId from IdentityPhoto p where p.attemptId in :attemptIds")
    List<Long> findStoredAttemptIds(@Param("attemptIds") Collection<Long> attemptIds);

    @Query("select p.attemptId from IdentityPhoto p where p.expiresAt <= :now order by p.expiresAt")
    List<Long> findExpiredAttemptIds(@Param("now") Instant now, org.springframework.data.domain.Pageable page);

    @Modifying(flushAutomatically = true, clearAutomatically = true)
    @Query("delete from IdentityPhoto p where p.attemptId in :attemptIds")
    int deleteByAttemptIds(@Param("attemptIds") Collection<Long> attemptIds);

    @Query("""
            select p.attemptId from IdentityPhoto p
            where p.attemptId in (select a.id from Attempt a where a.exam.id = :examId)
            """)
    List<Long> findAttemptIdsForExam(@Param("examId") Long examId);

    @Query("select p.attemptId from IdentityPhoto p where p.keyId <> :activeKeyId")
    List<Long> findAttemptIdsNotUnderKey(@Param("activeKeyId") String activeKeyId);
}
