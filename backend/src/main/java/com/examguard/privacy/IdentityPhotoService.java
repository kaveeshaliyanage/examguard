package com.examguard.privacy;

import com.examguard.crypto.EnvelopeCryptoService;
import com.examguard.crypto.EnvelopeCryptoService.EncryptedPayload;
import com.examguard.domain.Attempt;
import com.examguard.domain.IdentityPhoto;
import com.examguard.repo.IdentityPhotoRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import java.util.Set;

/**
 * Stores pre-exam identity photos encrypted at rest and enforces their retention period. Plaintext
 * exists only in memory while a photo is written or shown to authorised staff.
 */
@Service
public class IdentityPhotoService {

    static final String PURPOSE = "identity-photo";
    private static final Logger log = LoggerFactory.getLogger(IdentityPhotoService.class);

    private final IdentityPhotoRepository repository;
    private final EnvelopeCryptoService crypto;
    private final Duration retention;

    public IdentityPhotoService(IdentityPhotoRepository repository, EnvelopeCryptoService crypto,
                                @Value("${app.privacy.photo-retention-days:90}") int retentionDays) {
        if (retentionDays < 1 || retentionDays > 365) {
            throw new IllegalStateException("app.privacy.photo-retention-days must be between 1 and 365");
        }
        this.repository = repository;
        this.crypto = crypto;
        this.retention = Duration.ofDays(retentionDays);
    }

    public Duration retention() {
        return retention;
    }

    /** Encrypts and stores the photo, replacing any earlier one for the attempt. */
    @Transactional
    public IdentityPhoto store(Attempt attempt, String dataUrl, Instant takenAt) {
        EncryptedPayload encrypted = crypto.encrypt(dataUrl, PURPOSE);
        IdentityPhoto photo = repository.findById(attempt.getId()).orElseGet(IdentityPhoto::new);
        photo.setAttemptId(attempt.getId());
        photo.setKeyId(encrypted.keyId());
        photo.setCiphertext(encrypted.ciphertext());
        photo.setTakenAt(takenAt);
        photo.setExpiresAt(takenAt.plus(retention).truncatedTo(ChronoUnit.MICROS));
        return repository.save(photo);
    }

    /** The decrypted photo, or empty when none is stored, it has expired, or its key is no longer active. */
    @Transactional(readOnly = true)
    public Optional<StoredPhoto> read(Long attemptId, Instant now) {
        return repository.findById(attemptId)
                .filter(photo -> photo.getExpiresAt().isAfter(now))
                .flatMap(photo -> {
                    try {
                        String dataUrl = crypto.decrypt(
                                new EncryptedPayload(photo.getKeyId(), photo.getCiphertext()), PURPOSE);
                        return Optional.of(new StoredPhoto(dataUrl, photo.getTakenAt(), photo.getExpiresAt()));
                    } catch (IllegalStateException ex) {
                        // A rotated master key or damaged row: report it without logging any content.
                        log.warn("Identity photo for attempt {} could not be decrypted (key {})",
                                attemptId, photo.getKeyId());
                        return Optional.empty();
                    }
                });
    }

    /**
     * Re-encrypts one photo under the active key after a key rotation. Returns false when the photo is
     * already current, gone, or cannot be opened with any configured key (left for the retention sweep).
     */
    @Transactional
    public boolean reencrypt(Long attemptId) {
        IdentityPhoto photo = repository.findById(attemptId).orElse(null);
        if (photo == null || photo.getKeyId().equals(crypto.activeKeyId())) {
            return false;
        }
        String dataUrl;
        try {
            dataUrl = crypto.decrypt(new EncryptedPayload(photo.getKeyId(), photo.getCiphertext()), PURPOSE);
        } catch (IllegalStateException ex) {
            log.warn("Identity photo for attempt {} uses key {} which is not in the keyring", attemptId,
                    photo.getKeyId());
            return false;
        }
        EncryptedPayload encrypted = crypto.encrypt(dataUrl, PURPOSE);
        photo.setKeyId(encrypted.keyId());
        photo.setCiphertext(encrypted.ciphertext());
        repository.save(photo);
        return true;
    }

    @Transactional(readOnly = true)
    public List<Long> attemptIdsNotUnderActiveKey() {
        return repository.findAttemptIdsNotUnderKey(crypto.activeKeyId());
    }

    @Transactional(readOnly = true)
    public Set<Long> storedFor(Collection<Long> attemptIds) {
        return attemptIds.isEmpty() ? Set.of() : Set.copyOf(repository.findStoredAttemptIds(attemptIds));
    }

    @Transactional(readOnly = true)
    public List<Long> attemptIdsForExam(Long examId) {
        return repository.findAttemptIdsForExam(examId);
    }

    @Transactional
    public int delete(Collection<Long> attemptIds) {
        return attemptIds.isEmpty() ? 0 : repository.deleteByAttemptIds(attemptIds);
    }

    /** Deletes up to {@code batchSize} expired photos and returns the attempt IDs that were purged. */
    @Transactional
    public List<Long> purgeExpired(Instant now, int batchSize) {
        List<Long> expired = repository.findExpiredAttemptIds(now, PageRequest.of(0, batchSize));
        if (!expired.isEmpty()) {
            repository.deleteByAttemptIds(expired);
        }
        return expired;
    }

    public record StoredPhoto(String dataUrl, Instant takenAt, Instant expiresAt) {
    }
}
