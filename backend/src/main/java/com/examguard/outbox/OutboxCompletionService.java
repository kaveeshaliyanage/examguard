package com.examguard.outbox;

import com.examguard.domain.OutboxEvent;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class OutboxCompletionService {

    private final OutboxService outboxService;

    public OutboxCompletionService(OutboxService outboxService) {
        this.outboxService = outboxService;
    }

    @Transactional
    public boolean complete(OutboxEvent event, OutboxHandler handler) {
        handler.lockForCompletion(event);
        if (!outboxService.markSent(event)) {
            return false;
        }
        handler.afterSend(event);
        return true;
    }
}
