package com.examguard.account;

import com.examguard.domain.AuthSession;
import com.examguard.domain.AuthThrottle;
import com.examguard.domain.AuthThrottleAction;
import com.examguard.domain.AuthTokenType;
import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.PasswordResetToken;
import com.examguard.domain.PermissionLevel;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.AuthThrottleRepository;
import com.examguard.repo.PasswordResetTokenRepository;
import com.examguard.support.ApiTestBase;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;

import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

class AccountLifecycleSchemaTest extends ApiTestBase {

    @Autowired
    private AuthSessionRepository authSessionRepository;
    @Autowired
    private PasswordResetTokenRepository passwordResetTokenRepository;
    @Autowired
    private AuthThrottleRepository authThrottleRepository;

    @Test
    void userLifecycleDefaultsArePersisted() {
        User user = staff(Role.LECTURER);

        User stored = userRepository.findById(user.getId()).orElseThrow();

        assertThat(stored.getTokenVersion()).isZero();
        assertThat(stored.getPasswordChangedAt()).isNotNull();
        assertThat(stored.getDisabledAt()).isNull();
        assertThat(stored.getLastLoginAt()).isNull();
        assertThat(stored.getEmailVerifiedAt()).isNull();
        assertThat(stored.isEmailVerified()).isFalse();
    }

    @Test
    void sessionResetTokenAndThrottleRecordsArePersisted() {
        User user = staff(Role.LECTURER);
        Instant now = Instant.now();

        AuthSession session = new AuthSession();
        session.setJti(UUID.randomUUID().toString());
        session.setTokenType(AuthTokenType.STAFF);
        session.setUser(user);
        session.setTokenVersion(user.getTokenVersion());
        session.setExpiresAt(now.plusSeconds(3600));
        AuthSession storedSession = authSessionRepository.saveAndFlush(session);

        PasswordResetToken resetToken = new PasswordResetToken();
        resetToken.setUser(user);
        resetToken.setTokenHash("a".repeat(64));
        resetToken.setExpiresAt(now.plusSeconds(900));
        PasswordResetToken storedResetToken = passwordResetTokenRepository.saveAndFlush(resetToken);
        assertThat(passwordResetTokenRepository.consume(storedResetToken.getId(), now)).isEqualTo(1);
        assertThat(passwordResetTokenRepository.consume(storedResetToken.getId(), now)).isZero();

        AuthThrottle throttle = new AuthThrottle();
        throttle.setAction(AuthThrottleAction.STAFF_LOGIN);
        throttle.setBucketKeyHash("b".repeat(64));
        throttle.setFailureCount(1);
        throttle.setWindowStartedAt(now);
        throttle.setBlockedUntil(now.plusSeconds(300));
        throttle.setLastFailureAt(now);
        AuthThrottle storedThrottle = authThrottleRepository.saveAndFlush(throttle);

        assertThat(authSessionRepository.findById(storedSession.getId()).orElseThrow().getJti())
                .isEqualTo(session.getJti());
        assertThat(passwordResetTokenRepository.findById(storedResetToken.getId()).orElseThrow().getUsedAt())
                .isNotNull();
        assertThat(authThrottleRepository.findById(storedThrottle.getId()).orElseThrow().getFailureCount())
                .isEqualTo(1);
    }

    @Test
    void invigilatorPermissionIsExamScoped() {
        User owner = staff(Role.LECTURER);
        User invigilator = staff(Role.LECTURER);
        Exam exam = exam(owner, "INV-" + UUID.randomUUID().toString().substring(0, 8), ExamStatus.DRAFT);
        grant(exam, invigilator, PermissionLevel.INVIGILATOR);

        assertThat(permissionRepository.existsByExamIdAndUserIdAndLevel(
                exam.getId(), invigilator.getId(), PermissionLevel.INVIGILATOR)).isTrue();
    }
}
