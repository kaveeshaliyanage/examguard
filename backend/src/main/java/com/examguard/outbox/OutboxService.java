package com.examguard.outbox;

import com.examguard.crypto.EnvelopeCryptoService;
import com.examguard.domain.OutboxEvent;
import com.examguard.repo.OutboxEventRepository;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;

@Service
public class OutboxService {

    private static final List<OutboxStatus> RETRYABLE = List.of(OutboxStatus.PENDING, OutboxStatus.FAILED);

    private final OutboxEventRepository repository;
    private final EnvelopeCryptoService crypto;
    private final String ownerId;
    private final int batchSize;
    private final int maxAttempts;
    private final long leaseMs;
    private final long retryBaseMs;
    private final long retryMaxMs;

    public OutboxService(
            OutboxEventRepository repository,
            EnvelopeCryptoService crypto,
            @Value("${app.outbox.batch-size:20}") int batchSize,
            @Value("${app.outbox.max-attempts:8}") int maxAttempts,
            @Value("${app.outbox.lease-ms:120000}") long leaseMs,
            @Value("${app.outbox.retry-base-ms:5000}") long retryBaseMs,
            @Value("${app.outbox.retry-max-ms:3600000}") long retryMaxMs) {
        if (batchSize < 1 || maxAttempts < 1 || leaseMs < 1000 || retryBaseMs < 1 || retryMaxMs < retryBaseMs) {
            throw new IllegalStateException("Invalid outbox worker limits");
        }
        this.repository = repository;
        this.crypto = crypto;
        this.ownerId = java.util.UUID.randomUUID().toString();
        this.batchSize = batchSize;
        this.maxAttempts = maxAttempts;
        this.leaseMs = leaseMs;
        this.retryBaseMs = retryBaseMs;
        this.retryMaxMs = retryMaxMs;
    }

    @Transactional
    public OutboxEvent enqueue(String aggregateType, Long aggregateId, String eventType,
                               String logicalIdempotencyKey, String recipient, String plaintext) {
        String fingerprint = fingerprint(logicalIdempotencyKey);
        return repository.findByIdempotencyKey(fingerprint).orElseGet(() -> {
            EnvelopeCryptoService.EncryptedPayload encrypted = crypto.encrypt(plaintext);
            Instant now = now();
            OutboxEvent event = new OutboxEvent();
            event.setAggregateType(aggregateType);
            event.setAggregateId(aggregateId);
            event.setEventType(eventType);
            event.setIdempotencyKey(fingerprint);
            event.setRecipient(recipient);
            event.setPayloadCiphertext(encrypted.ciphertext());
            event.setKeyId(encrypted.keyId());
            event.setStatus(OutboxStatus.PENDING);
            event.setNextAttemptAt(now);
            event.setCreatedAt(now);
            event.setUpdatedAt(now);
            return repository.save(event);
        });
    }

    @Transactional
    public void supersedePending(String aggregateType, Long aggregateId, String eventType) {
        repository.supersedePending(aggregateType, aggregateId, eventType, RETRYABLE,
                OutboxStatus.DEAD_LETTER, "SUPERSEDED", now());
    }

    @Transactional
    public List<OutboxEvent> claimDue(Instant now) {
        List<Long> ids = repository.findDueIds(RETRYABLE, now,
                PageRequest.of(0, batchSize));
        List<OutboxEvent> claimed = new ArrayList<>(ids.size());
        Instant leaseUntil = now.plusMillis(leaseMs);
        for (Long id : ids) {
            int updated = repository.claim(id, RETRYABLE, OutboxStatus.PENDING, now, leaseUntil, ownerId);
            if (updated == 1) {
                repository.findById(id).ifPresent(claimed::add);
            }
        }
        return claimed;
    }

    @Transactional
    public boolean markSent(OutboxEvent claimed) {
        OutboxEvent event = repository.findByIdForUpdate(claimed.getId()).orElse(null);
        if (!ownsClaim(event, claimed)) {
            return false;
        }
        Instant now = now();
        event.setStatus(OutboxStatus.SENT);
        event.setPayloadCiphertext(null);
        event.setKeyId(null);
        event.setNextAttemptAt(null);
        event.setCompletedAt(now);
        event.setClaimedBy(null);
        event.setErrorCode(null);
        event.setUpdatedAt(now);
        repository.save(event);
        return true;
    }

    @Transactional
    public boolean markFailed(OutboxEvent claimed, String errorCode) {
        OutboxEvent event = repository.findByIdForUpdate(claimed.getId()).orElse(null);
        if (!ownsClaim(event, claimed)) {
            return false;
        }
        Instant now = now();
        event.setLastAttemptAt(now);
        event.setClaimedBy(null);
        event.setErrorCode(safeErrorCode(errorCode));
        event.setUpdatedAt(now);
        if (event.getAttemptCount() >= maxAttempts) {
            event.setStatus(OutboxStatus.DEAD_LETTER);
            event.setPayloadCiphertext(null);
            event.setKeyId(null);
            event.setNextAttemptAt(null);
            event.setCompletedAt(now);
        } else {
            event.setStatus(OutboxStatus.FAILED);
            event.setNextAttemptAt(now.plusMillis(backoffMs(event.getAttemptCount())));
        }
        repository.save(event);
        return true;
    }

    @Transactional
    public OutboxEvent retry(Long id) {
        OutboxEvent event = repository.findByIdForUpdate(id)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Delivery not found"));
        if (event.getStatus() != OutboxStatus.FAILED || event.getPayloadCiphertext() == null) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "Only failed deliveries with retained encrypted payloads can be retried");
        }
        Instant now = now();
        event.setStatus(OutboxStatus.PENDING);
        event.setAttemptCount(0);
        event.setNextAttemptAt(now);
        event.setLastAttemptAt(null);
        event.setCompletedAt(null);
        event.setClaimedBy(null);
        event.setErrorCode(null);
        event.setUpdatedAt(now);
        return repository.save(event);
    }

    @Transactional(readOnly = true)
    public List<OutboxEvent> deliveries(String aggregateType, Long aggregateId, String eventType) {
        return repository.findByAggregateTypeAndAggregateIdAndEventTypeOrderByCreatedAtDescIdDesc(
                aggregateType, aggregateId, eventType);
    }

    private static boolean ownsClaim(OutboxEvent current, OutboxEvent claimed) {
        return current != null
                && current.getStatus() == OutboxStatus.PENDING
                && claimed.getClaimedBy() != null
                && claimed.getClaimedBy().equals(current.getClaimedBy())
                && claimed.getNextAttemptAt() != null
                && claimed.getNextAttemptAt().equals(current.getNextAttemptAt());
    }

    private long backoffMs(int attempts) {
        long delay = retryBaseMs;
        for (int i = 1; i < Math.max(1, attempts); i++) {
            if (delay >= retryMaxMs / 2) {
                return retryMaxMs;
            }
            delay *= 2;
        }
        return Math.min(delay, retryMaxMs);
    }

    private static String safeErrorCode(String code) {
        if (code == null) {
            return "HANDLER_ERROR";
        }
        String normalized = code.trim().toUpperCase(Locale.ROOT);
        if (!normalized.matches("[A-Z0-9_]{1,64}")) {
            return "HANDLER_ERROR";
        }
        return normalized;
    }

    private static String fingerprint(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is unavailable", ex);
        }
    }

    private static Instant now() {
        return Instant.now().truncatedTo(ChronoUnit.MICROS);
    }
}
