from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BrowseViewport(BaseModel):
    width: int = 1280
    height: int = 800


class BrowseLimits(BaseModel):
    max_steps: int = 15
    timeout_sec: int = 180
    max_fail_streak: int = 3


class BrowseTask(BaseModel):
    browse_id: str
    start_url: str
    goal: str
    extract_schema: dict[str, Any] = Field(default_factory=dict)
    allowed_actions: list[str] = Field(
        default_factory=lambda: [
            "click",
            "type",
            "scroll",
            "wait",
            "navigate",
            "press_key",
            "hover",
            "extract",
            "finish",
            "escalate_human",
            "pause_for_login",
        ]
    )
    allowed_domains: list[str] = Field(default_factory=list)
    limits: BrowseLimits = Field(default_factory=BrowseLimits)
    viewport: BrowseViewport = Field(default_factory=BrowseViewport)
    human_hints: dict[str, Any] = Field(default_factory=dict)


class EffectStats(BaseModel):
    steps: int = 0
    unchanged_steps: int = 0
    escalations: int = 0


class BrowseResult(BaseModel):
    browse_id: str
    status: str
    final_url: str | None = None
    extracted: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)
    effect_stats: EffectStats = Field(default_factory=EffectStats)
    resume_handle: str | None = None
    steps_taken: int = 0
    error: str | None = None
    canvas_post: dict[str, Any] | None = None
