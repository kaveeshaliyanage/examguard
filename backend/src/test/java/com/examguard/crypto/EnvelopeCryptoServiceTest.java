package com.examguard.crypto;

import org.junit.jupiter.api.Test;

import java.util.Base64;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class EnvelopeCryptoServiceTest {

    private static final String KEY = Base64.getEncoder().encodeToString(new byte[32]);

    @Test
    void encryptsWithFreshEnvelopesAndRoundTrips() {
        EnvelopeCryptoService crypto = new EnvelopeCryptoService(KEY, "", "test-v1");
        String plaintext = "PIN: 482913\nrecipient: student@example.edu";

        EnvelopeCryptoService.EncryptedPayload first = crypto.encrypt(plaintext);
        EnvelopeCryptoService.EncryptedPayload second = crypto.encrypt(plaintext);

        assertThat(first.keyId()).isEqualTo("test-v1");
        assertThat(first.ciphertext()).isNotEqualTo(second.ciphertext());
        assertThat(new String(first.ciphertext(), java.nio.charset.StandardCharsets.UTF_8))
                .doesNotContain("482913", "student@example.edu");
        assertThat(crypto.decrypt(first)).isEqualTo(plaintext);
        assertThat(crypto.decrypt(second)).isEqualTo(plaintext);
    }

    @Test
    void rejectsTamperingTruncationAndWrongKeys() {
        EnvelopeCryptoService crypto = new EnvelopeCryptoService(KEY, "", "test-v1");
        EnvelopeCryptoService.EncryptedPayload payload = crypto.encrypt("sensitive payload");

        byte[] tampered = payload.ciphertext().clone();
        tampered[tampered.length - 1] ^= 1;
        assertThatThrownBy(() -> crypto.decrypt(
                new EnvelopeCryptoService.EncryptedPayload(payload.keyId(), tampered)))
                .isInstanceOf(IllegalStateException.class);

        byte[] truncated = java.util.Arrays.copyOf(payload.ciphertext(), payload.ciphertext().length - 20);
        assertThatThrownBy(() -> crypto.decrypt(
                new EnvelopeCryptoService.EncryptedPayload(payload.keyId(), truncated)))
                .isInstanceOf(IllegalStateException.class);

        assertThatThrownBy(() -> crypto.decrypt(
                new EnvelopeCryptoService.EncryptedPayload("other-key", payload.ciphertext())))
                .isInstanceOf(IllegalStateException.class);

        byte[] differentKey = new byte[32];
        differentKey[0] = 1;
        EnvelopeCryptoService wrongKey = new EnvelopeCryptoService(
                Base64.getEncoder().encodeToString(differentKey), "", "test-v1");
        assertThatThrownBy(() -> wrongKey.decrypt(payload)).isInstanceOf(IllegalStateException.class);
    }

    @Test
    void refusesInvalidConfiguration() {
        assertThatThrownBy(() -> new EnvelopeCryptoService("not-base64", "", "v1"))
                .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> new EnvelopeCryptoService(
                Base64.getEncoder().encodeToString(new byte[16]), "", "v1"))
                .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> new EnvelopeCryptoService(KEY, "", "bad key"))
                .isInstanceOf(IllegalStateException.class);
    }

    @Test
    void purposeIsBoundIntoTheCiphertextSoPayloadsCannotBeSwapped() {
        EnvelopeCryptoService crypto = new EnvelopeCryptoService(KEY, "", "test-v1");
        EnvelopeCryptoService.EncryptedPayload photo = crypto.encrypt("data:image/jpeg;base64,AAAA", "identity-photo");
        EnvelopeCryptoService.EncryptedPayload outbox = crypto.encrypt("PIN: 123456");

        assertThat(crypto.decrypt(photo, "identity-photo")).isEqualTo("data:image/jpeg;base64,AAAA");
        assertThat(crypto.decrypt(outbox, EnvelopeCryptoService.OUTBOX_PURPOSE)).isEqualTo("PIN: 123456");
        assertThatThrownBy(() -> crypto.decrypt(photo)).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> crypto.decrypt(outbox, "identity-photo")).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> crypto.encrypt("x", "Bad Purpose")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void retiredKeysStillDecryptButNewCiphertextUsesTheActiveKey() {
        String oldKey = Base64.getEncoder().encodeToString(new byte[32]);
        byte[] newBytes = new byte[32];
        java.util.Arrays.fill(newBytes, (byte) 7);
        String newKey = Base64.getEncoder().encodeToString(newBytes);
        EnvelopeCryptoService before = new EnvelopeCryptoService(oldKey, "", "v1");
        EnvelopeCryptoService.EncryptedPayload queued = before.encrypt("queued before rotation", "identity-photo");

        EnvelopeCryptoService after = new EnvelopeCryptoService(newKey, "", "v2", "v1:" + oldKey, "");
        assertThat(after.activeKeyId()).isEqualTo("v2");
        assertThat(after.knownKeyIds()).containsExactlyInAnyOrder("v1", "v2");
        assertThat(after.decrypt(queued, "identity-photo")).isEqualTo("queued before rotation");
        assertThat(after.encrypt("fresh", "identity-photo").keyId()).isEqualTo("v2");

        EnvelopeCryptoService forgotten = new EnvelopeCryptoService(newKey, "", "v2");
        assertThatThrownBy(() -> forgotten.decrypt(queued, "identity-photo")).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> new EnvelopeCryptoService(newKey, "", "v2", "v2:" + oldKey, ""))
                .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> new EnvelopeCryptoService(newKey, "", "v2", "no-colon", ""))
                .isInstanceOf(IllegalStateException.class);
    }
}
