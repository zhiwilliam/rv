from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SearchTask(BaseModel):
    task_id: str
    capability: str
    objective: str
    idempotency_key: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    required_fields: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(
        default_factory=lambda: {"max_browse_tasks": 4, "max_wall_time_sec": 180, "allow_web": True}
    )
    priority: str = "normal"


class SearchResult(BaseModel):
    task_id: str
    status: str
    capability: str
    answers: dict[str, Any] = Field(default_factory=dict)
    field_status: dict[str, str] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    conflicts: list[Any] = Field(default_factory=list)
    followups_suggested: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
