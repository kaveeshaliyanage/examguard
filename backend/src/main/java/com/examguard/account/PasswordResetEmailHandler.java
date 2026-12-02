package com.examguard.account;

import com.examguard.domain.OutboxEvent;
import com.examguard.domain.PasswordResetToken;
import com.examguard.domain.User;
import com.examguard.outbox.OutboxDeliveryException;
import com.examguard.outbox.OutboxHandler;
import com.examguard.repo.PasswordResetTokenRepository;
import com.examguard.repo.UserRepository;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.mail.SimpleMailMessage;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;

@Service
public class PasswordResetEmailHandler implements OutboxHandler {

    public static final String EVENT_TYPE = "PASSWORD_RESET_EMAIL";
    public static final String AGGREGATE_TYPE = "USER";

    private final ObjectProvider<JavaMailSender> mailSender;
    private final ObjectMapper objectMapper;
    private final UserRepository userRepository;
    private final PasswordResetTokenRepository resetTokenRepository;
    private final String mailFrom;

    public PasswordResetEmailHandler(
            ObjectProvider<JavaMailSender> mailSender,
            ObjectMapper objectMapper,
            UserRepository userRepository,
            PasswordResetTokenRepository resetTokenRepository,
            @Value("${app.mail.from:no-reply@examguard.local}") String mailFrom) {
        this.mailSender = mailSender;
        this.objectMapper = objectMapper;
        this.userRepository = userRepository;
        this.resetTokenRepository = resetTokenRepository;
        this.mailFrom = mailFrom;
    }

    @Override
    public String eventType() {
        return EVENT_TYPE;
    }

    @Override
    @Transactional
    public void handle(OutboxEvent event, String plaintext) {
        PasswordResetEmailPayload payload;
        try {
            payload = objectMapper.readValue(plaintext, PasswordResetEmailPayload.class);
        } catch (JsonProcessingException ex) {
            throw new OutboxDeliveryException("INVALID_PAYLOAD");
        }
        if (!AGGREGATE_TYPE.equals(event.getAggregateType())
                || !event.getAggregateId().equals(payload.userId())
                || !event.getRecipient().equals(payload.recipient())
                || payload.resetTokenId() == null
                || payload.token() == null || payload.token().isBlank()
                || payload.resetUrl() == null || payload.resetUrl().isBlank()
                || payload.expiresAt() == null) {
            throw new OutboxDeliveryException("PAYLOAD_MISMATCH");
        }
        User user = userRepository.findByIdForUpdate(payload.userId()).orElse(null);
        PasswordResetToken resetToken = resetTokenRepository.findById(payload.resetTokenId()).orElse(null);
        if (user == null || !user.isEnabled()) {
            throw new OutboxDeliveryException("ACCOUNT_DISABLED");
        }
        if (!user.getEmail().equals(payload.recipient())
                || resetToken == null
                || !resetToken.getUser().getId().equals(user.getId())
                || resetToken.getUsedAt() != null
                || !resetToken.getExpiresAt().isAfter(Instant.now())
                || !resetToken.getExpiresAt().equals(payload.expiresAt())) {
            throw new OutboxDeliveryException("SUPERSEDED_RESET");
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
            userRepository.findByIdForUpdate(event.getAggregateId());
        }
    }

    private SimpleMailMessage message(PasswordResetEmailPayload payload) {
        SimpleMailMessage message = new SimpleMailMessage();
        message.setFrom(mailFrom);
        message.setTo(payload.recipient());
        message.setSubject("Reset your ExamGuard password");
        message.setText("""
                A password reset was requested for your ExamGuard account.

                Open this link to choose a new password:
                %s

                The link expires at %s and can be used only once. If you did not request this,
                you can ignore this email; your password has not changed.
                """.formatted(payload.resetUrl(), payload.expiresAt()));
        return message;
    }
}
