package com.examguard.account;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;

@Component
public class PasswordPolicy {

    private final int minLength;

    public PasswordPolicy(@Value("${app.security.password-min-length:12}") int minLength) {
        if (minLength < 12 || minLength > 100) {
            throw new IllegalStateException("app.security.password-min-length must be between 12 and 100");
        }
        this.minLength = minLength;
    }

    public void validate(String password) {
        if (password == null || password.length() < minLength || password.length() > 100) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,
                    "Password must be between " + minLength + " and 100 characters");
        }
        // BCrypt silently truncates passwords after 72 UTF-8 bytes.
        if (password.getBytes(StandardCharsets.UTF_8).length > 72) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,
                    "Password must not exceed 72 UTF-8 bytes");
        }
    }
}
