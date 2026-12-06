from __future__ import annotations

from rv_tools.canvas_annotate import apply_canvas_annotation, filter_pois_outside_avoids
from rv_tools.rv_services import rv_services_tool


def test_rv_services_demo_corridor():
    out = rv_services_tool(
        "rv_services",
        {
            "demo": True,
            "service_types": ["dump_station", "propane", "fuel"],
            "corridor_km": 40,
            "max_results": 10,
        },
    )
    assert out["field_status"]["rv_services"] == "found"
    services = out["answers"]["services"]
    assert len(services) >= 2
    types = {t for s in services for t in s["service_types"]}
    assert "dump_station" in types or "propane" in types


def test_avoid_polygon_annotation():
    trip = {"trip_id": "t1", "overnight": {"notes": ""}}
    ring = [
        [37.74, -119.62],
        [37.74, -119.56],
        [37.78, -119.56],
        [37.78, -119.62],
    ]
    out = apply_canvas_annotation(trip, {"kind": "avoid_polygon", "ring": ring, "label": "fire"})
    assert out["ok"] is True
    assert out["trip"]["needs_replan"] is True
    assert out["trip"]["spatial_hints"]["avoid_polygons"][0]["label"] == "fire"
    assert "add_avoid_polygon" in [e["op"] for e in out["replan_log"]]


def test_select_overnight_annotation():
    out = apply_canvas_annotation(
        {},
        {
            "kind": "select_overnight",
            "place": {
                "name": "Fixture Upper Pines Area",
                "lat": 37.76,
                "lng": -119.61,
                "provider": "ioverlander_live",
            },
        },
    )
    assert out["ok"] is True
    assert out["preferred_overnight"]["name"] == "Fixture Upper Pines Area"
    assert out["trip"]["overnight"]["preferred_stop"]["name"] == "Fixture Upper Pines Area"


def test_filter_pois_outside_avoids():
    ring = [[37.75, -119.60], [37.75, -119.58], [37.77, -119.58], [37.77, -119.60]]
    pois = [
        {"name": "inside", "lat": 37.76, "lng": -119.59},
        {"name": "outside", "lat": 37.90, "lng": -119.90},
    ]
    kept = filter_pois_outside_avoids(pois, [{"ring": ring}])
    names = [p["name"] for p in kept]
    assert "outside" in names
    assert "inside" not in names
