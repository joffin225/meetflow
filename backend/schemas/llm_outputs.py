"""Schemas the LLM must return. Kept flat and simple so small local models produce them reliably.
Ollama enforces them with grammar-constrained decoding; Pydantic validates them again on our side."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LLMTopic(BaseModel):
    topic: str
    summary: str
    source_segments: list[str] = Field(default_factory=list)


class LLMRisk(BaseModel):
    issue: str
    impact: str | None = None
    mitigation: str | None = None
    source_segments: list[str] = Field(default_factory=list)


class LLMOpenQuestion(BaseModel):
    question: str
    responsible: str | None = None
    source_segments: list[str] = Field(default_factory=list)


class LLMMinutes(BaseModel):
    title: str
    executive_summary: str
    objectives: list[str] = Field(default_factory=list)
    discussion_topics: list[LLMTopic] = Field(default_factory=list)
    important_observations: list[str] = Field(default_factory=list)
    key_outcomes: list[str] = Field(default_factory=list)
    unresolved_issues: list[str] = Field(default_factory=list)
    risks: list[LLMRisk] = Field(default_factory=list)
    open_questions: list[LLMOpenQuestion] = Field(default_factory=list)


class LLMDecision(BaseModel):
    description: str
    category: Literal["decision", "proposal"]
    certainty: Literal["confirmed", "uncertain"]
    decided_by: str | None = None
    evidence_segments: list[str] = Field(default_factory=list)
    supporting_quote: str | None = None


class LLMDecisions(BaseModel):
    decisions: list[LLMDecision] = Field(default_factory=list)


class LLMAction(BaseModel):
    description: str
    owner: str | None = None
    owner_speaker_id: str | None = None
    mentioned_by_speaker_id: str | None = None
    deadline_expression: str | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    commitment_status: Literal["accepted", "proposed", "unclear"] = "unclear"
    statement_type: Literal["explicit", "inferred"] = "explicit"
    depends_on: list[int] = Field(default_factory=list)
    evidence_segments: list[str] = Field(default_factory=list)
    supporting_quote: str | None = None
    confidence: float = Field(default=0.5, ge=0, le=1)


class LLMActions(BaseModel):
    action_items: list[LLMAction] = Field(default_factory=list)


class LLMWorkstream(BaseModel):
    name: str
    description: str | None = None
    task_ids: list[str] = Field(default_factory=list)


class LLMDependency(BaseModel):
    task_id: str
    depends_on: str
    rationale: str | None = None


class LLMMilestone(BaseModel):
    name: str
    task_id: str
    rationale: str | None = None


class LLMRecommendedTask(BaseModel):
    description: str
    rationale: str | None = None
    suggested_workstream: str | None = None


class LLMRoadmap(BaseModel):
    workstreams: list[LLMWorkstream] = Field(default_factory=list)
    inferred_dependencies: list[LLMDependency] = Field(default_factory=list)
    milestones: list[LLMMilestone] = Field(default_factory=list)
    recommended_tasks: list[LLMRecommendedTask] = Field(default_factory=list)
    missing_prerequisites: list[str] = Field(default_factory=list)
