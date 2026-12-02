package com.examguard.security;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.stereotype.Component;

import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.Arrays;
import java.util.List;

@Component
public class ClientAddressResolver {

    private final List<TrustedProxy> trustedProxies;

    public ClientAddressResolver(AuthThrottleProperties properties) {
        this.trustedProxies = properties.getTrustedProxies().stream()
                .map(ClientAddressResolver::parseTrustedProxy)
                .toList();
    }

    public String resolve(HttpServletRequest request) {
        byte[] peer = parseAddress(request.getRemoteAddr());
        if (peer == null) {
            return "unknown";
        }
        if (!isTrusted(peer)) {
            return format(peer);
        }

        String forwarded = request.getHeader("X-Forwarded-For");
        if (forwarded == null || forwarded.isBlank()) {
            return format(peer);
        }
        String[] hops = forwarded.split(",", -1);
        for (int index = hops.length - 1; index >= 0; index--) {
            byte[] hop = parseAddress(hops[index]);
            if (hop == null) {
                return format(peer);
            }
            if (!isTrusted(hop)) {
                return format(hop);
            }
        }
        return format(peer);
    }

    private boolean isTrusted(byte[] address) {
        for (TrustedProxy proxy : trustedProxies) {
            if (proxy.matches(address)) {
                return true;
            }
        }
        return false;
    }

    private static TrustedProxy parseTrustedProxy(String value) {
        String[] parts = value.trim().split("/", -1);
        if (parts.length > 2) {
            throw new IllegalArgumentException("Invalid trusted proxy: " + value);
        }
        byte[] address = parseAddress(parts[0]);
        if (address == null) {
            throw new IllegalArgumentException("Trusted proxies must be numeric IP addresses or CIDRs");
        }
        int prefix = parts.length == 1 ? address.length * 8 : Integer.parseInt(parts[1]);
        if (prefix < 0 || prefix > address.length * 8) {
            throw new IllegalArgumentException("Invalid trusted proxy prefix: " + value);
        }
        return new TrustedProxy(address, prefix);
    }

    private static byte[] parseAddress(String value) {
        if (value == null) {
            return null;
        }
        String candidate = value.trim();
        int zone = candidate.indexOf('%');
        if (zone >= 0) {
            candidate = candidate.substring(0, zone);
        }
        if (candidate.indexOf(':') >= 0) {
            try {
                return normalize(InetAddress.getByName(candidate).getAddress());
            } catch (UnknownHostException ex) {
                return null;
            }
        }
        String[] octets = candidate.split("\\.", -1);
        if (octets.length != 4) {
            return null;
        }
        byte[] address = new byte[4];
        try {
            for (int index = 0; index < octets.length; index++) {
                int octet = Integer.parseInt(octets[index]);
                if (octet < 0 || octet > 255) {
                    return null;
                }
                address[index] = (byte) octet;
            }
        } catch (NumberFormatException ex) {
            return null;
        }
        return address;
    }

    private static byte[] normalize(byte[] address) {
        if (address.length == 16) {
            boolean mapped = true;
            for (int index = 0; index < 10; index++) {
                mapped &= address[index] == 0;
            }
            mapped &= address[10] == (byte) 0xff && address[11] == (byte) 0xff;
            if (mapped) {
                return Arrays.copyOfRange(address, 12, 16);
            }
        }
        return address;
    }

    private static String format(byte[] address) {
        try {
            return InetAddress.getByAddress(address).getHostAddress();
        } catch (UnknownHostException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private record TrustedProxy(byte[] address, int prefix) {
        boolean matches(byte[] candidate) {
            if (candidate.length != address.length) {
                return false;
            }
            int fullBytes = prefix / 8;
            int remainingBits = prefix % 8;
            for (int index = 0; index < fullBytes; index++) {
                if (candidate[index] != address[index]) {
                    return false;
                }
            }
            if (remainingBits == 0) {
                return true;
            }
            int mask = 0xff << (8 - remainingBits);
            return (candidate[fullBytes] & mask) == (address[fullBytes] & mask);
        }
    }
}
