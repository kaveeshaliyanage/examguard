package com.examguard.security;

import com.examguard.domain.AuthThrottle;
import com.examguard.domain.AuthThrottleAction;
import com.examguard.repo.AuthThrottleRepository;
import com.examguard.security.AuthThrottleProperties.Policy;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HexFormat;
import java.util.List;

@Service
public class AuthThrottleWriter {

    private final AuthThrottleRepository repository;
    private final AuthThrottleProperties properties;

    public AuthThrottleWriter(AuthThrottleRepository repository, AuthThrottleProperties properties) {
        this.repository = repository;
        this.properties = properties;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void acquire(AuthThrottleAction action, List<String> buckets) {
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        Policy policy = properties.policy(action);
        for (String bucket : buckets) {
            String keyHash = hash(action, bucket);
            AuthThrottle throttle = repository
                    .findByActionAndBucketKeyHashForUpdate(action, keyHash)
                    .orElseGet(() -> create(action, keyHash, now));
            acquireBucket(throttle, policy, now);
        }
        repository.flush();
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void clear(AuthThrottleAction action, List<String> buckets) {
        for (String bucket : buckets) {
            repository.findByActionAndBucketKeyHashForUpdate(action, hash(action, bucket))
                    .ifPresent(repository::delete);
        }
        repository.flush();
    }

    private void acquireBucket(AuthThrottle throttle, Policy policy, Instant now) {
        Instant windowEnd = throttle.getWindowStartedAt().plus(policy.getWindow());
        if (!now.isBefore(windowEnd)) {
            throttle.setWindowStartedAt(now);
            throttle.setFailureCount(0);
            throttle.setBlockedUntil(null);
            windowEnd = now.plus(policy.getWindow());
        }
        if (throttle.getBlockedUntil() != null && now.isBefore(throttle.getBlockedUntil())) {
            throw new ThrottleExceededException(Duration.between(now, throttle.getBlockedUntil()));
        }
        if (throttle.getFailureCount() >= policy.getMaxEvents()) {
            throttle.setBlockedUntil(windowEnd);
            throw new ThrottleExceededException(Duration.between(now, windowEnd));
        }

        int count = Math.min(throttle.getFailureCount() + 1, policy.getMaxEvents());
        throttle.setFailureCount(count);
        throttle.setLastFailureAt(now);
        throttle.setUpdatedAt(now);
        if (count == policy.getMaxEvents()) {
            throttle.setBlockedUntil(windowEnd);
        }
    }

    private AuthThrottle create(AuthThrottleAction action, String keyHash, Instant now) {
        AuthThrottle throttle = new AuthThrottle();
        throttle.setAction(action);
        throttle.setBucketKeyHash(keyHash);
        throttle.setWindowStartedAt(now);
        throttle.setLastFailureAt(now);
        throttle.setUpdatedAt(now);
        return repository.saveAndFlush(throttle);
    }

    private static String hash(AuthThrottleAction action, String bucket) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(
                    (action.name() + "\u0000" + bucket).getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is unavailable", ex);
        }
    }
}
