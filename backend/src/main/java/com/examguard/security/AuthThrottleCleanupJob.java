package com.examguard.security;

import com.examguard.repo.AuthThrottleRepository;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Instant;

@Component
public class AuthThrottleCleanupJob {

    private final AuthThrottleRepository repository;
    private final AuthThrottleProperties properties;

    public AuthThrottleCleanupJob(AuthThrottleRepository repository, AuthThrottleProperties properties) {
        this.repository = repository;
        this.properties = properties;
    }

    @Scheduled(fixedDelayString = "${app.security.throttle.cleanup-interval-ms:3600000}",
            initialDelayString = "${app.security.throttle.cleanup-interval-ms:3600000}")
    public void deleteInactiveBuckets() {
        Instant cutoff = Instant.now().minus(properties.getCleanupRetention());
        repository.deleteInactiveBefore(cutoff);
    }
}
