from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


HookupLevel = Literal[
    "any",
    "none_boondock",
    "dump_water_only",
    "electric_only",
    "water_electric",
    "full_hookup",
]


class ArrivalWindow(BaseModel):
    earliest_local: str | None = None
    latest_local: str | None = None
    hard: bool = False


class DailyDrivePrefs(BaseModel):
    max_hours: float | None = 5.0
    max_distance_km: float | None = None
    avoid_night_driving: bool = True


class HookupPrefs(BaseModel):
    level: HookupLevel = "any"
    amps: str | None = None
    must_have: list[str] = Field(default_factory=list)


class SiteStylePrefs(BaseModel):
    allow_boondock: bool = True
    allow_private_campground: bool = True
    allow_public_park: bool = True
    allow_uncertain_policy_stops: bool = False


class OvernightBudget(BaseModel):
    currency: str = "USD"
    per_night_max: float | None = None


class OvernightPreferences(BaseModel):
    """User overnight/stop preferences — inputs for Planner LLM, not hardcoded rules."""

    arrival_window: ArrivalWindow = Field(default_factory=ArrivalWindow)
    daily_drive: DailyDrivePrefs = Field(default_factory=DailyDrivePrefs)
    hookup: HookupPrefs = Field(default_factory=HookupPrefs)
    site_style: SiteStylePrefs = Field(default_factory=SiteStylePrefs)
    budget: OvernightBudget = Field(default_factory=OvernightBudget)
    notes: str = ""


class DayLegPlan(BaseModel):
    """LLM-proposed day segment (intent), before POI evidence is gathered."""

    day_index: int
    from_label: str
    to_label: str
    target_drive_hours: float | None = None
    arrive_by_local: str | None = None
    overnight_needed: bool = True
    service_needs: list[str] = Field(default_factory=list)
    search_hints: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""


class PlannerOrchestration(BaseModel):
    """Structured plan emitted by Planner LLM — executable as TaskGraph ops."""

    thought: str = ""
    day_legs: list[DayLegPlan] = Field(default_factory=list)
    tasks: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Each: {task_id, kind, capability?, tool?, args?, depends_on?, priority?, reason}",
    )
    open_questions: list[str] = Field(default_factory=list)
    risk_notes: list[str] = Field(default_factory=list)
