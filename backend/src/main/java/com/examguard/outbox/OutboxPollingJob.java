package com.examguard.outbox;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Instant;

@Component
@ConditionalOnProperty(name = "app.outbox.worker-enabled", havingValue = "true", matchIfMissing = true)
public class OutboxPollingJob {

    private final OutboxDispatcher dispatcher;

    public OutboxPollingJob(OutboxDispatcher dispatcher) {
        this.dispatcher = dispatcher;
    }

    @Scheduled(fixedDelayString = "${app.outbox.poll-interval-ms:2000}",
            initialDelayString = "${app.outbox.poll-interval-ms:2000}")
    public void deliverDueEvents() {
        dispatcher.dispatchDue(Instant.now());
    }
}
