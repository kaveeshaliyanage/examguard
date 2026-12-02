package com.examguard.privacy;

import com.examguard.domain.Attempt;
import com.examguard.repo.AttemptRepository;
import com.examguard.service.AccessService;
import com.examguard.service.AuditService;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;
import java.util.Map;

/** Deletion workflows for identity photos. Owners and administrators only; every deletion is audited. */
@RestController
@RequestMapping("/api/exams/{examId}")
public class IdentityPhotoController {

    private final IdentityPhotoService photos;
    private final AttemptRepository attemptRepository;
    private final AccessService accessService;
    private final AuditService auditService;

    public IdentityPhotoController(IdentityPhotoService photos, AttemptRepository attemptRepository,
                                   AccessService accessService, AuditService auditService) {
        this.photos = photos;
        this.attemptRepository = attemptRepository;
        this.accessService = accessService;
        this.auditService = auditService;
    }

    @DeleteMapping("/attempts/{attemptId}/photo")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    @Transactional
    public void deleteOne(Authentication auth, @PathVariable Long examId, @PathVariable Long attemptId) {
        accessService.requireExamOwner(auth, examId);
        Attempt attempt = attemptRepository.findById(attemptId)
                .filter(found -> found.getExam().getId().equals(examId))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Attempt not found"));
        // Read everything the audit needs first: the bulk delete clears the persistence context.
        String candidateCode = attempt.getCandidate().getCode();
        if (photos.delete(List.of(attempt.getId())) == 0) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "No identity photo is stored for this attempt");
        }
        auditService.record(accessService.currentUser(auth), examId, "IDENTITY_PHOTO_DELETED", "ATTEMPT",
                attemptId, Map.of("candidate", candidateCode));
    }

    @DeleteMapping("/photos")
    @Transactional
    public DeletedPhotos deleteAll(Authentication auth, @PathVariable Long examId) {
        accessService.requireExamOwner(auth, examId);
        List<Long> attemptIds = photos.attemptIdsForExam(examId);
        int deleted = photos.delete(attemptIds);
        auditService.record(accessService.currentUser(auth), examId, "IDENTITY_PHOTOS_DELETED", "EXAM", examId,
                Map.of("deleted", deleted));
        return new DeletedPhotos(deleted);
    }

    public record DeletedPhotos(int deleted) {
    }
}
