package com.examguard.privacy;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;

import java.util.List;

/**
 * After {@code OUTBOX_KEY_ID} changes, re-encrypts every stored identity photo under the new active key
 * using the retired key from {@code OUTBOX_RETIRED_KEYS}. Once the log reports none left on the old key,
 * the retired key can be removed. Idempotent; runs after the legacy plaintext migration.
 */
@Component
@Order(20)
public class IdentityPhotoKeyRotator implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(IdentityPhotoKeyRotator.class);

    private final IdentityPhotoService photos;

    public IdentityPhotoKeyRotator(IdentityPhotoService photos) {
        this.photos = photos;
    }

    @Override
    public void run(ApplicationArguments args) {
        List<Long> stale = photos.attemptIdsNotUnderActiveKey();
        if (stale.isEmpty()) {
            return;
        }
        int rotated = 0;
        for (Long attemptId : stale) {
            if (photos.reencrypt(attemptId)) {
                rotated++;
            }
        }
        log.info("Re-encrypted {} of {} identity photo(s) under the active key", rotated, stale.size());
    }
}
