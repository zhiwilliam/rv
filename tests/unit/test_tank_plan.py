from __future__ import annotations

from rv_tools.rv_services import rv_services_tool
from rv_tools.tank_plan import plan_must_stops, simulate_day_legs


def test_simulate_creates_fresh_and_dump_deadlines():
    # Small tanks + high burn → deadlines within 2 days
    sim = simulate_day_legs(
        [
            {"day_index": 1, "distance_km": 200},
            {"day_index": 2, "distance_km": 200},
            {"day_index": 3, "distance_km": 200},
        ],
        caps={"fresh_gal": 30, "gray_gal": 25, "black_gal": 15, "propane_lb": 20, "fuel_gal": 40},
        rates={
            "fresh_gal_per_day": 15,
            "gray_gal_per_day": 12,
            "black_gal_per_day": 6,
            "propane_lb_per_day": 3,
            "mpg": 7,
        },
    )
    resources = {d["resource"] for d in sim["deadlines"]}
    assert "fresh_water" in resources or "dump_station" in resources or "fuel" in resources
    assert sim["timeline"]


def test_annotate_marks_urgent_dump_before_deadline():
    services = [
        {
            "name": "Early Dump",
            "lat": 37.75,
            "lng": -121.45,
            "service_types": ["dump_station"],
            "distance_to_route_km": 2,
            "distance_along_route_km": 80,
        },
        {
            "name": "Late Dump",
            "lat": 37.75,
            "lng": -119.59,
            "service_types": ["dump_station"],
            "distance_to_route_km": 1,
            "distance_along_route_km": 400,
        },
    ]
    out = plan_must_stops(
        services=services,
        day_legs=[
            {"day_index": 1, "distance_km": 150},
            {"day_index": 2, "distance_km": 150},
        ],
        vehicle={
            "tank_caps": {
                "fresh_gal": 25,
                "gray_gal": 20,
                "black_gal": 12,
                "propane_lb": 20,
                "fuel_gal": 50,
            },
            "burn_rates": {
                "fresh_gal_per_day": 14,
                "gray_gal_per_day": 12,
                "black_gal_per_day": 7,
                "propane_lb_per_day": 1,
                "mpg": 10,
            },
        },
    )
    annotated = out["services"]
    early = next(s for s in annotated if s["name"] == "Early Dump")
    assert early.get("must_stop_before") is not None
    assert early["must_stop_before"]["resource"] in ("dump_station", "fresh_water", "fuel", "propane")


def test_rv_services_demo_includes_tank_plan():
    out = rv_services_tool(
        "rv_services",
        {
            "demo": True,
            "corridor_km": 40,
            "day_legs": [
                {"day_index": 1, "distance_km": 200},
                {"day_index": 2, "distance_km": 180},
            ],
            "vehicle": {
                "tank_caps": {
                    "fresh_gal": 28,
                    "gray_gal": 22,
                    "black_gal": 12,
                    "propane_lb": 25,
                    "fuel_gal": 45,
                },
                "burn_rates": {
                    "fresh_gal_per_day": 14,
                    "gray_gal_per_day": 11,
                    "black_gal_per_day": 6,
                    "propane_lb_per_day": 2,
                    "mpg": 8,
                },
            },
        },
    )
    assert out["field_status"]["rv_services"] == "found"
    answers = out["answers"]
    assert answers.get("tank_plan")
    assert answers["tank_plan"].get("timeline")
    # At least one service should carry must_stop_before when deadlines exist
    if answers["tank_plan"].get("deadlines"):
        assert any(s.get("must_stop_before") for s in answers["services"])
