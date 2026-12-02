package com.examguard.outbox;

public class OutboxDeliveryException extends RuntimeException {

    private final String code;

    public OutboxDeliveryException(String code) {
        super(code);
        this.code = code;
    }

    public String getCode() {
        return code;
    }
}
