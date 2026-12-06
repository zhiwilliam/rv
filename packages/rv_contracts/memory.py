from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class MemoryItem(BaseModel):
    memory_id: str
    agent: str
    kind: str
    title: str
    content: dict[str, Any] = Field(default_factory=dict)
    capability_tags: list[str] = Field(default_factory=list)
    score: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    expires_at: str | None = None
