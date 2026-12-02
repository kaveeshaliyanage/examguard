package com.examguard.admin;

import com.examguard.domain.Role;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.time.Instant;

public final class AdminDtos {

    private AdminDtos() {
    }

    public record CreateUserRequest(
            @Email @NotBlank String email,
            @NotBlank @Size(max = 255) String displayName,
            @NotBlank @Size(min = 12, max = 100) String password,
            @NotNull Role role) {
    }

    public record ChangeRoleRequest(@NotNull Role role) {
    }

    public record AdminUserView(
            Long id,
            String email,
            String displayName,
            Role role,
            boolean enabled,
            Instant createdAt,
            Instant lastLoginAt,
            Instant passwordChangedAt,
            Instant disabledAt,
            Instant emailVerifiedAt) {
    }
}
