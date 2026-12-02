package com.examguard.exam;

import com.examguard.domain.Exam;
import com.examguard.domain.ExamEnrollment;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.repo.ExamEnrollmentRepository;
import com.examguard.repo.OutboxEventRepository;
import com.examguard.support.ApiTestBase;
import com.fasterxml.jackson.databind.JsonNode;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.mail.javamail.JavaMailSender;

import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(properties = {
        "spring.autoconfigure.exclude=org.springframework.boot.autoconfigure.mail.MailSenderAutoConfiguration",
        "app.mail.enabled=true",
        "app.outbox.worker-enabled=false"
})
class PinMailConfigurationTest extends ApiTestBase {

    @Autowired
    private ObjectProvider<JavaMailSender> mailSenders;
    @Autowired
    private ExamEnrollmentRepository enrollmentRepository;
    @Autowired
    private OutboxEventRepository outboxRepository;

    @AfterEach
    void cleanUp() {
        outboxRepository.deleteAll();
    }

    @Test
    void enabledMailWithoutASenderDoesNotQueueUnsendableJobs() throws Exception {
        assertThat(mailSenders.getIfAvailable()).isNull();
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, "OUT-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase(),
                ExamStatus.OPEN);
        ExamEnrollment enrollment = new ExamEnrollment();
        enrollment.setExam(exam);
        enrollment.setEmail("ada@example.edu");
        enrollmentRepository.save(enrollment);

        String body = mvc.perform(post("/api/exams/" + exam.getId() + "/pin")
                        .header("Authorization", bearer(owner)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.queued").value(0))
                .andExpect(jsonPath("$.mailConfigured").value(false))
                .andReturn().getResponse().getContentAsString();
        JsonNode issued = json.readTree(body);

        assertThat(issued.get("pin").asText()).matches("\\d{6}");
        assertThat(issued.get("recipients").asInt()).isEqualTo(1);
        assertThat(outboxRepository.count()).isZero();
        Exam stored = examRepository.findById(exam.getId()).orElseThrow();
        assertThat(stored.getAccessPinHash()).isNotNull();
        assertThat(passwordEncoder.matches(issued.get("pin").asText(), stored.getAccessPinHash())).isTrue();
    }
}
