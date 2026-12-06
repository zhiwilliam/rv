"""Along-route Places search is the primary attraction source."""

from __future__ import annotations

from rv_tools.corridor_trip import _places_along_corridor
from rv_tools.drive_legs import distance_to_polyline_km
import rv_tools.route_towns as rt


def test_distance_to_polyline_km():
    coords = [[43.0, -79.0], [44.0, -78.0], [45.0, -77.0]]
    d = distance_to_polyline_km(44.0, -78.0, coords)
    assert d is not None and d < 0.5
    far = distance_to_polyline_km(50.0, -78.0, coords)
    assert far is not None and far > 100


def test_along_corridor_demo_returns_route_pois():
    coords = [[43.65, -79.38], [44.0, -78.0], [44.33, -76.16]]
    out = _places_along_corridor(
        None,
        coords=coords,
        corridor_from={"lat": 43.65, "lng": -79.38},
        corridor_to={"lat": 44.33, "lng": -76.16},
        interests=["nature", "water"],
        lang="zh",
        day_index=1,
        demo=True,
        existing_names=set(),
        origin_label="Toronto, ON",
        destination_label="Thousand Islands, ON",
    )
    assert len(out) >= 2
    assert all(p.get("source") == "along_route" for p in out)
    assert any(p.get("along_town") for p in out)
    assert any("Cobourg" in str(p.get("along_town") or "") or "公园" in str(p.get("name") or "") for p in out)


def test_along_corridor_live_searches_towns_not_only_city():
    calls: list[dict] = []

    def fake_places(_name: str, args: dict):
        calls.append(dict(args))
        lat = float(args.get("lat") or 0)
        lng = float(args.get("lng") or 0)
        return {
            "answers": {
                "places": [
                    {
                        "name": f"Park near {lat:.2f},{lng:.2f}",
                        "lat": lat + 0.01,
                        "lng": lng + 0.01,
                        "rating": 4.5,
                        "types": ["park"],
                    }
                ]
            },
            "field_status": {"places": "found"},
        }

    coords = [[43.65, -79.38], [43.9, -78.5], [44.2, -77.0], [44.33, -76.16]]
    orig = rt.resolve_towns_along_route

    def fake_resolve(*_a, **_k):
        return [
            {"name": "Port Hope, ON", "lat": 43.95, "lng": -78.29, "provider": "mock"},
            {"name": "Belleville, ON", "lat": 44.16, "lng": -77.38, "provider": "mock"},
            {"name": "Kingston, ON", "lat": 44.23, "lng": -76.49, "provider": "mock"},
        ]

    rt.resolve_towns_along_route = fake_resolve  # type: ignore
    try:
        out = _places_along_corridor(
            fake_places,
            coords=coords,
            corridor_from={"lat": 43.65, "lng": -79.38},
            corridor_to={"lat": 44.33, "lng": -76.16},
            interests=["park"],
            lang="zh",
            day_index=1,
            demo=False,
            existing_names=set(),
            origin_label="Toronto, ON",
            destination_label="Thousand Islands, ON",
        )
    finally:
        rt.resolve_towns_along_route = orig  # type: ignore

    assert calls, "Places should be called for towns"
    town_qs = [
        c
        for c in calls
        if any(t in str(c.get("text_query") or "") for t in ("Port Hope", "Belleville", "Kingston"))
    ]
    assert town_qs, f"expected town-scoped queries, got {[c.get('text_query') for c in calls]}"
    assert out
    assert all(p.get("source") == "along_route" for p in out)
