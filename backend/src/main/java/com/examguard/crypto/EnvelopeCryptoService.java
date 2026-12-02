package com.examguard.crypto;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

@Service
public class EnvelopeCryptoService {

    private static final byte VERSION = 1;
    private static final int IV_BYTES = 12;
    private static final int KEY_BYTES = 32;
    private static final int TAG_BITS = 128;
    private static final SecureRandom RANDOM = new SecureRandom();
    /** Purpose of the original outbox payloads; its AAD is unchanged so existing ciphertext still opens. */
    public static final String OUTBOX_PURPOSE = "outbox";

    private final SecretKey masterKey;
    private final String keyId;
    /** Every key that may open ciphertext: the active key plus retired keys kept for decryption only. */
    private final Map<String, SecretKey> keyring;

    public EnvelopeCryptoService(String configuredKey, String keyFile, String keyId) {
        this(configuredKey, keyFile, keyId, "", "");
    }

    /**
     * @param retiredKeys     {@code id:base64[,id:base64...]} of former master keys, accepted for decryption
     *                        only, so rotating {@code OUTBOX_KEY_ID} never strands queued mail or stored photos
     * @param retiredKeysFile the same list read from a restricted file (production Docker secret)
     */
    @Autowired
    public EnvelopeCryptoService(
            @Value("${app.outbox.master-key:}") String configuredKey,
            @Value("${app.outbox.master-key-file:}") String keyFile,
            @Value("${app.outbox.key-id:v1}") String keyId,
            @Value("${app.outbox.retired-keys:}") String retiredKeys,
            @Value("${app.outbox.retired-keys-file:}") String retiredKeysFile) {
        String material = configuredKey == null ? "" : configuredKey.trim();
        if (keyFile != null && !keyFile.isBlank()) {
            material = readFile(keyFile, "outbox master key");
        }
        requireKeyId(keyId);
        this.masterKey = decodeKey(material, "Outbox master key");
        this.keyId = keyId;

        Map<String, SecretKey> keys = new LinkedHashMap<>();
        keys.put(keyId, masterKey);
        String retired = retiredKeys == null ? "" : retiredKeys.trim();
        if (retiredKeysFile != null && !retiredKeysFile.isBlank()) {
            retired = readFile(retiredKeysFile, "retired outbox keys");
        }
        for (String entry : retired.split("[,\\s]+")) {
            if (entry.isBlank()) {
                continue;
            }
            int colon = entry.indexOf(':');
            if (colon <= 0) {
                throw new IllegalStateException("Retired outbox keys must be written as id:base64");
            }
            String id = entry.substring(0, colon);
            requireKeyId(id);
            if (keys.containsKey(id)) {
                throw new IllegalStateException("Retired outbox key ID duplicates another key: " + id);
            }
            keys.put(id, decodeKey(entry.substring(colon + 1), "Retired outbox key " + id));
        }
        this.keyring = Map.copyOf(keys);
    }

    public String activeKeyId() {
        return keyId;
    }

    public Set<String> knownKeyIds() {
        return keyring.keySet();
    }

    private static String readFile(String file, String what) {
        try {
            return Files.readString(Path.of(file), StandardCharsets.UTF_8).trim();
        } catch (IOException ex) {
            throw new IllegalStateException("Could not read the " + what + " file", ex);
        }
    }

    private static void requireKeyId(String id) {
        if (id == null || !id.matches("[A-Za-z0-9._-]{1,64}")) {
            throw new IllegalStateException("Outbox key ID must contain 1-64 letters, digits, dots, underscores or hyphens");
        }
    }

    private static SecretKey decodeKey(String material, String what) {
        byte[] decoded;
        try {
            decoded = Base64.getDecoder().decode(material.trim());
        } catch (IllegalArgumentException ex) {
            throw new IllegalStateException(what + " must be a Base64-encoded 32-byte AES key", ex);
        }
        if (decoded.length != KEY_BYTES) {
            throw new IllegalStateException(what + " must decode to exactly 32 bytes");
        }
        return new SecretKeySpec(decoded, "AES");
    }

    public EncryptedPayload encrypt(String plaintext) {
        return encrypt(plaintext, OUTBOX_PURPOSE);
    }

    /**
     * Encrypts under the active master key. The purpose is bound into the AAD, so ciphertext made for
     * one purpose (for example an identity photo) cannot be opened as another (an outbox payload).
     */
    public EncryptedPayload encrypt(String plaintext, String purpose) {
        Objects.requireNonNull(plaintext, "plaintext");
        requirePurpose(purpose);
        byte[] dataKey = randomBytes(KEY_BYTES);
        byte[] wrappedIv = randomBytes(IV_BYTES);
        byte[] payloadIv = randomBytes(IV_BYTES);
        byte[] aad = aad(purpose, keyId);
        byte[] wrappedKey = crypt(dataKey, masterKey, wrappedIv, aad, Cipher.ENCRYPT_MODE);
        byte[] ciphertext = crypt(plaintext.getBytes(StandardCharsets.UTF_8),
                new SecretKeySpec(dataKey, "AES"), payloadIv, aad, Cipher.ENCRYPT_MODE);
        byte[] keyIdBytes = keyId.getBytes(StandardCharsets.UTF_8);

        ByteBuffer buffer = ByteBuffer.allocate(1 + 2 + keyIdBytes.length
                + IV_BYTES + wrappedKey.length + IV_BYTES + ciphertext.length);
        buffer.put(VERSION);
        buffer.putShort((short) keyIdBytes.length);
        buffer.put(keyIdBytes);
        buffer.put(wrappedIv);
        buffer.put(wrappedKey);
        buffer.put(payloadIv);
        buffer.put(ciphertext);
        return new EncryptedPayload(keyId, buffer.array());
    }

    public String decrypt(EncryptedPayload payload) {
        return decrypt(payload, OUTBOX_PURPOSE);
    }

    public String decrypt(EncryptedPayload payload, String purpose) {
        Objects.requireNonNull(payload, "payload");
        requirePurpose(purpose);
        ByteBuffer buffer = ByteBuffer.wrap(payload.ciphertext());
        if (buffer.remaining() < 3 || buffer.get() != VERSION) {
            throw new IllegalStateException("Unsupported outbox ciphertext format");
        }
        short keyLength = buffer.getShort();
        if (keyLength <= 0 || keyLength > buffer.remaining()) {
            throw new IllegalStateException("Invalid outbox ciphertext header");
        }
        byte[] keyIdBytes = new byte[keyLength];
        buffer.get(keyIdBytes);
        String embeddedKeyId = new String(keyIdBytes, StandardCharsets.UTF_8);
        SecretKey key = keyring.get(embeddedKeyId);
        if (key == null || !embeddedKeyId.equals(payload.keyId())) {
            throw new IllegalStateException("Outbox payload key ID is not in the configured keyring");
        }
        if (buffer.remaining() < IV_BYTES + KEY_BYTES + 16 + IV_BYTES + 16) {
            throw new IllegalStateException("Truncated outbox ciphertext");
        }

        byte[] aad = aad(purpose, embeddedKeyId);
        byte[] wrappedIv = new byte[IV_BYTES];
        buffer.get(wrappedIv);
        byte[] wrappedKey = new byte[KEY_BYTES + 16];
        buffer.get(wrappedKey);
        byte[] dataKey = crypt(wrappedKey, key, wrappedIv, aad, Cipher.DECRYPT_MODE);
        byte[] payloadIv = new byte[IV_BYTES];
        buffer.get(payloadIv);
        byte[] ciphertext = new byte[buffer.remaining()];
        buffer.get(ciphertext);
        byte[] plaintext = crypt(ciphertext, new SecretKeySpec(dataKey, "AES"), payloadIv,
                aad, Cipher.DECRYPT_MODE);
        return new String(plaintext, StandardCharsets.UTF_8);
    }

    private static byte[] aad(String purpose, String id) {
        return ("examguard-" + purpose + ":" + VERSION + ":" + id).getBytes(StandardCharsets.UTF_8);
    }

    private static void requirePurpose(String purpose) {
        if (purpose == null || !purpose.matches("[a-z][a-z0-9-]{0,31}")) {
            throw new IllegalArgumentException("Encryption purpose must be a short lowercase label");
        }
    }

    private static byte[] crypt(byte[] input, SecretKey key, byte[] iv, byte[] aad, int mode) {
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(mode, key, new GCMParameterSpec(TAG_BITS, iv));
            cipher.updateAAD(aad);
            return cipher.doFinal(input);
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("Outbox cryptographic operation failed", ex);
        }
    }

    private static byte[] randomBytes(int length) {
        byte[] bytes = new byte[length];
        RANDOM.nextBytes(bytes);
        return bytes;
    }

    public record EncryptedPayload(String keyId, byte[] ciphertext) {
    }
}
