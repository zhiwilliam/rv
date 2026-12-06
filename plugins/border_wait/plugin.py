"""Capability plugin: border_wait."""

from __future__ import annotations

from typing import Any


def on_trip_init(brief: dict[str, Any]) -> list[dict[str, Any]]:
    """Return SearchTask/ToolCall-shaped dicts to fan out after trip ingest."""
    return []


def on_route_ready(route: dict[str, Any]) -> list[dict[str, Any]]:
    """Return tasks once a draft route exists (corridor-dependent work)."""
    return []


def on_finalize(plan: dict[str, Any]) -> dict[str, Any]:
    """Validate plan before present; return {ok, notes, blocked?}."""
    return {"ok": True, "notes": []}
