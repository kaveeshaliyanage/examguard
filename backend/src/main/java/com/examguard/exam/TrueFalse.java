package com.examguard.exam;

import java.util.Locale;
import java.util.Set;

/** Canonical true/false keys. A and B are the legacy API spelling of TRUE and FALSE. */
public final class TrueFalse {

    public static final Set<String> KEYS = Set.of("TRUE", "FALSE");

    private TrueFalse() {
    }

    public static String canonical(String value) {
        if (value == null) {
            return null;
        }
        String upper = value.trim().toUpperCase(Locale.ROOT);
        return switch (upper) {
            case "A" -> "TRUE";
            case "B" -> "FALSE";
            default -> upper;
        };
    }
}
