package com.examguard.privacy;

import com.examguard.domain.Attempt;
import com.examguard.repo.AttemptRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.List;

/**
 * Before V9 the photo was a plaintext data URL on the attempt row. On startup, encrypt each remaining
 * legacy value into {@code identity_photo} (keeping its original capture time, so retention still counts
 * from then) and clear the plaintext. Idempotent: a finished run finds nothing to do.
 */
@Component
@Order(10)
public class LegacyIdentityPhotoMigrator implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(LegacyIdentityPhotoMigrator.class);

    private final AttemptRepository attemptRepository;
    private final IdentityPhotoService photos;
    private final TransactionTemplate transactions;

    public LegacyIdentityPhotoMigrator(AttemptRepository attemptRepository, IdentityPhotoService photos,
                                       PlatformTransactionManager transactionManager) {
        this.attemptRepository = attemptRepository;
        this.photos = photos;
        this.transactions = new TransactionTemplate(transactionManager);
    }

    @Override
    public void run(ApplicationArguments args) {
        int migrated = 0;
        List<Long> ids = attemptRepository.findIdsWithLegacyPhoto();
        for (Long id : ids) {
            Boolean done = transactions.execute(status -> migrate(id));
            if (Boolean.TRUE.equals(done)) {
                migrated++;
            }
        }
        if (migrated > 0) {
            log.info("Encrypted {} legacy identity photo(s) and cleared their plaintext", migrated);
        }
    }

    private boolean migrate(Long attemptId) {
        Attempt attempt = attemptRepository.findById(attemptId).orElse(null);
        if (attempt == null || attempt.getProfilePhoto() == null) {
            return false;
        }
        Instant takenAt = attempt.getPhotoTakenAt() != null ? attempt.getPhotoTakenAt()
                : attempt.getPreflightCompletedAt() != null ? attempt.getPreflightCompletedAt()
                : attempt.getStartedAt();
        photos.store(attempt, attempt.getProfilePhoto(), takenAt);
        attempt.setProfilePhoto(null);
        attemptRepository.save(attempt);
        return true;
    }
}
