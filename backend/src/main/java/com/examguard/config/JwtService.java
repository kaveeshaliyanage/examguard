package com.examguard.config;

import com.examguard.domain.AuthTokenType;
import com.examguard.domain.Attempt;
import com.examguard.domain.User;
import io.jsonwebtoken.Claims;
import io.jsonwebtoken.JwtBuilder;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Date;
import java.util.UUID;

@Service
public class JwtService {

    public record IssuedToken(
            String token,
            String jti,
            AuthTokenType tokenType,
            Instant expiresAt) {
    }

    private final SecretKey key;
    private final long staffTtlMinutes;
    private final long attemptTtlMinutes;

    public JwtService(
            @Value("${app.jwt.secret}") String secret,
            @Value("${app.jwt.staff-ttl-minutes:480}") long staffTtlMinutes,
            @Value("${app.jwt.attempt-ttl-minutes:360}") long attemptTtlMinutes) {
        byte[] bytes = secret.getBytes(StandardCharsets.UTF_8);
        if (bytes.length < 32) {
            throw new IllegalStateException("app.jwt.secret must be at least 32 bytes (256 bits)");
        }
        this.key = Keys.hmacShaKeyFor(bytes);
        this.staffTtlMinutes = staffTtlMinutes;
        this.attemptTtlMinutes = attemptTtlMinutes;
    }

    public IssuedToken issueStaffToken(User user) {
        return issueUserToken(user, AuthTokenType.STAFF, null);
    }

    public IssuedToken issueAttemptToken(Attempt attempt) {
        return issueAttemptCapability(attempt, AuthTokenType.ATTEMPT, "ATTEMPT");
    }

    public IssuedToken issueCollectorToken(Attempt attempt) {
        return issueAttemptCapability(attempt, AuthTokenType.COLLECTOR, "COLLECTOR");
    }

    public IssuedToken issueStudentToken(User user) {
        return issueUserToken(user, AuthTokenType.ACCOUNT, "ACCOUNT");
    }

    private IssuedToken issueUserToken(User user, AuthTokenType tokenType, String scope) {
        Instant now = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        Instant expiresAt = now.plus(staffTtlMinutes, ChronoUnit.MINUTES);
        String jti = UUID.randomUUID().toString();
        JwtBuilder builder = Jwts.builder()
                .id(jti)
                .subject(String.valueOf(user.getId()))
                .claim("tokenType", tokenType.name())
                .claim("ver", user.getTokenVersion())
                .claim("role", user.getRole().name())
                .claim("name", user.getDisplayName())
                .issuedAt(Date.from(now))
                .expiration(Date.from(expiresAt));
        if (scope != null) {
            builder.claim("scope", scope);
        }
        String token = builder.signWith(key).compact();
        return new IssuedToken(token, jti, tokenType, expiresAt);
    }

    private IssuedToken issueAttemptCapability(Attempt attempt, AuthTokenType tokenType, String scope) {
        Instant now = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        Instant expiresAt = now.plus(attemptTtlMinutes, ChronoUnit.MINUTES);
        String jti = UUID.randomUUID().toString();
        int tokenVersion = attempt.getStudentUser() == null ? 0 : attempt.getStudentUser().getTokenVersion();
        String token = Jwts.builder()
                .id(jti)
                .subject(String.valueOf(attempt.getId()))
                .claim("tokenType", tokenType.name())
                .claim("ver", tokenVersion)
                .claim("role", "STUDENT")
                .claim("scope", scope)
                .claim("attemptId", attempt.getId())
                .claim("examId", attempt.getExam().getId())
                .claim("candidateCode", attempt.getCandidate().getCode())
                .issuedAt(Date.from(now))
                .expiration(Date.from(expiresAt))
                .signWith(key)
                .compact();
        return new IssuedToken(token, jti, tokenType, expiresAt);
    }

    public Claims parse(String token) {
        return Jwts.parser()
                .verifyWith(key)
                .build()
                .parseSignedClaims(token)
                .getPayload();
    }
}
