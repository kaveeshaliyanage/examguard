package com.examguard.outbox;

import com.examguard.crypto.EnvelopeCryptoService;
import com.examguard.domain.OutboxEvent;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.time.Instant;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Service
public class OutboxDispatcher {

    private static final Logger log = LoggerFactory.getLogger(OutboxDispatcher.class);

    private final OutboxService outboxService;
    private final OutboxCompletionService completionService;
    private final EnvelopeCryptoService crypto;
    private final Map<String, OutboxHandler> handlers;

    public OutboxDispatcher(OutboxService outboxService, OutboxCompletionService completionService,
                            EnvelopeCryptoService crypto, List<OutboxHandler> handlers) {
        this.outboxService = outboxService;
        this.completionService = completionService;
        this.crypto = crypto;
        this.handlers = new HashMap<>();
        for (OutboxHandler handler : handlers) {
            OutboxHandler previous = this.handlers.put(handler.eventType(), handler);
            if (previous != null) {
                throw new IllegalStateException("Duplicate outbox handler for " + handler.eventType());
            }
        }
    }

    public int dispatchDue(Instant now) {
        List<OutboxEvent> events = outboxService.claimDue(now);
        for (OutboxEvent event : events) {
            dispatch(event);
        }
        return events.size();
    }

    private void dispatch(OutboxEvent event) {
        OutboxHandler handler = handlers.get(event.getEventType());
        if (handler == null) {
            fail(event, "UNSUPPORTED_EVENT");
            return;
        }
        try {
            if (event.getPayloadCiphertext() == null || event.getKeyId() == null) {
                throw new IllegalStateException("Missing encrypted payload");
            }
            String plaintext = crypto.decrypt(new EnvelopeCryptoService.EncryptedPayload(
                    event.getKeyId(), event.getPayloadCiphertext()));
            handler.handle(event, plaintext);
        } catch (OutboxDeliveryException ex) {
            fail(event, ex.getCode());
            return;
        } catch (Exception ex) {
            fail(event, "DECRYPT_OR_HANDLER_ERROR");
            return;
        }

        try {
            if (!completionService.complete(event, handler)) {
                log.warn("Outbox event {} was superseded or finalized by a newer claim", event.getId());
            }
        } catch (RuntimeException ex) {
            log.warn("Could not finalize outbox event {}; its lease will allow a retry", event.getId());
        }
    }

    private void fail(OutboxEvent event, String code) {
        try {
            if (!outboxService.markFailed(event, code)) {
                log.warn("Outbox event {} was superseded or reclaimed before failure was recorded", event.getId());
                return;
            }
            log.warn("Outbox event {} failed ({})", event.getId(), code);
        } catch (RuntimeException ex) {
            log.warn("Could not record failure for outbox event {}", event.getId());
        }
    }
}
