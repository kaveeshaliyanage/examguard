package com.examguard.service;

import com.examguard.domain.AuthThrottleAction;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.dto.AuthDtos.LoginRequest;
import com.examguard.dto.AuthDtos.LoginResponse;
import com.examguard.dto.CommonDtos.UserView;
import com.examguard.repo.UserRepository;
import com.examguard.security.AuthThrottleService;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.util.Map;

@Service
public class AuthService {

    private final UserRepository userRepository;
    private final PasswordEncoder passwordEncoder;
    private final AuthSessionService authSessionService;
    private final AccessService accessService;
    private final AuditService auditService;
    private final AuthThrottleService throttleService;

    public AuthService(UserRepository userRepository,
                       PasswordEncoder passwordEncoder,
                       AuthSessionService authSessionService,
                       AccessService accessService,
                       AuditService auditService,
                       AuthThrottleService throttleService) {
        this.userRepository = userRepository;
        this.passwordEncoder = passwordEncoder;
        this.authSessionService = authSessionService;
        this.accessService = accessService;
        this.auditService = auditService;
        this.throttleService = throttleService;
    }

    @Transactional
    public LoginResponse login(LoginRequest request, String client) {
        throttleService.acquireCredentials(AuthThrottleAction.STAFF_LOGIN, client, request.email());
        User user = userRepository.findByEmailIgnoreCase(request.email().trim())
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Invalid credentials"));

        if (!user.isEnabled() || !passwordEncoder.matches(request.password(), user.getPasswordHash())) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Invalid credentials");
        }
        if (user.getRole() == Role.STUDENT) {
            throw new ResponseStatusException(
                    HttpStatus.UNAUTHORIZED, "Students sign in at the student portal");
        }
        throttleService.clearCredentials(AuthThrottleAction.STAFF_LOGIN, client, request.email());
        user.setLastLoginAt(Instant.now());
        auditService.record(user, null, "STAFF_LOGIN", "USER", user.getId(), Map.of());
        return new LoginResponse(authSessionService.issueStaffToken(user).token(), toView(user));
    }

    @Transactional(readOnly = true)
    public UserView me(Authentication auth) {
        return toView(accessService.currentUser(auth));
    }

    public UserView toView(User user) {
        return new UserView(user.getId(), user.getEmail(), user.getDisplayName(), user.getRole());
    }
}
