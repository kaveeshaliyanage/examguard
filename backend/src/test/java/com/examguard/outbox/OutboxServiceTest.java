package com.examguard.outbox;

import com.examguard.crypto.EnvelopeCryptoService;
import com.examguard.domain.OutboxEvent;
import com.examguard.repo.OutboxEventRepository;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest
class OutboxServiceTest {

    @Autowired
    private OutboxEventRepository repository;
    @Autowired
    private EnvelopeCryptoService crypto;
    @Autowired
    private OutboxService service;
    @Autowired
    private PlatformTransactionManager transactionManager;

    @AfterEach
    void cleanUp() {
        repository.deleteAll();
    }

    @Test
    void enqueueIsIdempotentAndStoresOnlyCiphertext() {
        String key = "logical-" + UUID.randomUUID();
        OutboxEvent first = service.enqueue("EXAM", 91L, "EXAM_PIN_EMAIL", key,
                "student@example.edu", "PIN: 123456");
        OutboxEvent second = service.enqueue("EXAM", 91L, "EXAM_PIN_EMAIL", key,
                "student@example.edu", "PIN: 123456");

        assertThat(second.getId()).isEqualTo(first.getId());
        assertThat(repository.count()).isEqualTo(1);
        OutboxEvent stored = repository.findById(first.getId()).orElseThrow();
        assertThat(stored.getPayloadCiphertext()).isNotEqualTo("PIN: 123456".getBytes());
        assertThat(new String(stored.getPayloadCiphertext(), java.nio.charset.StandardCharsets.UTF_8))
                .doesNotContain("123456", "student@example.edu");
        assertThat(crypto.decrypt(new EnvelopeCryptoService.EncryptedPayload(
                stored.getKeyId(), stored.getPayloadCiphertext()))).isEqualTo("PIN: 123456");
    }

    @Test
    void onlyOneWorkerCanAtomicallyClaimADueEvent() throws Exception {
        OutboxEvent event = enqueue("claim");
        OutboxService otherWorker = worker(8, 1_000);
        ExecutorService executor = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch start = new CountDownLatch(1);
        Callable<List<OutboxEvent>> claim = () -> {
            ready.countDown();
            start.await();
            return inTransaction(() -> service.claimDue(Instant.now()));
        };
        Callable<List<OutboxEvent>> otherClaim = () -> {
            ready.countDown();
            start.await();
            return inTransaction(() -> otherWorker.claimDue(Instant.now()));
        };
        try {
            Future<List<OutboxEvent>> first = executor.submit(claim);
            Future<List<OutboxEvent>> second = executor.submit(otherClaim);
            assertThat(ready.await(5, TimeUnit.SECONDS)).isTrue();
            start.countDown();
            List<OutboxEvent> firstClaims = first.get(10, TimeUnit.SECONDS);
            List<OutboxEvent> secondClaims = second.get(10, TimeUnit.SECONDS);

            assertThat(firstClaims.size() + secondClaims.size()).isEqualTo(1);
            assertThat(firstClaims.isEmpty() ? secondClaims : firstClaims)
                    .extracting(OutboxEvent::getId)
                    .containsExactly(event.getId());
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void expiredLeasesRecoverAndStaleWorkersCannotFinalizeThem() {
        OutboxEvent event = enqueue("lease");
        Instant now = Instant.now().truncatedTo(ChronoUnit.MICROS);
        List<OutboxEvent> firstClaim = service.claimDue(now);
        assertThat(firstClaim).extracting(OutboxEvent::getId).containsExactly(event.getId());
        OutboxEvent firstWorkerClaim = firstClaim.get(0);

        OutboxService replacement = worker(8, 1_000);
        Instant leaseUntil = firstWorkerClaim.getNextAttemptAt();
        assertThat(inTransaction(() -> replacement.claimDue(leaseUntil.minusMillis(1)))).isEmpty();
        List<OutboxEvent> recovered = inTransaction(() -> replacement.claimDue(leaseUntil.plusMillis(1)));
        assertThat(recovered).extracting(OutboxEvent::getId).containsExactly(event.getId());

        assertThat(inTransaction(() -> service.markSent(firstWorkerClaim))).isFalse();
        assertThat(inTransaction(() -> replacement.markSent(recovered.get(0)))).isTrue();
        OutboxEvent stored = repository.findById(event.getId()).orElseThrow();
        assertThat(stored.getStatus()).isEqualTo(OutboxStatus.SENT);
        assertThat(stored.getPayloadCiphertext()).isNull();
        assertThat(stored.getKeyId()).isNull();
    }

    @Test
    void failuresBackOffAutomaticallyAndDeadLetterAfterTheAttemptBudget() {
        OutboxService limited = worker(2, 60_000);
        OutboxEvent event = enqueue("retry");
        Instant now = Instant.now();
        OutboxEvent first = inTransaction(() -> limited.claimDue(now)).get(0);

        assertThat(inTransaction(() -> limited.markFailed(first, "smtp failed for secret@example.edu"))).isTrue();
        OutboxEvent failed = repository.findById(event.getId()).orElseThrow();
        assertThat(failed.getStatus()).isEqualTo(OutboxStatus.FAILED);
        assertThat(failed.getAttemptCount()).isEqualTo(1);
        assertThat(failed.getErrorCode()).isEqualTo("HANDLER_ERROR");
        assertThat(failed.getPayloadCiphertext()).isNotNull();
        assertThat(inTransaction(() -> limited.claimDue(failed.getNextAttemptAt().minusMillis(1)))).isEmpty();

        OutboxEvent second = inTransaction(() -> limited.claimDue(failed.getNextAttemptAt())).get(0);
        assertThat(second.getAttemptCount()).isEqualTo(2);
        assertThat(inTransaction(() -> limited.markFailed(second, "SMTP_ERROR"))).isTrue();
        OutboxEvent dead = repository.findById(event.getId()).orElseThrow();
        assertThat(dead.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(dead.getErrorCode()).isEqualTo("SMTP_ERROR");
        assertThat(dead.getPayloadCiphertext()).isNull();
        assertThat(dead.getKeyId()).isNull();
        assertThatThrownBy(() -> inTransaction(() -> limited.retry(dead.getId())))
                .isInstanceOf(ResponseStatusException.class);
    }

    @Test
    void operatorRetryResetsFailedDeliveriesAndRotationSupersedesAllRetryableMail() {
        OutboxService limited = worker(3, 60_000);
        OutboxEvent event = enqueue("supersede");
        OutboxEvent claimed = inTransaction(() -> limited.claimDue(Instant.now())).get(0);
        inTransaction(() -> limited.markFailed(claimed, "SMTP_ERROR"));

        OutboxEvent retried = inTransaction(() -> limited.retry(event.getId()));
        assertThat(retried.getStatus()).isEqualTo(OutboxStatus.PENDING);
        assertThat(retried.getAttemptCount()).isZero();
        assertThat(retried.getPayloadCiphertext()).isNotNull();

        OutboxEvent claimedAgain = inTransaction(() -> limited.claimDue(Instant.now())).get(0);
        inTransaction(() -> limited.markFailed(claimedAgain, "SMTP_ERROR"));
        inTransaction(() -> {
            limited.supersedePending("EXAM", 91L, "EXAM_PIN_EMAIL");
            return null;
        });

        OutboxEvent superseded = repository.findById(event.getId()).orElseThrow();
        assertThat(superseded.getStatus()).isEqualTo(OutboxStatus.DEAD_LETTER);
        assertThat(superseded.getErrorCode()).isEqualTo("SUPERSEDED");
        assertThat(superseded.getPayloadCiphertext()).isNull();
    }

    private OutboxEvent enqueue(String suffix) {
        return service.enqueue("EXAM", 91L, "EXAM_PIN_EMAIL", suffix + "-" + UUID.randomUUID(),
                "student@example.edu", "encrypted test payload");
    }

    private <T> T inTransaction(Supplier<T> action) {
        return new TransactionTemplate(transactionManager).execute(status -> action.get());
    }

    private OutboxService worker(int maxAttempts, long leaseMs) {
        return new OutboxService(repository, crypto, 20, maxAttempts, leaseMs, 60_000, 60_000);
    }
}
