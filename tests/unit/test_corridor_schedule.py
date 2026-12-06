"""Corridor search first; schedule only after user confirms selections."""

from __future__ import annotations

from pathlib import Path

from rv_tools.corridor_trip import plan_corridor_trip
from rv_tools.itinerary_select import apply_itinerary_selections, _build_day_schedule, _parse_hhmm
from rv_tools.trip_request import parse_trip_request


def test_plan_searches_without_clock_schedule(tmp_path: Path):
    plan = plan_corridor_trip(
        origin="Toronto, ON",
        destination="Thousand Islands, ON",
        days=2,
        language="zh",
        demo=True,
        export_dir=str(tmp_path),
        trip_id="sched_await",
        traveler_profile={
            "wake_time": "08:00",
            "sleep_time": "22:30",
            "interests": ["museum", "nature"],
            "trip_start_date": "2026-10-01",
            "passport_identity": "加拿大公民",
            "traveler_status": "ca_citizen_or_pr",
            "is_local_resident": True,
            "transport_modes": ["rv"],
            "primary_transport": "rv",
        },
    )
    d0 = plan["day_plans"][0]
    assert d0.get("attractions"), "should search attractions up front"
    assert any(a.get("selected") for a in d0["attractions"]), "recommendations pre-checked"
    blocks = (d0.get("schedule") or {}).get("blocks") or []
    assert blocks == [], "no clock schedule until user applies selections"
    assert (d0.get("schedule") or {}).get("mode") == "await_selection"


def test_schedule_builds_after_user_apply():
    trip = {
        "language": "zh",
        "traveler_profile": {"wake_time": "08:00", "sleep_time": "22:30"},
        "day_plans": [
            {
                "day_index": 1,
                "lat": 43.65,
                "lng": -79.38,
                "corridor": {
                    "from": {"lat": 43.65, "lng": -79.38},
                    "to": {"lat": 43.70, "lng": -79.40},
                },
                "attractions": [
                    {
                        "id": "rom",
                        "name": "ROM",
                        "lat": 43.6677,
                        "lng": -79.3948,
                        "selected": True,
                        "dwell_min": 240,
                        "dwell_hours": 4.0,
                    }
                ],
                "events": [],
                "meals": {
                    "lunch": [
                        {
                            "id": "l1",
                            "name": "Cafe",
                            "lat": 43.66,
                            "lng": -79.39,
                            "selected": True,
                        }
                    ],
                    "dinner": [],
                },
                "overnight": [],
                "schedule": {"blocks": [], "mode": "await_selection"},
            }
        ],
        "spatial_hints": {},
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "rom", "selected": True},
            {"day_index": 1, "kind": "lunch", "id": "l1", "selected": True},
        ],
        lang="zh",
        allow_google=False,
    )
    blocks = out["day_plans"][0]["schedule"]["blocks"]
    assert blocks
    rom = next(b for b in blocks if b.get("name") == "ROM")
    assert int(rom["duration_min"]) >= 230


def test_full_dwell_not_truncated_for_lunch_window():
    day = {
        "day_index": 1,
        "lat": 43.65,
        "lng": -79.38,
        "corridor": {
            "from": {"lat": 43.65, "lng": -79.38},
            "to": {"lat": 43.70, "lng": -79.40},
        },
        "attractions": [
            {
                "id": "rom",
                "name": "ROM",
                "lat": 43.6677,
                "lng": -79.3948,
                "selected": True,
                "dwell_min": 240,
                "dwell_hours": 4.0,
            }
        ],
        "events": [],
        "meals": {
            "lunch": [
                {
                    "id": "l1",
                    "name": "Cafe",
                    "lat": 43.66,
                    "lng": -79.39,
                    "selected": True,
                }
            ],
            "dinner": [],
        },
        "overnight": [],
    }
    sched, _ = _build_day_schedule(day, lang="zh", wake_h=9.0, allow_google=False)
    rom = next(b for b in sched["blocks"] if b.get("name") == "ROM")
    assert int(rom["duration_min"]) >= 230
    lunch = next(b for b in sched["blocks"] if b.get("kind") == "lunch")
    assert _parse_hhmm(lunch["start"]) >= _parse_hhmm(rom["end"]) - 0.05


def test_button_phrase_does_not_force_two_days():
    p = parse_trip_request("安排从多伦多到千岛湖的旅游行程，探索沿途周边的景点、游行、活动等。")
    assert p["parsed_destination"] == "Thousand Islands, ON"
    assert p["days_missing"] is True
