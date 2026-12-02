package com.examguard.exam;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/** {@code POST} rather than {@code DELETE} so the confirmation body survives every proxy. */
@RestController
public class ExamErasureController {

    private final ExamErasureService erasureService;

    public ExamErasureController(ExamErasureService erasureService) {
        this.erasureService = erasureService;
    }

    @PostMapping("/api/exams/{examId}/erase")
    public ExamErasureService.ErasureResult erase(Authentication authentication, @PathVariable Long examId,
                                                  @Valid @RequestBody EraseRequest request) {
        return erasureService.erase(authentication, examId, request.confirmCode());
    }

    public record EraseRequest(@NotBlank @Size(max = 64) String confirmCode) {
    }
}
