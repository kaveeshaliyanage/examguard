package com.examguard.domain;

public enum SessionRevocationReason {
    LOGOUT,
    LOGOUT_ALL,
    PASSWORD_CHANGED,
    PASSWORD_RESET,
    USER_DISABLED,
    ROLE_CHANGED,
    ADMIN_REVOKED,
    TOKEN_VERSION_CHANGED
}
