package com.examguard.outbox;

import com.examguard.domain.OutboxEvent;

public interface OutboxHandler {

    String eventType();

    void handle(OutboxEvent event, String plaintext);

    // Acquire aggregate locks before the outbox row to match domain mutation lock order.
    default void lockForCompletion(OutboxEvent event) {
    }

    default void afterSend(OutboxEvent event) {
    }
}
