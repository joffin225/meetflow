"""Request/response schemas for the REST API."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- projects ----------
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None


class ProjectOut(ORM):
    id: str
    name: str
    description: str | None
    is_system: bool
    created_at: datetime


class ProjectDetail(ProjectOut):
    meeting_count: int = 0
    task_counts: dict[str, int] = Field(default_factory=dict)
    participants: list[dict] = Field(default_factory=list)


class ParticipantIn(BaseModel):
    name: str
    role: str | None = None


# ---------- meetings ----------
class MeetingOut(ORM):
    id: str
    project_id: str
    title: str
    kind: str
    meeting_date: date | None
    original_filename: str | None
    media_format: str | None
    media_type: str | None
    duration_s: float | None
    size_bytes: int | None
    language: str | None
    detected_language: str | None
    num_speakers: int | None
    min_speakers: int | None
    max_speakers: int | None
    status: str
    stage_status: dict[str, Any]
    warnings: list[str]
    error: str | None
    media_deleted: bool
    created_at: datetime


class ProcessRequest(BaseModel):
    auto_continue: bool = False
    force: bool = False


class JobOut(ORM):
    id: str
    job_type: str
    meeting_id: str | None
    project_id: str | None
    status: str
    current_stage: str | None
    progress: float
    message: str | None
    stages: dict[str, Any]
    params: dict[str, Any]
    error: str | None
    retry_of: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class MeetingStatus(BaseModel):
    meeting: MeetingOut
    latest_job: JobOut | None


# ---------- transcripts ----------
class SegmentOut(ORM):
    segment_id: str
    speaker_id: str
    start_time: float
    end_time: float
    text: str
    language: str | None
    confidence: float | None
    is_corrected: bool
    version: int


class SpeakerOut(ORM):
    speaker_id: str
    display_name: str | None
    participant_name: str | None
    confirmed: bool
    speech_seconds: float


class TranscriptVersionOut(ORM):
    version: int
    kind: str
    created_by: str
    note: str | None
    asr_model: str | None
    diarization_model: str | None
    language: str | None
    created_at: datetime


class TranscriptOut(BaseModel):
    meeting_id: str
    version: TranscriptVersionOut
    versions: list[TranscriptVersionOut]
    speakers: list[SpeakerOut]
    segments: list[SegmentOut]


class SegmentEdit(BaseModel):
    segment_id: str
    text: str | None = None
    speaker_id: str | None = None


class TranscriptCorrection(BaseModel):
    edits: list[SegmentEdit]
    note: str | None = None


class SpeakerMappingIn(BaseModel):
    speaker_id: str
    display_name: str | None = None
    participant_name: str | None = None
    confirmed: bool = False


# ---------- minutes / decisions ----------
class MinutesOut(BaseModel):
    meeting_id: str
    version: int
    created_by: str
    approved: bool
    content: dict[str, Any]
    decisions: list[dict[str, Any]]
    versions: list[int]


class MinutesUpdate(BaseModel):
    content: dict[str, Any]


class DecisionUpdate(BaseModel):
    description: str | None = None
    category: Literal["decision", "proposal"] | None = None
    status: Literal["confirmed", "uncertain", "rejected"] | None = None
    decided_by: str | None = None


# ---------- actions ----------
class ActionOut(ORM):
    id: str
    meeting_id: str
    project_id: str
    description: str
    owner_name: str
    owner_speaker_id: str | None
    owner_status: str
    mentioned_by_speaker_id: str | None
    deadline_expression: str | None
    deadline_date: date | None
    deadline_status: str
    priority: str
    commitment_status: str
    statement_type: str
    status: str
    execution_status: str
    dependencies: list[str]
    evidence: dict[str, Any]
    confidence: float | None
    flags: list[str]
    duplicate_of: str | None
    related_task_id: str | None
    proposed_changes: dict[str, Any]
    origin: str
    is_human_edited: bool
    created_at: datetime
    updated_at: datetime


class ActionCreate(BaseModel):
    description: str
    owner_name: str | None = None
    deadline_date: date | None = None
    deadline_expression: str | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    evidence_segment_ids: list[str] = Field(default_factory=list)


class ActionUpdate(BaseModel):
    description: str | None = None
    owner_name: str | None = None
    deadline_date: date | None = None
    clear_deadline: bool = False
    priority: Literal["high", "medium", "low"] | None = None
    dependencies: list[str] | None = None
    reason: str | None = None


class ActionDecision(BaseModel):
    reason: str | None = None
    approved_by: str = "user"


class MergeRequest(BaseModel):
    target_id: str
    source_ids: list[str]
    apply_changes: bool = True
    reason: str | None = None


class TaskStatusUpdate(BaseModel):
    execution_status: Literal["todo", "in_progress", "blocked", "done"]
    reason: str | None = None


class HistoryOut(ORM):
    task_id: str
    field: str
    old_value: str | None
    new_value: str | None
    changed_by: str
    meeting_id: str | None
    reason: str | None
    changed_at: datetime


# ---------- roadmaps ----------
class RoadmapGenerate(BaseModel):
    project_id: str


class RoadmapOut(ORM):
    id: str
    project_id: str
    version: int
    content: dict[str, Any]
    validation: dict[str, Any]
    validation_status: str
    created_by: str
    created_at: datetime
    approved_at: datetime | None


class RoadmapEdit(BaseModel):
    workstreams: list[dict[str, Any]] | None = None  # [{name, description, task_ids}]
    dependencies: list[dict[str, Any]] | None = None  # [{task_id, depends_on, kind, rationale}]
    milestones: list[dict[str, Any]] | None = None


# ---------- system ----------
class ConfigUpdate(BaseModel):
    asr: dict[str, Any] | None = None
    diarization: dict[str, Any] | None = None
    llm: dict[str, Any] | None = None
    embeddings: dict[str, Any] | None = None
