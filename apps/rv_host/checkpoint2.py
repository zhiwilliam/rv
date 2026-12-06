"""Checkpoint 2: canvas avoid / overnight select → replan_log + route update."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rv_tools.canvas_annotate import apply_canvas_annotation
from rv_tools.route_replan import route_replan_tool

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "artifacts" / "checkpoints"

# Preset trip pack (≈3 min user path): SF → Yosemite corridor + 2 camps
_PRESET_ORIGIN = {"place": "San Francisco, CA", "lat": 37.77, "lng": -122.42}
_PRESET_DEST = {"place": "Yosemite National Park, CA", "lat": 37.75, "lng": -119.59}
_PRESET_COORDS = [
    [37.77, -122.42],
    [37.75, -121.45],
    [37.84, -120.85],
    [37.75, -119.59],
]
_AVOID_RING = [
    [37.80, -121.00],
    [37.80, -120.70],
    [37.90, -120.70],
    [37.90, -121.00],
]
_CAMPS = [
    {
        "id": "camp_upper_pines",
        "name": "Fixture Upper Pines Area",
        "lat": 37.76,
        "lng": -119.61,
        "provider": "demo",
    },
    {
        "id": "camp_crane_flat",
        "name": "Fixture Crane Flat Area",
        "lat": 37.75,
        "lng": -119.80,
        "provider": "demo",
    },
]


def run_checkpoint2() -> dict[str, Any]:
    """
    Automated Checkpoint 2 gate (developer + user-scriptable).

    Steps:
      1. Seed trip with corridor + ≥2 overnight candidates
      2. Annotate avoid polygon → confirmation + replan_log
      3. Select overnight camp → preferred_stop
      4. Demo route_replan → via waypoints / cleared avoid
    """
    trip: dict[str, Any] = {
        "trip_id": "cp2_preset",
        "origin": _PRESET_ORIGIN,
        "destination": _PRESET_DEST,
        "overnight": {"candidates": list(_CAMPS), "notes": ""},
        "spatial_hints": {},
        "replan_log": [],
    }

    steps: list[dict[str, Any]] = []
    passed = True

    # 1) avoid polygon
    a1 = apply_canvas_annotation(
        trip,
        {"kind": "avoid_polygon", "ring": _AVOID_RING, "label": "cp2_fire"},
    )
    trip = a1["trip"]
    ok_avoid = bool(a1.get("ok")) and bool(a1.get("confirmation"))
    ops1 = [e.get("op") for e in (a1.get("replan_log") or [])]
    ok_avoid = ok_avoid and "add_avoid_polygon" in ops1 and trip.get("needs_replan") is True
    steps.append(
        {
            "step": "avoid_polygon",
            "ok": ok_avoid,
            "confirmation": a1.get("confirmation"),
            "ops": ops1,
        }
    )
    passed = passed and ok_avoid

    # 2) select overnight
    camp = _CAMPS[0]
    a2 = apply_canvas_annotation(
        trip,
        {"kind": "select_overnight", "place": camp},
    )
    trip = a2["trip"]
    preferred = (trip.get("overnight") or {}).get("preferred_stop") or {}
    ok_select = (
        bool(a2.get("ok"))
        and preferred.get("name") == camp["name"]
        and "select_overnight" in [e.get("op") for e in (a2.get("replan_log") or [])]
    )
    steps.append(
        {
            "step": "select_overnight",
            "ok": ok_select,
            "confirmation": a2.get("confirmation"),
            "preferred": preferred.get("name"),
        }
    )
    passed = passed and ok_select

    # 3) route replan (demo — no Maps key required)
    replan = route_replan_tool(
        "route_replan",
        {
            "origin": _PRESET_ORIGIN,
            "destination": _PRESET_DEST,
            "base_coords": _PRESET_COORDS,
            "spatial_hints": trip.get("spatial_hints") or {},
            "demo": True,
        },
    )
    answers = replan.get("answers") or {}
    routes = answers.get("routes") or []
    r0 = routes[0] if routes else {}
    ok_replan = (
        replan.get("field_status", {}).get("route") == "found"
        and r0.get("replanned") is True
        and bool(r0.get("via_waypoints"))
        and "cp2_fire" not in (r0.get("avoid_hits_after") or [])
    )
    steps.append(
        {
            "step": "route_replan",
            "ok": ok_replan,
            "via_waypoints": r0.get("via_waypoints"),
            "avoid_hits_before": r0.get("avoid_hits_before"),
            "avoid_hits_after": r0.get("avoid_hits_after"),
            "mode": r0.get("mode"),
        }
    )
    passed = passed and ok_replan

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report_path = ARTIFACTS / f"CP2_{ts}.md"
    report_path.write_text(
        "\n".join(
            [
                "# Checkpoint 2 — 画布改线",
                "",
                f"- **结果**: {'通过' if passed else '失败'}",
                f"- **时间**: {ts} UTC",
                f"- **行程**: {_PRESET_ORIGIN['place']} → {_PRESET_DEST['place']}",
                f"- **营地候选数**: {len(_CAMPS)}",
                "",
                "## 步骤",
                "",
                *[
                    f"- `{s['step']}`: {'OK' if s['ok'] else 'FAIL'} — "
                    + ", ".join(
                        f"{k}={v}"
                        for k, v in s.items()
                        if k not in ("step", "ok") and v is not None
                    )
                    for s in steps
                ],
                "",
                "## replan_log",
                "",
                "```json",
                __import__("json").dumps(trip.get("replan_log") or [], ensure_ascii=False, indent=2),
                "```",
                "",
                "## 通过标准对照",
                "",
                "- 对话/确认文案出现理解确认（confirmation）",
                "- Itinerary/spatial_hints 含避让与 preferred overnight",
                "- 有 replan_log；demo 改线产出 via 且清开避让",
                "",
            ]
        ),
        encoding="utf-8",
    )

    return {
        "passed": passed,
        "checkpoint": 2,
        "steps": steps,
        "replan_log": trip.get("replan_log") or [],
        "spatial_hints": trip.get("spatial_hints") or {},
        "preferred_overnight": preferred,
        "route_summary": {
            "replanned": r0.get("replanned"),
            "via_waypoints": r0.get("via_waypoints"),
            "avoid_hits_before": r0.get("avoid_hits_before"),
            "avoid_hits_after": r0.get("avoid_hits_after"),
        },
        "report_path": str(report_path),
    }
