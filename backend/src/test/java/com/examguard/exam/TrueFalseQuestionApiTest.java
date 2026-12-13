package com.examguard.exam;

import com.examguard.domain.Exam;
import com.examguard.domain.ExamStatus;
import com.examguard.domain.Role;
import com.examguard.domain.User;
import com.examguard.support.ApiTestBase;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class TrueFalseQuestionApiTest extends ApiTestBase {

    @Test
    void authoringUiPayloadWithTrueKeyIsAccepted() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, code(), ExamStatus.DRAFT);

        // Exactly what QuestionFields.tsx sends for a new true/false question.
        create(owner, exam, Map.of("prompt", "TCP opens with a three-way handshake.", "type", "TRUE_FALSE",
                "points", 1, "maxWords", 250, "content", Map.of(),
                "answerKey", Map.of("selectedKeys", List.of("TRUE"))))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.answerKey.selectedKeys[0]").value("TRUE"));
    }

    @Test
    void legacyLetterKeyIsStoredAsCanonicalFalse() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, code(), ExamStatus.DRAFT);

        create(owner, exam, Map.of("prompt", "UDP retransmits lost datagrams.", "type", "TRUE_FALSE",
                "points", 1, "answerKey", Map.of("selectedKeys", List.of("B"))))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.answerKey.selectedKeys[0]").value("FALSE"));
    }

    @Test
    void anythingElseIsRejected() throws Exception {
        User owner = staff(Role.LECTURER);
        Exam exam = exam(owner, code(), ExamStatus.DRAFT);

        create(owner, exam, Map.of("prompt", "Ambiguous", "type", "TRUE_FALSE", "points", 1,
                "answerKey", Map.of("selectedKeys", List.of("TRUE", "FALSE"))))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.message").value("True/false questions need exactly one of the keys TRUE or FALSE"));
    }

    private org.springframework.test.web.servlet.ResultActions create(User owner, Exam exam, Map<String, Object> body)
            throws Exception {
        return mvc.perform(post("/api/exams/" + exam.getId() + "/questions")
                .header("Authorization", bearer(owner))
                .contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsString(body)));
    }

    private String code() {
        return "TF-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase();
    }
}
