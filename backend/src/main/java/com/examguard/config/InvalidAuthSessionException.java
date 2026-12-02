package com.examguard.config;

public class InvalidAuthSessionException extends RuntimeException {

    public InvalidAuthSessionException(String message) {
        super(message);
    }
}
