package com.examguard.admin;

import com.examguard.account.PasswordPolicy;
import com.examguard.account.PasswordResetEmailHandler;
import com.examguard.account.PasswordResetIssuer;
import com.examguard.admin.AdminDtos.AdminUserView;
import com.examguard.admin.AdminDtos.ChangeRoleRequest;
import com.examguard.admin.AdminDtos.CreateUserRequest;
import com.examguard.domain.AttemptStatus;
import com.examguard.domain.AuthThrottleAction;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.PermissionLevel;
import com.examguard.domain.Role;
import com.examguard.domain.SessionRevocationReason;
import com.examguard.domain.User;
import com.examguard.outbox.OutboxService;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.ExamPermissionRepository;
import com.examguard.repo.PasswordResetTokenRepository;
import com.examguard.repo.UserRepository;
import com.examguard.security.AuthThrottleService;
import com.examguard.service.AccessService;
import com.examguard.service.AuditService;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Locale;
import java.util.Map;

@Service
public class AdminService {

    private final UserRepository userRepository;
    private final ExamPermissionRepository permissionRepository;
    private final AuthSessionRepository sessionRepository;
    private final PasswordResetTokenRepository resetTokenRepository;
    private final OutboxService outboxService;
    private final PasswordResetIssuer passwordResetIssuer;
    private final PasswordEncoder passwordEncoder;
    private final PasswordPolicy passwordPolicy;
    private final AccessService accessService;
    private final AuditService auditService;
    private final AuthThrottleService throttleService;

    public AdminService(
            UserRepository userRepository,
            ExamPermissionRepository permissionRepository,
            AuthSessionRepository sessionRepository,
            PasswordResetTokenRepository resetTokenRepository,
            OutboxService outboxService,
            PasswordResetIssuer passwordResetIssuer,
            PasswordEncoder passwordEncoder,
            PasswordPolicy passwordPolicy,
            AccessService accessService,
            AuditService auditService,
            AuthThrottleService throttleService) {
        this.userRepository = userRepository;
        this.permissionRepository = permissionRepository;
        this.sessionRepository = sessionRepository;
        this.resetTokenRepository = resetTokenRepository;
        this.outboxService = outboxService;
        this.passwordResetIssuer = passwordResetIssuer;
        this.passwordEncoder = passwordEncoder;
        this.passwordPolicy = passwordPolicy;
        this.accessService = accessService;
        this.auditService = auditService;
        this.throttleService = throttleService;
    }

    @Transactional(readOnly = true)
    public List<AdminUserView> listUsers(Authentication auth) {
        requireAdmin(auth);
        return userRepository.findAllByOrderByDisplayNameAsc().stream().map(this::view).toList();
    }

    @Transactional
    public AdminUserView createUser(Authentication auth, CreateUserRequest request) {
        throttleAdmin(auth);
        String email = request.email().trim().toLowerCase(Locale.ROOT);
        if (userRepository.existsByEmailIgnoreCase(email)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Email already exists");
        }
        User user = new User();
        user.setEmail(email);
        user.setDisplayName(request.displayName().trim());
        passwordPolicy.validate(request.password());
        user.setPasswordHash(passwordEncoder.encode(request.password()));
        user.setRole(request.role());
        user.setEnabled(true);
        userRepository.save(user);

        auditService.record(accessService.currentUser(auth), null, "USER_CREATED", "APP_USER", user.getId(),
                Map.of("email", email, "role", request.role().name()));
        return view(user);
    }

    @Transactional
    public AdminUserView changeRole(Authentication auth, Long userId, ChangeRoleRequest request) {
        LockedAccount account = lockAdminAndTarget(auth, userId);
        User target = account.target();
        if (target.getId().equals(account.actor().getId()) && request.role() != Role.ADMIN) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Administrators cannot demote themselves");
        }
        if (target.getRole() == request.role()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "User already has this role");
        }
        if (target.getRole() == Role.ADMIN && target.isEnabled() && account.enabledAdminCount() <= 1) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "At least one enabled administrator is required");
        }
        if (request.role() != Role.ADMIN && request.role() != Role.LECTURER) {
            requireNoActiveOwnership(target);
        }

        Role previous = target.getRole();
        target.setRole(request.role());
        target.setTokenVersion(target.getTokenVersion() + 1);
        revokeSessionsAndResetTokens(target, SessionRevocationReason.ROLE_CHANGED);
        auditService.record(account.actor(), null, "USER_ROLE_CHANGED", "APP_USER", target.getId(),
                Map.of("from", previous.name(), "to", request.role().name()));
        return view(target);
    }

    @Transactional
    public AdminUserView disableUser(Authentication auth, Long userId) {
        LockedAccount account = lockAdminAndTarget(auth, userId);
        User target = account.target();
        if (target.getId().equals(account.actor().getId())) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Administrators cannot disable themselves");
        }
        if (!target.isEnabled()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "User account is already disabled");
        }
        if (target.getRole() == Role.ADMIN && account.enabledAdminCount() <= 1) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "At least one enabled administrator is required");
        }
        requireNoActiveOwnership(target);

        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        target.setEnabled(false);
        target.setDisabledAt(now);
        target.setTokenVersion(target.getTokenVersion() + 1);
        revokeSessionsAndResetTokens(target, SessionRevocationReason.USER_DISABLED);
        auditService.record(account.actor(), null, "USER_DISABLED", "APP_USER", target.getId(), Map.of());
        return view(target);
    }

    @Transactional
    public AdminUserView enableUser(Authentication auth, Long userId) {
        LockedAccount account = lockAdminAndTarget(auth, userId);
        User target = account.target();
        if (target.isEnabled()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "User account is already enabled");
        }
        target.setEnabled(true);
        target.setDisabledAt(null);
        auditService.record(account.actor(), null, "USER_ENABLED", "APP_USER", target.getId(), Map.of());
        return view(target);
    }

    @Transactional
    public void forcePasswordReset(Authentication auth, Long userId) {
        LockedAccount account = lockAdminAndTarget(auth, userId);
        User target = account.target();
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        sessionRepository.revokeActiveForUser(target.getId(), now, SessionRevocationReason.ADMIN_REVOKED);
        auditService.record(account.actor(), null, "SESSIONS_REVOKED", "APP_USER", target.getId(),
                Map.of("reason", SessionRevocationReason.ADMIN_REVOKED.name()));
        passwordResetIssuer.issueForLockedUser(target, account.actor(), Map.of("requestedBy", "ADMIN"));
    }

    @Transactional
    public void revokeSessions(Authentication auth, Long userId) {
        LockedAccount account = lockAdminAndTarget(auth, userId);
        User target = account.target();
        sessionRepository.revokeActiveForUser(target.getId(), Instant.now(), SessionRevocationReason.ADMIN_REVOKED);
        auditService.record(account.actor(), null, "SESSIONS_REVOKED", "APP_USER", target.getId(),
                Map.of("reason", SessionRevocationReason.ADMIN_REVOKED.name()));
    }

    private LockedAccount lockAdminAndTarget(Authentication auth, Long userId) {
        throttleAdmin(auth);
        List<User> enabledAdmins = userRepository.findEnabledByRoleForUpdate(Role.ADMIN);
        User actor = enabledAdmins.stream()
                .filter(user -> user.getId().equals(accessService.actorId(auth)))
                .findFirst()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.UNAUTHORIZED,
                        "Administrator session is no longer active"));
        User target = userRepository.findByIdForUpdate(userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "User not found"));
        return new LockedAccount(actor, target, enabledAdmins.size());
    }

    private void requireNoActiveOwnership(User user) {
        long activeOwnerships = permissionRepository.countActiveOwnership(user.getId(), PermissionLevel.OWNER,
                ExamStatus.OPEN, AttemptStatus.IN_PROGRESS);
        if (activeOwnerships > 0) {
            throw new ResponseStatusException(HttpStatus.CONFLICT,
                    "User owns an open exam or an exam with an attempt in progress");
        }
    }

    private void revokeSessionsAndResetTokens(User user, SessionRevocationReason reason) {
        sessionRepository.revokeActiveForUser(user.getId(), Instant.now(), reason);
        resetTokenRepository.deleteForUser(user.getId());
        outboxService.supersedePending(PasswordResetEmailHandler.AGGREGATE_TYPE, user.getId(),
                PasswordResetEmailHandler.EVENT_TYPE);
    }

    private void throttleAdmin(Authentication auth) {
        requireAdmin(auth);
        throttleService.acquire(AuthThrottleAction.ADMIN_ACTION, "user|" + accessService.actorId(auth));
    }

    private void requireAdmin(Authentication auth) {
        if (!Role.ADMIN.name().equals(accessService.role(auth))) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "Administrator required");
        }
    }

    private AdminUserView view(User user) {
        return new AdminUserView(user.getId(), user.getEmail(), user.getDisplayName(), user.getRole(),
                user.isEnabled(), user.getCreatedAt(), user.getLastLoginAt(), user.getPasswordChangedAt(),
                user.getDisabledAt(), user.getEmailVerifiedAt());
    }

    private record LockedAccount(User actor, User target, int enabledAdminCount) {
    }
}
