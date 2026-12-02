package com.examguard.exam;

import com.examguard.domain.Exam;
import com.examguard.domain.OutboxEvent;
import com.examguard.outbox.OutboxDeliveryException;
import com.examguard.outbox.OutboxHandler;
import com.examguard.outbox.OutboxStatus;
import com.examguard.repo.ExamRepository;
import com.examguard.repo.OutboxEventRepository;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.time.ZoneOffset;
import java.util.List;

@Service
public class PinEmailHandler implements OutboxHandler {

    public static final String EVENT_TYPE = "EXAM_PIN_EMAIL";
    public static final String AGGREGATE_TYPE = "EXAM";
    private static final DateTimeFormatter WINDOW_FORMAT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm 'UTC'").withZone(ZoneOffset.UTC);

    private final ObjectProvider<JavaMailSender> mailSender;
    private final ObjectMapper objectMapper;
    private final ExamRepository examRepository;
    private final OutboxEventRepository outboxRepository;
    private final String mailFrom;

    public PinEmailHandler(ObjectProvider<JavaMailSender> mailSender,
                           ObjectMapper objectMapper,
                           ExamRepository examRepository,
                           OutboxEventRepository outboxRepository,
                           @Value("${app.mail.from:no-reply@examguard.local}") String mailFrom) {
        this.mailSender = mailSender;
        this.objectMapper = objectMapper;
        this.examRepository = examRepository;
        this.outboxRepository = outboxRepository;
        this.mailFrom = mailFrom;
    }

    @Override
    public String eventType() {
        return EVENT_TYPE;
    }

    @Override
    @Transactional
    public void handle(OutboxEvent event, String plaintext) {
        PinEmailPayload payload;
        try {
            payload = objectMapper.readValue(plaintext, PinEmailPayload.class);
        } catch (JsonProcessingException ex) {
            throw new OutboxDeliveryException("INVALID_PAYLOAD");
        }
        if (!event.getAggregateId().equals(payload.examId())
                || !event.getRecipient().equals(payload.recipient())) {
            throw new OutboxDeliveryException("PAYLOAD_MISMATCH");
        }
        Exam exam = examRepository.findByIdForUpdate(payload.examId()).orElse(null);
        if (exam == null || exam.getAccessPinIssuedAt() == null
                || !exam.getAccessPinIssuedAt().equals(payload.issuedAt())) {
            throw new OutboxDeliveryException("SUPERSEDED_PIN");
        }
        JavaMailSender sender = mailSender.getIfAvailable();
        if (sender == null) {
            throw new OutboxDeliveryException("MAIL_NOT_CONFIGURED");
        }
        try {
            sender.send(message(payload));
        } catch (RuntimeException ex) {
            throw new OutboxDeliveryException("SMTP_ERROR");
        }
    }

    @Override
    public void lockForCompletion(OutboxEvent event) {
        if (AGGREGATE_TYPE.equals(event.getAggregateType())) {
            examRepository.findByIdForUpdate(event.getAggregateId());
        }
    }

    @Override
    @Transactional
    public void afterSend(OutboxEvent event) {
        if (!AGGREGATE_TYPE.equals(event.getAggregateType())) {
            return;
        }
        Exam exam = examRepository.findById(event.getAggregateId()).orElse(null);
        if (exam == null || exam.getAccessPinIssuedAt() == null
                || event.getCreatedAt().isBefore(exam.getAccessPinIssuedAt())) {
            return;
        }
        Instant issuedAt = exam.getAccessPinIssuedAt();
        List<OutboxEvent> current = outboxRepository
                .findByAggregateTypeAndAggregateIdAndEventTypeAndCreatedAtGreaterThanEqualOrderByCreatedAtAscIdAsc(
                        AGGREGATE_TYPE, event.getAggregateId(), EVENT_TYPE, issuedAt);
        if (current.isEmpty() || current.stream().anyMatch(item -> item.getStatus() != OutboxStatus.SENT)) {
            return;
        }
        Instant sentAt = current.stream()
                .map(OutboxEvent::getCompletedAt)
                .filter(java.util.Objects::nonNull)
                .max(Instant::compareTo)
                .orElse(null);
        if (sentAt != null && (exam.getAccessPinSentAt() == null || exam.getAccessPinSentAt().isBefore(sentAt))) {
            exam.setAccessPinSentAt(sentAt);
            examRepository.save(exam);
        }
    }

    private SimpleMailMessage message(PinEmailPayload payload) {
        SimpleMailMessage message = new SimpleMailMessage();
        message.setFrom(mailFrom);
        message.setTo(payload.recipient());
        message.setSubject("Your ExamGuard PIN for " + payload.examCode());
        StringBuilder body = new StringBuilder()
                .append("Your lecturer issued an access PIN for \"").append(payload.examTitle())
                .append("\" (").append(payload.examCode()).append(").\n\n")
                .append("PIN: ").append(payload.pin()).append("\n\n")
                .append("Sign in to ExamGuard with your student email and password, then enter this PIN ")
                .append("when you join the exam. The PIN replaces any earlier one and must not be shared.\n");
        if (payload.opensAt() != null) {
            body.append("\nOpens: ").append(WINDOW_FORMAT.format(payload.opensAt()));
        }
        if (payload.closesAt() != null) {
            body.append("\nCloses: ").append(WINDOW_FORMAT.format(payload.closesAt()));
        }
        message.setText(body.toString());
        return message;
    }
}
