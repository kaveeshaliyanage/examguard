"""Governed metadata for consented research and external benchmarks."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from ..schemas import StrictModel

Label = Literal["POSITIVE", "NEGATIVE", "INSUFFICIENT", "UNRESOLVED"]
IntendedUse = Literal["SYNTHETIC_REGRESSION", "PUBLIC_BENCHMARK", "MOCK_STUDY", "CONSENTED_PILOT"]

FORBIDDEN_FIELDS = {
    "email",
    "studentid",
    "password",
    "token",
    "apikey",
    "url",
    "pagecontent",
    "keystrokes",
    "clipboard",
    "screenshot",
    "webcam",
    "microphone",
    "audio",
    "identityphoto",
    "devicefingerprint",
    "grade",
    "discipline",
}


def validate_no_forbidden_fields(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).replace("_", "").replace("-", "").lower()
            if normalized in FORBIDDEN_FIELDS:
                raise ValueError(f"forbidden research field: {key}")
            validate_no_forbidden_fields(item)
    elif isinstance(value, list):
        for item in value:
            validate_no_forbidden_fields(item)


class ConsentRecord(StrictModel):
    consentId: str
    studyId: str
    scope: Literal["RESEARCH", "PILOT"]
    ethicsApprovalId: str
    grantedAt: datetime
    retentionUntil: datetime
    withdrawnAt: datetime | None = None

    @model_validator(mode="after")
    def _validate_dates(self) -> "ConsentRecord":
        if self.retentionUntil <= self.grantedAt:
            raise ValueError("retentionUntil must be after grantedAt")
        if self.withdrawnAt is not None and self.withdrawnAt < self.grantedAt:
            raise ValueError("withdrawnAt must not precede grantedAt")
        return self


class CohortRecord(StrictModel):
    cohortId: str
    studyId: str
    splitGroupId: str
    source: str
    license: str
    assignedSplit: Literal["TRAIN", "VALIDATION", "TEST", "EXTERNAL"] | None = None


class ResearchUnit(StrictModel):
    unitId: str
    kind: Literal["PAIR", "INCIDENT", "AUTHORSHIP"]
    cohortId: str
    candidateGroupId: str
    authorId: str | None = None
    # Broad, voluntary, evaluation-only subgroup fields; never inferred. Use None when unknown.
    language: str | None = None
    subject: str | None = None
    questionType: str | None = None
    answerLengthBand: str | None = None
    substantiveQuestions: int | None = Field(default=None, ge=0)
    revisionAvailable: bool | None = None
    semanticAvailable: bool | None = None
    coverageBand: str | None = None
    extensionConnected: bool | None = None
    source: str
    license: str
    scorable: bool = True
    exclusionReason: str | None = None

    @model_validator(mode="after")
    def _validate_scorability(self) -> "ResearchUnit":
        if not self.scorable and not self.exclusionReason:
            raise ValueError("unscorable units require an exclusionReason")
        return self


class ReviewerLabel(StrictModel):
    labelId: str
    unitId: str
    reviewerId: str
    codebookVersion: str
    label: Label
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    rationaleCode: str | None = None
    blinded: bool = True
    ratedAt: datetime


class Adjudication(StrictModel):
    unitId: str
    finalLabel: Label
    adjudicatorIds: list[str] = Field(min_length=1)
    method: str
    rationaleCode: str | None = None
    adjudicatedAt: datetime


class ResearchManifest(StrictModel):
    datasetId: str
    schemaVersion: Literal["1.0"] = "1.0"
    intendedUse: IntendedUse
    source: str
    license: str
    datasetVersion: str
    parentDatasetId: str | None = None
    codeCommit: str | None = None
    featureOrder: list[str] = Field(default_factory=list)
    featureOrderHash: str | None = None
    configHash: str | None = None
    splitSha256: str | None = None
    groupFields: list[str] = Field(default_factory=list)
    rowCount: int = Field(ge=0)
    positiveCount: int = Field(ge=0)
    scorableCount: int = Field(default=0, ge=0)
    unscorableCount: int = Field(default=0, ge=0)
    exclusionReasons: dict[str, int] = Field(default_factory=dict)
    semanticBackend: str | None = None
    semanticModel: str | None = None
    scoreCaps: dict[str, float] = Field(default_factory=dict)
    sha256: str
    generatedAt: datetime
    warning: str

    @model_validator(mode="after")
    def _validate_counts(self) -> "ResearchManifest":
        if self.positiveCount > self.rowCount:
            raise ValueError("positiveCount cannot exceed rowCount")
        if self.scorableCount + self.unscorableCount != self.rowCount:
            raise ValueError("scorable and unscorable counts must sum to rowCount")
        return self
