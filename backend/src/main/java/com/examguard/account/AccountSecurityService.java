package com.examguard.account;

import com.examguard.domain.AuthThrottleAction;
import com.examguard.domain.AuthTokenType;
import com.examguard.domain.PasswordResetToken;
import com.examguard.domain.SessionRevocationReason;
import com.examguard.domain.User;
import com.examguard.dto.AuthDtos.ChangePasswordRequest;
import com.examguard.dto.AuthDtos.ForgotPasswordRequest;
import com.examguard.dto.AuthDtos.ResetPasswordRequest;
import com.examguard.outbox.OutboxService;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.PasswordResetTokenRepository;
import com.examguard.repo.UserRepository;
import com.examguard.security.AuthThrottleService;
import com.examguard.service.AuditService;
import com.examguard.service.AuthSessionService;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Locale;
import java.util.Map;

@Service
public class AccountSecurityService {

    private final UserRepository userRepository;
    private final PasswordResetTokenRepository resetTokenRepository;
    private final AuthSessionRepository sessionRepository;
    private final PasswordEncoder passwordEncoder;
    private final PasswordPolicy passwordPolicy;
    private final PasswordResetIssuer passwordResetIssuer;
    private final OutboxService outboxService;
    private final AuditService auditService;
    private final AuthThrottleService throttleService;

    public AccountSecurityService(
            UserRepository userRepository,
            PasswordResetTokenRepository resetTokenRepository,
            AuthSessionRepository sessionRepository,
            PasswordEncoder passwordEncoder,
            PasswordPolicy passwordPolicy,
            PasswordResetIssuer passwordResetIssuer,
            OutboxService outboxService,
            AuditService auditService,
            AuthThrottleService throttleService) {
        this.userRepository = userRepository;
        this.resetTokenRepository = resetTokenRepository;
        this.sessionRepository = sessionRepository;
        this.passwordEncoder = passwordEncoder;
        this.passwordPolicy = passwordPolicy;
        this.passwordResetIssuer = passwordResetIssuer;
        this.outboxService = outboxService;
        this.auditService = auditService;
        this.throttleService = throttleService;
    }

    @Transactional
    public void requestReset(ForgotPasswordRequest request, String client) {
        throttleService.acquireCredentials(AuthThrottleAction.PASSWORD_RESET, client, request.email());
        String email = request.email().trim().toLowerCase(Locale.ROOT);
        User user = userRepository.findByEmailIgnoreCaseForUpdate(email).orElse(null);
        if (user == null || !user.isEnabled()) {
            return;
        }
        passwordResetIssuer.issueForLockedUser(user, user, Map.of("delivery", "OUTBOX"));
    }

    @Transactional
    public void resetPassword(ResetPasswordRequest request, String client) {
        throttleService.acquire(AuthThrottleAction.PASSWORD_RESET, "ip|" + client);
        String tokenHash = PasswordResetIssuer.sha256(request.token().trim());
        PasswordResetToken found = resetTokenRepository.findByTokenHash(tokenHash)
                .orElseThrow(this::invalidReset);
        User user = userRepository.findByIdForUpdate(found.getUser().getId())
                .orElseThrow(this::invalidReset);
        PasswordResetToken resetToken = resetTokenRepository.findByIdForUpdate(found.getId())
                .orElseThrow(this::invalidReset);
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        if (!user.isEnabled() || !resetToken.getUser().getId().equals(user.getId())
                || resetToken.getUsedAt() != null || !resetToken.getExpiresAt().isAfter(now)) {
            throw invalidReset();
        }
        passwordPolicy.validate(request.newPassword());
        if (resetTokenRepository.consume(resetToken.getId(), now) != 1) {
            throw invalidReset();
        }

        user.setPasswordHash(passwordEncoder.encode(request.newPassword()));
        user.setPasswordChangedAt(now);
        user.setTokenVersion(user.getTokenVersion() + 1);
        revokeSessionsAndResetTokens(user, SessionRevocationReason.PASSWORD_RESET);
        auditService.record(user, null, "PASSWORD_RESET", "APP_USER", user.getId(), Map.of());
    }

    @Transactional
    public void changePassword(Authentication authentication, ChangePasswordRequest request) {
        User user = accountUser(authentication);
        if (!passwordEncoder.matches(request.currentPassword(), user.getPasswordHash())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Current password is incorrect");
        }
        passwordPolicy.validate(request.newPassword());

        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        user.setPasswordHash(passwordEncoder.encode(request.newPassword()));
        user.setPasswordChangedAt(now);
        user.setTokenVersion(user.getTokenVersion() + 1);
        revokeSessionsAndResetTokens(user, SessionRevocationReason.PASSWORD_CHANGED);
        auditService.record(user, null, "PASSWORD_CHANGED", "APP_USER", user.getId(),
                Map.of("method", "AUTHENTICATED"));
    }

    private void revokeSessionsAndResetTokens(User user, SessionRevocationReason reason) {
        sessionRepository.revokeActiveForUser(user.getId(), Instant.now(), reason);
        resetTokenRepository.deleteForUser(user.getId());
        outboxService.supersedePending(PasswordResetEmailHandler.AGGREGATE_TYPE, user.getId(),
                PasswordResetEmailHandler.EVENT_TYPE);
    }

    private User accountUser(Authentication authentication) {
        if (authentication == null || !authentication.isAuthenticated()
                || !(authentication.getDetails() instanceof AuthSessionService.ValidatedSession session)
                || (session.tokenType() != AuthTokenType.STAFF && session.tokenType() != AuthTokenType.ACCOUNT)
                || session.userId() == null) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "User account session required");
        }
        return userRepository.findByIdForUpdate(session.userId())
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.UNAUTHORIZED, "User not found"));
    }

    private ResponseStatusException invalidReset() {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, "Reset link is invalid or has expired");
    }
}
