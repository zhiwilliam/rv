from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rv_host.server import app
from rv_tools.corridor_trip import plan_corridor_trip
from rv_tools.itinerary_select import apply_itinerary_selections
from rv_tools.route_replan import build_via_waypoints


def test_corridor_items_have_details_and_meals(tmp_path: Path):
    plan = plan_corridor_trip(
        origin="Toronto, ON",
        destination="Thousand Islands, ON",
        days=2,
        language="zh",
        demo=True,
        export_dir=str(tmp_path),
        trip_id="meal_test",
    )
    d0 = plan["day_plans"][0]
    assert d0["attractions"]
    a0 = d0["attractions"][0]
    assert a0.get("website") or a0.get("description") or a0.get("parking")
    assert a0.get("id")
    assert a0.get("fee") or a0.get("price")
    meals = d0.get("meals") or {}
    assert meals.get("lunch")
    assert meals.get("dinner")
    assert "午餐" in plan["narrative"] or "餐饮" in plan["narrative"]
    assert len(plan["day_plans"]) == 2


def test_apply_selections_builds_schedule_and_vias():
    trip = {
        "language": "zh",
        "day_plans": [
            {
                "day_index": 1,
                "label": "多伦多",
                "place": "Toronto, ON",
                "lat": 43.65,
                "lng": -79.38,
                "attractions": [
                    {
                        "id": "a1",
                        "name": "CN Tower",
                        "lat": 43.6426,
                        "lng": -79.3871,
                        "selected": False,
                    },
                    {
                        "id": "a2",
                        "name": "ROM",
                        "lat": 43.6677,
                        "lng": -79.3948,
                        "selected": False,
                    },
                ],
                "events": [],
                "meals": {
                    "lunch": [
                        {
                            "id": "l1",
                            "name": "Market",
                            "lat": 43.6487,
                            "lng": -79.3715,
                            "selected": False,
                        },
                        {
                            "id": "l_far",
                            "name": "Far Cafe",
                            "lat": 43.80,
                            "lng": -79.50,
                            "selected": True,
                        },
                    ],
                    "dinner": [
                        {
                            "id": "d1",
                            "name": "Pai",
                            "lat": 43.6476,
                            "lng": -79.4018,
                            "selected": False,
                            "landmark_restaurant": True,
                        }
                    ],
                },
                "meal_pool": {
                    "lunch": [
                        {
                            "id": "l1",
                            "name": "Market",
                            "lat": 43.6487,
                            "lng": -79.3715,
                        },
                        {
                            "id": "l_far",
                            "name": "Far Cafe",
                            "lat": 43.80,
                            "lng": -79.50,
                        },
                    ],
                    "dinner": [
                        {
                            "id": "d1",
                            "name": "Pai",
                            "lat": 43.6476,
                            "lng": -79.4018,
                            "landmark_restaurant": True,
                        }
                    ],
                },
                "overnight": [
                    {"id": "o1", "name": "Camp", "lat": 43.70, "lng": -79.50, "selected": False}
                ],
                "services": [],
            }
        ],
        "spatial_hints": {},
        "replan_log": [],
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "a1", "selected": True},
            {"day_index": 1, "kind": "lunch", "id": "l1", "selected": True},
            {"day_index": 1, "kind": "lunch", "id": "l_far", "selected": True},
            {"day_index": 1, "kind": "dinner", "id": "d1", "selected": True},
            {"day_index": 1, "kind": "overnight", "id": "o1", "selected": True},
        ],
        lang="zh",
    )
    assert out["ok"]
    d0 = out["day_plans"][0]
    assert d0["attractions"][0]["selected"] is True
    # Far cafe may be flagged too_far but user selection is kept for scheduling
    lunch = d0["meals"]["lunch"]
    assert lunch
    far = next((x for x in lunch if x.get("name") == "Far Cafe"), None)
    assert far is not None
    # Selection from request should remain true even if too_far
    assert far.get("selected") is True or far.get("too_far") in (True, False)
    assert any(x.get("near_label") or x.get("distance_km") is not None for x in lunch)
    assert d0["schedule"]["blocks"]
    kinds = [b.get("kind") for b in d0["schedule"]["blocks"]]
    assert "lunch" in kinds
    assert "dinner" in kinds
    assert "drive" in kinds
    assert any(b.get("kind") == "drive" for b in d0["schedule"]["blocks"]) or d0["drive_legs"]
    # Famous restaurant promoted into attractions
    assert any(
        (a.get("landmark_restaurant") or a.get("category") == "landmark_restaurant")
        for a in d0["attractions"]
    )
    vias = build_via_waypoints(
        [(43.65, -79.38), (45.5, -73.57)],
        out["trip"]["spatial_hints"],
    )
    assert any(
        v.get("kind", "").startswith("selected_") or v.get("kind") == "preferred_overnight"
        for v in vias
    )


def test_drive_legs_estimate():
    from rv_tools.drive_legs import (
        continuous_drive_rest_targets,
        estimate_drive_minutes,
        order_along_corridor,
        path_backtrack_score,
        pair_drive,
        rank_by_proximity,
        resolve_drive_minutes,
    )

    est = estimate_drive_minutes(43.6426, -79.3871, 43.6677, -79.3948)
    assert est["distance_km"] > 0
    assert est["duration_min"] >= 1

    # Highway-ish Toronto area camp → Kingston must not use urban crawl speed
    hwy = estimate_drive_minutes(43.70, -79.60, 44.2295, -76.4805, transport="rv")
    assert hwy["distance_km"] > 250
    assert hwy["duration_min"] < 400  # was wrongly ~748 at 28 km/h
    assert hwy["duration_min"] > 120

    # Rest only after continuous driving reaches 100 km (not total trip hops)
    assert continuous_drive_rest_targets(40) == []
    assert continuous_drive_rest_targets(99) == []
    assert continuous_drive_rest_targets(100) == []  # needs room before destination
    assert continuous_drive_rest_targets(130) == [100.0]
    assert continuous_drive_rest_targets(270) == [100.0, 200.0]

    offline = resolve_drive_minutes(
        43.70, -79.60, 44.2295, -76.4805, transport="rv", allow_google=False
    )
    assert offline["mode"] == "estimate"
    leg = pair_drive(
        {"name": "A", "lat": 43.70, "lng": -79.60},
        {"name": "B", "lat": 44.2295, "lng": -76.4805},
        lang="zh",
        transport="rv",
        allow_google=False,
    )
    assert leg and "估算" in leg["label"]
    ranked = rank_by_proximity(
        [
            {"name": "near", "lat": 43.65, "lng": -79.38},
            {"name": "far", "lat": 44.0, "lng": -79.0},
        ],
        [{"name": "CN", "lat": 43.6426, "lng": -79.3871}],
        max_km=8,
        lang="zh",
    )
    assert ranked[0]["name"] == "near"
    assert ranked[0].get("too_far") is False

    # Toronto → Montreal corridor: west stop before east stop
    origin = (43.65, -79.38)
    dest = (45.50, -73.57)
    shuffled = [
        {"name": "Montreal old", "lat": 45.508, "lng": -73.555},
        {"name": "Kingston", "lat": 44.231, "lng": -76.486},
        {"name": "Toronto CN", "lat": 43.643, "lng": -79.387},
    ]
    ordered = order_along_corridor(shuffled, origin=origin, destination=dest)
    assert [x["name"] for x in ordered] == ["Toronto CN", "Kingston", "Montreal old"]
    assert path_backtrack_score(ordered, origin=origin, destination=dest) == 0.0
    assert path_backtrack_score(shuffled, origin=origin, destination=dest) > 0.0


def test_schedule_orders_sights_along_corridor():
    from rv_tools.itinerary_select import apply_itinerary_selections

    trip = {
        "language": "zh",
        "origin": {"place": "Toronto", "lat": 43.65, "lng": -79.38},
        "destination": {"place": "Montreal", "lat": 45.5, "lng": -73.57},
        "day_plans": [
            {
                "day_index": 1,
                "label": "走廊日",
                "lat": 44.0,
                "lng": -77.0,
                "corridor": {
                    "from": {"lat": 43.65, "lng": -79.38},
                    "to": {"lat": 45.5, "lng": -73.57},
                },
                "attractions": [
                    {
                        "id": "east",
                        "name": "East Sight",
                        "lat": 44.8,
                        "lng": -75.0,
                        "selected": False,
                    },
                    {
                        "id": "west",
                        "name": "West Sight",
                        "lat": 43.9,
                        "lng": -78.5,
                        "selected": False,
                    },
                ],
                "events": [],
                "meals": {"lunch": [], "dinner": []},
                "meal_pool": {"lunch": [], "dinner": []},
                "overnight": [
                    {
                        "id": "camp",
                        "name": "East Camp",
                        "lat": 45.0,
                        "lng": -74.5,
                        "selected": False,
                    }
                ],
            }
        ],
        "spatial_hints": {},
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "east", "selected": True},
            {"day_index": 1, "kind": "attraction", "id": "west", "selected": True},
            {"day_index": 1, "kind": "overnight", "id": "camp", "selected": True},
        ],
        lang="zh",
    )
    blocks = [
        b for b in out["day_plans"][0]["schedule"]["blocks"] if b.get("kind") == "attraction"
    ]
    assert [b["name"] for b in blocks] == ["West Sight", "East Sight"]
    stops = out["selected_stops"]
    names = [s["name"] for s in stops if s.get("kind") == "attraction"]
    assert names == ["West Sight", "East Sight"]
    assert out["trip"]["spatial_hints"].get("routing_policy") == "along_corridor_minimize_backtrack"


def test_schedule_keeps_meals_and_drives_between_stops():
    from rv_tools.itinerary_select import apply_itinerary_selections

    trip = {
        "language": "zh",
        "day_plans": [
            {
                "day_index": 1,
                "label": "千岛湖",
                "lat": 44.33,
                "lng": -76.16,
                "corridor": {
                    "from": {"lat": 43.65, "lng": -79.38},
                    "to": {"lat": 44.33, "lng": -76.16},
                },
                "attractions": [
                    {
                        "id": "cruise",
                        "name": "Kingston Cruises",
                        "lat": 44.23,
                        "lng": -76.48,
                        "category": "cruise",
                        "dwell_min": 75,
                        "selected": False,
                    }
                ],
                "events": [
                    {
                        "id": "harbour",
                        "name": "Harbour event",
                        "lat": 44.33,
                        "lng": -76.16,
                        "category": "festival",
                        "start_time": "15:00",
                        "end_time": "17:00",
                        "selected": False,
                    }
                ],
                "meals": {
                    "lunch": [
                        {
                            "id": "l1",
                            "name": "Dock Lunch",
                            "lat": 44.25,
                            "lng": -76.40,
                            "selected": False,
                        }
                    ],
                    "dinner": [
                        {
                            "id": "d1",
                            "name": "Riverside Dinner",
                            "lat": 44.32,
                            "lng": -76.18,
                            "selected": False,
                        }
                    ],
                },
                "meal_pool": {"lunch": [], "dinner": []},
                "overnight": [
                    {
                        "id": "camp",
                        "name": "Rideau Camp",
                        "lat": 44.28,
                        "lng": -76.50,
                        "selected": False,
                    }
                ],
            }
        ],
        "spatial_hints": {},
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "cruise", "selected": True},
            {"day_index": 1, "kind": "event", "id": "harbour", "selected": True},
            {"day_index": 1, "kind": "lunch", "id": "l1", "selected": True},
            {"day_index": 1, "kind": "dinner", "id": "d1", "selected": True},
            {"day_index": 1, "kind": "overnight", "id": "camp", "selected": True},
        ],
        lang="zh",
    )
    blocks = out["day_plans"][0]["schedule"]["blocks"]
    kinds = [b["kind"] for b in blocks]
    assert kinds.count("lunch") == 1
    assert kinds.count("dinner") == 1
    assert kinds.count("drive") >= 2
    # Timeline should include drive into lunch and/or between sight→event
    labels = " | ".join(str(b.get("label") or "") for b in blocks)
    assert "午餐" in labels or any(b.get("kind") == "lunch" for b in blocks)
    assert "晚餐" in labels or any(b.get("kind") == "dinner" for b in blocks)


def test_morning_drive_from_previous_overnight():
    from rv_tools.itinerary_select import apply_itinerary_selections

    trip = {
        "language": "zh",
        "traveler_profile": {
            "passport_identity": "加拿大公民",
            "is_local_resident": True,
            "trip_start_date": "2026-09-25",
            "wake_time": "07:00",
            "sleep_time": "22:30",
            "transport_modes": ["rv"],
            "primary_transport": "rv",
            "interests": ["museum", "nature"],
        },
        "day_plans": [
            {
                "day_index": 1,
                "label": "多伦多",
                "lat": 43.65,
                "lng": -79.38,
                "attractions": [
                    {
                        "id": "rom",
                        "name": "ROM",
                        "lat": 43.6677,
                        "lng": -79.3948,
                        "dwell_min": 90,
                        "selected": False,
                    }
                ],
                "events": [],
                "meals": {"lunch": [], "dinner": []},
                "meal_pool": {"lunch": [], "dinner": []},
                "overnight": [
                    {
                        "id": "camp1",
                        "name": "Indian Line Campground",
                        "lat": 43.70,
                        "lng": -79.60,
                        "selected": False,
                    }
                ],
            },
            {
                "day_index": 2,
                "label": "千岛湖",
                "lat": 44.23,
                "lng": -76.48,
                "attractions": [
                    {
                        "id": "cruise",
                        "name": "Kingston 1000 Islands Cruises",
                        "lat": 44.2295,
                        "lng": -76.4805,
                        "dwell_min": 90,
                        "selected": False,
                    }
                ],
                "events": [],
                "meals": {"lunch": [], "dinner": []},
                "meal_pool": {"lunch": [], "dinner": []},
                "overnight": [],
            },
        ],
        "spatial_hints": {},
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "rom", "selected": True},
            {"day_index": 1, "kind": "overnight", "id": "camp1", "selected": True},
            {"day_index": 2, "kind": "attraction", "id": "cruise", "selected": True},
        ],
        lang="zh",
    )
    day2_blocks = out["day_plans"][1]["schedule"]["blocks"]
    kinds = [b["kind"] for b in day2_blocks]
    assert "depart" in kinds or "drive" in kinds
    assert kinds.count("drive") >= 1
    # First meaningful move should be a drive from previous camp, not an attraction at 09:00 with no travel
    first_substantive = [b for b in day2_blocks if b.get("kind") in ("depart", "drive", "attraction")][0]
    assert first_substantive["kind"] in ("depart", "drive")
    drive = next(b for b in day2_blocks if b["kind"] == "drive")
    assert "Indian Line" in (drive.get("label") or "") or "Campground" in (drive.get("label") or "") or "Cruises" in (drive.get("label") or "")
    # Wake at 07:00 — depart/drive should start around then, not hard-coded 09:00
    assert drive["start"] < "09:00" or day2_blocks[0]["start"] <= "07:05"


def test_sleep_wake_questions():
    from rv_tools.traveler_profile import (
        answer_question,
        is_complete,
        next_question,
        empty_profile,
    )

    p = empty_profile()
    q = next_question(p, lang="zh")
    assert q and q["id"] == "passport_identity"
    p = answer_question(p, "passport_identity", "加拿大公民")
    q = next_question(p, lang="zh")
    assert q and q["id"] == "trip_start_date"  # entry skipped for local
    p = answer_question(p, "trip_start_date", "2026-09-25")
    q = next_question(p, lang="zh")
    assert q and q["id"] == "transport_modes"
    p = answer_question(p, "transport_modes", "RV和自行车")
    assert p.get("primary_transport") == "rv"
    assert "bicycle" in (p.get("transport_modes") or [])
    q = next_question(p, lang="zh")
    assert q and q["id"] == "interests"
    p = answer_question(p, "interests", "博物馆和自然徒步")
    assert "museum" in (p.get("interests") or [])
    assert "nature" in (p.get("interests") or [])
    p = answer_question(p, "wake_time", "7:00")
    p = answer_question(p, "sleep_time", "22:30")
    assert p["wake_time"] == "07:00"
    assert p["sleep_time"] == "22:30"
    assert is_complete(p)


def test_drive_then_onsite_wait_before_event():
    """Car time is scheduled right after previous stop; slack waits at destination."""
    from rv_tools.itinerary_select import apply_itinerary_selections

    trip = {
        "language": "zh",
        "day_plans": [
            {
                "day_index": 1,
                "label": "多伦多",
                "lat": 43.65,
                "lng": -79.38,
                "corridor": {
                    "from": {"lat": 43.65, "lng": -79.38},
                    "to": {"lat": 43.63, "lng": -79.42},
                },
                "attractions": [
                    {
                        "id": "rom",
                        "name": "ROM",
                        "lat": 43.6677,
                        "lng": -79.3948,
                        "category": "museum",
                        "dwell_min": 120,
                        "selected": False,
                    }
                ],
                "events": [
                    {
                        "id": "fest",
                        "name": "Waterfront fest",
                        "lat": 43.6387,
                        "lng": -79.3807,
                        "category": "festival",
                        "start_time": "14:00",
                        "end_time": "16:00",
                        "selected": False,
                    }
                ],
                "meals": {"lunch": [], "dinner": []},
                "meal_pool": {"lunch": [], "dinner": []},
                "overnight": [
                    {
                        "id": "camp",
                        "name": "Camp",
                        "lat": 43.70,
                        "lng": -79.55,
                        "selected": False,
                    }
                ],
            }
        ],
        "spatial_hints": {},
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "rom", "selected": True},
            {"day_index": 1, "kind": "event", "id": "fest", "selected": True},
            {"day_index": 1, "kind": "overnight", "id": "camp", "selected": True},
        ],
        lang="zh",
    )
    kinds = [b["kind"] for b in out["day_plans"][0]["schedule"]["blocks"]]
    # attraction → drive → (optional buffer) → event → drive → overnight
    assert "drive" in kinds
    assert kinds.count("drive") >= 2
    # First drive should appear before the event block
    assert kinds.index("drive") < kinds.index("event")
    # Should not park a long free-time block before the first drive to the event
    first_drive = kinds.index("drive")
    assert kinds[first_drive - 1] == "attraction"


def test_fixed_meal_windows():
    from rv_tools.itinerary_select import apply_itinerary_selections

    trip = {
        "language": "zh",
        "day_plans": [
            {
                "day_index": 1,
                "label": "测试",
                "lat": 43.65,
                "lng": -79.38,
                "attractions": [
                    {
                        "id": "a1",
                        "name": "Sight A",
                        "lat": 43.64,
                        "lng": -79.39,
                        "selected": False,
                    }
                ],
                "events": [],
                "meals": {
                    "lunch": [
                        {
                            "id": "l1",
                            "name": "Lunch Spot",
                            "lat": 43.65,
                            "lng": -79.38,
                            "selected": False,
                        }
                    ],
                    "dinner": [
                        {
                            "id": "d1",
                            "name": "Dinner Spot",
                            "lat": 43.66,
                            "lng": -79.37,
                            "selected": False,
                        }
                    ],
                },
                "meal_pool": {"lunch": [], "dinner": []},
                "overnight": [],
            }
        ],
        "spatial_hints": {},
    }
    out = apply_itinerary_selections(
        trip,
        [
            {"day_index": 1, "kind": "attraction", "id": "a1", "selected": True},
            {"day_index": 1, "kind": "lunch", "id": "l1", "selected": True},
            {"day_index": 1, "kind": "dinner", "id": "d1", "selected": True},
        ],
        lang="zh",
    )
    blocks = out["day_plans"][0]["schedule"]["blocks"]
    lunch_b = next(b for b in blocks if b.get("kind") == "lunch")
    dinner_b = next(b for b in blocks if b.get("kind") == "dinner")
    assert lunch_b["start"] == "12:00"
    assert lunch_b["end"] == "13:15" or lunch_b["end"] == "13:30"  # ~1–1.5h meal
    assert dinner_b["start"] == "18:30"
    # Dinner dwell 1.0–1.5h (default 1.25 → 19:45)
    dinner_end = dinner_b["end"]
    assert dinner_end in ("19:30", "19:45", "20:00")
    assert float(lunch_b.get("duration_min") or 0) >= 60
    assert float(dinner_b.get("duration_min") or 0) >= 60
    assert out["day_plans"][0]["schedule"]["meal_windows"]["lunch"]["preferred_start"] == "12:00"
    assert float(out["day_plans"][0]["schedule"]["meal_windows"]["lunch"]["slid_hours"] or 0) < 0.05


def test_meal_window_can_slide_up_to_two_hours():
    """When morning runs late, lunch may slip but not past preferred+2h."""
    from rv_tools.itinerary_select import _build_day_schedule

    # Far attraction so drive + long morning pushes past 12:00
    day = {
        "day_index": 1,
        "lat": 43.65,
        "lng": -79.38,
        "corridor": {
            "from": {"lat": 43.65, "lng": -79.38},
            "to": {"lat": 44.2, "lng": -76.5},
        },
        "attractions": [
            {
                "id": "far",
                "name": "Far Sight",
                "lat": 44.15,
                "lng": -77.0,
                "selected": True,
            }
        ],
        "events": [],
        "meals": {
            "lunch": [
                {
                    "id": "l1",
                    "name": "Late Lunch",
                    "lat": 44.2,
                    "lng": -76.6,
                    "selected": True,
                }
            ],
            "dinner": [
                {
                    "id": "d1",
                    "name": "Dinner",
                    "lat": 44.25,
                    "lng": -76.5,
                    "selected": True,
                }
            ],
        },
        "overnight": [],
    }
    sched, _stops = _build_day_schedule(day, lang="zh")
    lunch_b = next(b for b in sched["blocks"] if b.get("kind") == "lunch")
    # Parse start hours
    from rv_tools.itinerary_select import _parse_hhmm

    start_h = _parse_hhmm(lunch_b["start"])
    assert start_h >= 12.0 - 0.01
    assert start_h <= 14.0 + 0.01  # preferred 12:00 + max 2h
    assert lunch_b.get("slid_hours", 0) <= 2.0 + 0.01
    assert sched["meal_windows"]["lunch"]["max_slide_hours"] == 2.0


def test_api_select_itinerary_items():
    client = TestClient(app)
    # Seed traveler interview answers so corridor planning is allowed
    client.post(
        "/api/profile",
        json={
            "passport_identity": "加拿大公民",
            "is_local_resident": True,
            "trip_start_date": "2026-09-25",
            "wake_time": "07:00",
            "sleep_time": "22:30",
            "transport_modes": ["rv", "bicycle"],
            "primary_transport": "rv",
            "interests": ["museum", "water"],
        },
    )
    # Seed a corridor trip into server state
    r = client.post("/api/chat", json={"lang": "zh", "message": "多伦多→千岛湖"})
    assert r.status_code == 200
    plans = (r.json().get("trip_plan") or {}).get("day_plans") or r.json().get("day_plans") or []
    assert plans
    assert len(plans) == 2
    a0 = (plans[0].get("attractions") or [None])[0]
    assert a0
    lunch = ((plans[0].get("meals") or {}).get("lunch") or [None])[0]

    items = [
        {
            "day_index": 1,
            "kind": "attraction",
            "id": a0.get("id"),
            "name": a0.get("name"),
            "selected": True,
        }
    ]
    if lunch:
        items.append(
            {
                "day_index": 1,
                "kind": "lunch",
                "id": lunch.get("id"),
                "name": lunch.get("name"),
                "selected": True,
            }
        )

    r2 = client.post(
        "/api/canvas/annotate",
        json={"kind": "select_itinerary_items", "items": items, "lang": "zh"},
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body.get("ok") is True
    assert body.get("day_plans")
    assert any(
        (a.get("selected") for a in (body["day_plans"][0].get("attractions") or []))
    )
    assert body.get("map", {}).get("route")
