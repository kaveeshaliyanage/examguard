package com.examguard.security;

import com.examguard.domain.AuthThrottleAction;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

@Service
public class AuthThrottleService {

    private static final int MAX_INSERT_RETRIES = 5;

    private final AuthThrottleWriter writer;
    private final AuthThrottleProperties properties;

    public AuthThrottleService(AuthThrottleWriter writer, AuthThrottleProperties properties) {
        this.writer = writer;
        this.properties = properties;
        Duration longestWindow = Arrays.stream(AuthThrottleAction.values())
                .map(properties::policy)
                .map(AuthThrottleProperties.Policy::getWindow)
                .max(Duration::compareTo)
                .orElseThrow();
        if (properties.getCleanupRetention().compareTo(longestWindow) < 0) {
            throw new IllegalStateException("Throttle cleanup retention must cover the longest throttle window");
        }
    }

    public void acquireCredentials(AuthThrottleAction action, String client, String identifier) {
        acquire(action, ipKey(client), emailKey(identifier));
    }

    public void clearCredentials(AuthThrottleAction action, String client, String identifier) {
        clear(action, ipKey(client), emailKey(identifier));
    }

    public void acquire(AuthThrottleAction action, String... buckets) {
        List<String> keys = List.copyOf(Arrays.asList(buckets));
        for (int attempt = 0; ; attempt++) {
            try {
                writer.acquire(action, keys);
                return;
            } catch (DataIntegrityViolationException ex) {
                // Another replica may have inserted the same unique bucket after our first read.
                if (attempt >= MAX_INSERT_RETRIES - 1) {
                    throw ex;
                }
            }
        }
    }

    public void clear(AuthThrottleAction action, String... buckets) {
        writer.clear(action, List.copyOf(Arrays.asList(buckets)));
    }

    private static String ipKey(String client) {
        return "ip|" + client;
    }

    private static String emailKey(String email) {
        return "email|" + email.trim().toLowerCase(Locale.ROOT);
    }
}
