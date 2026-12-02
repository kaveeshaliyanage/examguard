package com.examguard.security;

import com.examguard.domain.AuthThrottleAction;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import lombok.Getter;
import lombok.Setter;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;
import org.springframework.validation.annotation.Validated;

import java.time.Duration;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;

@Component
@ConfigurationProperties(prefix = "app.security.throttle")
@Validated
@Getter
@Setter
public class AuthThrottleProperties {

    @NotNull
    private List<String> trustedProxies = List.of("127.0.0.1", "::1");

    @NotNull
    private Duration cleanupRetention = Duration.ofDays(7);

    @Min(1000)
    private long cleanupIntervalMs = 3_600_000L;

    @Valid
    private Map<AuthThrottleAction, Policy> policies = defaults();

    public Policy policy(AuthThrottleAction action) {
        return policies.get(action);
    }

    private static Map<AuthThrottleAction, Policy> defaults() {
        Map<AuthThrottleAction, Policy> policies = new EnumMap<>(AuthThrottleAction.class);
        policies.put(AuthThrottleAction.STAFF_LOGIN, new Policy(5, Duration.ofMinutes(5)));
        policies.put(AuthThrottleAction.STUDENT_LOGIN, new Policy(5, Duration.ofMinutes(5)));
        policies.put(AuthThrottleAction.REGISTRATION, new Policy(10, Duration.ofHours(1)));
        policies.put(AuthThrottleAction.PIN_JOIN, new Policy(5, Duration.ofMinutes(10)));
        policies.put(AuthThrottleAction.PASSWORD_RESET, new Policy(5, Duration.ofMinutes(15)));
        policies.put(AuthThrottleAction.ADMIN_ACTION, new Policy(60, Duration.ofMinutes(5)));
        return policies;
    }

    @Getter
    @Setter
    public static class Policy {
        @Min(1)
        private int maxEvents;
        @NotNull
        private Duration window;

        public Policy() {
            this(5, Duration.ofMinutes(5));
        }

        public Policy(int maxEvents, Duration window) {
            this.maxEvents = maxEvents;
            this.window = window;
        }
    }
}
