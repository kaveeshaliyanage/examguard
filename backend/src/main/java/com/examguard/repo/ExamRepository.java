package com.examguard.repo;

import com.examguard.domain.Exam;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface ExamRepository extends JpaRepository<Exam, Long> {

    Optional<Exam> findByCodeIgnoreCase(String code);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select e from Exam e where e.id = :id")
    Optional<Exam> findByIdForUpdate(@Param("id") Long id);

    List<Exam> findAllByOrderByCreatedAtDesc();

    @Query("""
            select p.exam from ExamPermission p
            where p.user.id = :userId
            order by p.exam.createdAt desc
            """)
    List<Exam> findAllForUser(@Param("userId") Long userId);
}
