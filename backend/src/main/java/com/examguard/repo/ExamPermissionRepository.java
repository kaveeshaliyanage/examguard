package com.examguard.repo;

import com.examguard.domain.AttemptStatus;
import com.examguard.domain.ExamPermission;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.PermissionLevel;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface ExamPermissionRepository extends JpaRepository<ExamPermission, Long> {

    boolean existsByExamIdAndUserId(Long examId, Long userId);

    Optional<ExamPermission> findByExamIdAndUserId(Long examId, Long userId);

    List<ExamPermission> findByExamIdOrderByUserDisplayNameAsc(Long examId);

    boolean existsByExamIdAndUserIdAndLevel(Long examId, Long userId, PermissionLevel level);

    long countByExamIdAndLevel(Long examId, PermissionLevel level);

    @Query("""
            select count(p) from ExamPermission p
            where p.user.id = :userId and p.level = :level
              and (p.exam.status = :openStatus
                   or exists (select a.id from Attempt a
                              where a.exam.id = p.exam.id and a.status = :inProgressStatus))
            """)
    long countActiveOwnership(@Param("userId") Long userId,
                              @Param("level") PermissionLevel level,
                              @Param("openStatus") ExamStatus openStatus,
                              @Param("inProgressStatus") AttemptStatus inProgressStatus);
}
