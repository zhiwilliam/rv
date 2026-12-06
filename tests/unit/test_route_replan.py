from __future__ import annotations

from rv_tools.route_replan import (
    build_via_waypoints,
    polyline_hits_avoids,
    replan_route,
    route_replan_tool,
)


def test_demo_replan_avoids_polygon():
    base = [
        [37.77, -122.42],
        [37.75, -121.45],
        [37.84, -120.85],
        [37.75, -119.59],
    ]
    # Polygon that covers the Oakdale corridor sample point
    ring = [
        [37.80, -121.00],
        [37.80, -120.70],
        [37.90, -120.70],
        [37.90, -121.00],
    ]
    before = polyline_hits_avoids(
        [(p[0], p[1]) for p in base],
        [{"ring": ring, "label": "fire"}],
    )
    assert before == ["fire"]

    out = route_replan_tool(
        "route_replan",
        {
            "origin": {"place": "San Francisco, CA"},
            "destination": {"place": "Yosemite National Park, CA"},
            "base_coords": base,
            "spatial_hints": {"avoid_polygons": [{"ring": ring, "label": "fire"}]},
            "demo": True,
        },
    )
    assert out["field_status"]["route"] == "found"
    r0 = out["answers"]["routes"][0]
    assert r0["replanned"] is True
    assert r0["via_waypoints"]
    assert r0["avoid_hits_before"] == ["fire"]
    # Detour should clear the avoid (or at least attempt via)
    assert r0["mode"] == "demo"
    assert len(r0["overview_coords"]) >= 3
    assert "fire" not in (r0.get("avoid_hits_after") or [])
    assert r0["via_waypoints"]


def test_demo_replan_preferred_overnight_via():
    out = replan_route(
        origin="San Francisco, CA",
        destination="Yosemite National Park, CA",
        spatial_hints={
            "preferred_overnight": {
                "name": "Fixture Upper Pines Area",
                "lat": 37.76,
                "lng": -119.61,
            }
        },
        demo=True,
    )
    r0 = out["answers"]["routes"][0]
    kinds = [v["kind"] for v in r0["via_waypoints"]]
    assert "preferred_overnight" in kinds


def test_build_via_for_empty_route_still_offsets():
    ring = [[37.7, -120.0], [37.7, -119.8], [37.9, -119.8], [37.9, -120.0]]
    vias = build_via_waypoints(
        [],
        {"avoid_polygons": [{"ring": ring, "label": "x"}]},
    )
    assert len(vias) == 1
    assert vias[0]["kind"] == "avoid_detour"
