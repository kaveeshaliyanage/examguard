package com.examguard.service;

import com.examguard.config.InvalidAuthSessionException;
import com.examguard.config.JwtService;
import com.examguard.domain.AuthSession;
import com.examguard.domain.AuthTokenType;
import com.examguard.domain.Attempt;
import com.examguard.domain.Role;
import com.examguard.domain.SessionRevocationReason;
import com.examguard.domain.User;
import com.examguard.repo.AuthSessionRepository;
import com.examguard.repo.UserRepository;
import io.jsonwebtoken.Claims;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.util.Map;

@Service
public class AuthSessionService {

    public record ValidatedSession(
            Long sessionId,
            String jti,
            AuthTokenType tokenType,
            Long userId,
            Long attemptId,
            Long examId,
            String role,
            String scope) {
    }

    private final JwtService jwtService;
    private final AuthSessionRepository sessionRepository;
    private final UserRepository userRepository;
    private final AuditService auditService;

    public AuthSessionService(JwtService jwtService,
                              AuthSessionRepository sessionRepository,
                              UserRepository userRepository,
                              AuditService auditService) {
        this.jwtService = jwtService;
        this.sessionRepository = sessionRepository;
        this.userRepository = userRepository;
        this.auditService = auditService;
    }

    @Transactional
    public JwtService.IssuedToken issueStaffToken(User user) {
        requireActiveUser(user);
        return persist(jwtService.issueStaffToken(user), user, null);
    }

    @Transactional
    public JwtService.IssuedToken issueStudentToken(User user) {
        requireActiveUser(user);
        return persist(jwtService.issueStudentToken(user), user, null);
    }

    @Transactional
    public JwtService.IssuedToken issueAttemptToken(Attempt attempt) {
        requireActiveAttemptOwner(attempt);
        return persist(jwtService.issueAttemptToken(attempt), attempt.getStudentUser(), attempt);
    }

    @Transactional
    public JwtService.IssuedToken issueCollectorToken(Attempt attempt) {
        requireActiveAttemptOwner(attempt);
        return persist(jwtService.issueCollectorToken(attempt), attempt.getStudentUser(), attempt);
    }

    @Transactional(readOnly = true)
    public ValidatedSession validate(Claims claims) {
        if (claims == null || claims.getId() == null || claims.getId().isBlank()) {
            throw new InvalidAuthSessionException("Missing session identifier");
        }
        AuthTokenType tokenType = parseTokenType(claims.get("tokenType", String.class));
        AuthSession session = sessionRepository.findByJti(claims.getId())
                .orElseThrow(() -> new InvalidAuthSessionException("Session not found"));
        Instant now = Instant.now();
        if (session.getRevokedAt() != null || !session.getExpiresAt().isAfter(now)) {
            throw new InvalidAuthSessionException("Session is no longer active");
        }
        if (session.getTokenType() != tokenType || !versionMatches(claims, session.getTokenVersion())) {
            throw new InvalidAuthSessionException("Session does not match the token");
        }

        if (tokenType == AuthTokenType.STAFF || tokenType == AuthTokenType.ACCOUNT) {
            return validateUserSession(claims, session, tokenType);
        }
        return validateAttemptSession(claims, session, tokenType);
    }

    @Transactional
    public void logout(Authentication authentication) {
        ValidatedSession session = validatedAuthentication(authentication);
        User actor = actor(session.userId());
        sessionRepository.revokeByJti(session.jti(), Instant.now(), SessionRevocationReason.LOGOUT);
        auditService.record(actor, session.examId(), "SESSION_LOGOUT", "AUTH_SESSION", session.sessionId(),
                Map.of("tokenType", session.tokenType().name()));
    }

    @Transactional
    public void logoutAll(Authentication authentication) {
        ValidatedSession session = validatedAuthentication(authentication);
        if ((session.tokenType() != AuthTokenType.STAFF && session.tokenType() != AuthTokenType.ACCOUNT)
                || session.userId() == null) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "User account session required");
        }
        User actor = actor(session.userId());
        sessionRepository.revokeActiveForUser(session.userId(), Instant.now(), SessionRevocationReason.LOGOUT_ALL);
        auditService.record(actor, null, "SESSIONS_REVOKED", "USER", session.userId(),
                Map.of("reason", SessionRevocationReason.LOGOUT_ALL.name()));
    }

    private ValidatedSession validateUserSession(Claims claims, AuthSession session, AuthTokenType tokenType) {
        User user = session.getUser();
        if (user == null || session.getAttempt() != null
                || !String.valueOf(user.getId()).equals(claims.getSubject())) {
            throw new InvalidAuthSessionException("Session user binding mismatch");
        }
        requireActiveUser(user);
        if (user.getTokenVersion() != session.getTokenVersion()) {
            throw new InvalidAuthSessionException("Session token version is stale");
        }
        if (tokenType == AuthTokenType.STAFF && user.getRole() == Role.STUDENT) {
            throw new InvalidAuthSessionException("Staff session belongs to a student");
        }
        if (tokenType == AuthTokenType.ACCOUNT && user.getRole() != Role.STUDENT) {
            throw new InvalidAuthSessionException("Account session belongs to a staff user");
        }
        String scope = tokenType == AuthTokenType.ACCOUNT ? AccessService.SCOPE_ACCOUNT : null;
        return new ValidatedSession(session.getId(), session.getJti(), tokenType,
                user.getId(), null, null, user.getRole().name(), scope);
    }

    private ValidatedSession validateAttemptSession(Claims claims, AuthSession session, AuthTokenType tokenType) {
        Attempt attempt = session.getAttempt();
        if (attempt == null || !String.valueOf(attempt.getId()).equals(claims.getSubject())
                || !idMatches(claims.get("attemptId"), attempt.getId())
                || !idMatches(claims.get("examId"), attempt.getExam().getId())) {
            throw new InvalidAuthSessionException("Session attempt binding mismatch");
        }
        User user = session.getUser();
        if (user != null) {
            requireActiveUser(user);
            if (user.getRole() != Role.STUDENT || user.getTokenVersion() != session.getTokenVersion()) {
                throw new InvalidAuthSessionException("Session user is stale");
            }
            User linkedStudent = attempt.getStudentUser();
            if (linkedStudent != null && !linkedStudent.getId().equals(user.getId())) {
                throw new InvalidAuthSessionException("Session user no longer owns the attempt");
            }
        }
        String scope = tokenType == AuthTokenType.ATTEMPT
                ? AccessService.SCOPE_ATTEMPT : AccessService.SCOPE_COLLECTOR;
        return new ValidatedSession(session.getId(), session.getJti(), tokenType,
                user == null ? null : user.getId(), attempt.getId(), attempt.getExam().getId(),
                Role.STUDENT.name(), scope);
    }

    private JwtService.IssuedToken persist(JwtService.IssuedToken issued, User user, Attempt attempt) {
        AuthSession session = new AuthSession();
        session.setJti(issued.jti());
        session.setTokenType(issued.tokenType());
        session.setUser(user);
        session.setAttempt(attempt);
        session.setTokenVersion(user == null ? 0 : user.getTokenVersion());
        session.setExpiresAt(issued.expiresAt());
        sessionRepository.saveAndFlush(session);
        return issued;
    }

    private ValidatedSession validatedAuthentication(Authentication authentication) {
        if (authentication == null || !authentication.isAuthenticated()
                || !(authentication.getDetails() instanceof ValidatedSession session)) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Authentication required");
        }
        return session;
    }

    private User actor(Long userId) {
        return userId == null ? null : userRepository.findById(userId).orElse(null);
    }

    private void requireActiveUser(User user) {
        if (user == null || !user.isEnabled()) {
            throw new InvalidAuthSessionException("User account is disabled");
        }
    }

    private void requireActiveAttemptOwner(Attempt attempt) {
        if (attempt.getStudentUser() != null) {
            requireActiveUser(attempt.getStudentUser());
        }
    }

    private AuthTokenType parseTokenType(String value) {
        if (value == null) {
            throw new InvalidAuthSessionException("Missing token type");
        }
        try {
            return AuthTokenType.valueOf(value);
        } catch (IllegalArgumentException ex) {
            throw new InvalidAuthSessionException("Unknown token type");
        }
    }

    private boolean versionMatches(Claims claims, int expected) {
        Object value = claims.get("ver");
        return value instanceof Number number && number.longValue() == expected;
    }

    private boolean idMatches(Object value, long expected) {
        return value instanceof Number number && number.longValue() == expected;
    }
}
