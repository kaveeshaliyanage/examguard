package com.examguard.privacy;

import com.examguard.service.AuditService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.List;
import java.util.Map;

/** Deletes identity photos once their retention period has passed and records each sweep in the audit log. */
@Component
public class IdentityPhotoRetentionJob {

    private static final Logger log = LoggerFactory.getLogger(IdentityPhotoRetentionJob.class);
    private static final int BATCH_SIZE = 200;
    private static final int MAX_BATCHES = 50;

    private final IdentityPhotoService photos;
    private final AuditService auditService;
    private final boolean enabled;

    public IdentityPhotoRetentionJob(IdentityPhotoService photos, AuditService auditService,
                                     @Value("${app.privacy.photo-purge-enabled:true}") boolean enabled) {
        this.photos = photos;
        this.auditService = auditService;
        this.enabled = enabled;
    }

    @Scheduled(fixedDelayString = "${app.privacy.photo-purge-interval-ms:3600000}",
            initialDelayString = "${app.privacy.photo-purge-initial-delay-ms:60000}")
    public void scheduledPurge() {
        if (enabled) {
            purge(Instant.now());
        }
    }

    /** Runs batches until nothing is due; returns how many photos were deleted. */
    public int purge(Instant now) {
        int total = 0;
        for (int batch = 0; batch < MAX_BATCHES; batch++) {
            List<Long> purged = photos.purgeExpired(now, BATCH_SIZE);
            total += purged.size();
            if (purged.size() < BATCH_SIZE) {
                break;
            }
        }
        if (total > 0) {
            auditService.record(null, null, "IDENTITY_PHOTOS_EXPIRED", "IDENTITY_PHOTO", null,
                    Map.of("deleted", total, "retentionDays", photos.retention().toDays()));
            log.info("Deleted {} identity photo(s) past the {}-day retention period", total,
                    photos.retention().toDays());
        }
        return total;
    }
}
