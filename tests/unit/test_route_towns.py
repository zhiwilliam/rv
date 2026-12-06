"""Towns-along-route resolution and town-scoped Places search."""

from __future__ import annotations

from rv_tools.corridor_trip import _places_along_corridor
from rv_tools.route_towns import (
    demo_towns_for_corridor,
    resolve_towns_along_route,
    sample_points_by_distance,
)


def test_sample_points_by_distance_spreads():
    # Rough Toronto → Kingston-ish line
    coords = [
        [43.65, -79.38],
        [43.90, -78.80],
        [44.10, -77.50],
        [44.23, -76.50],
        [44.33, -76.16],
    ]
    pts = sample_points_by_distance(coords, max_samples=5, min_spacing_km=40)
    assert len(pts) >= 2
    assert pts[0][1] > pts[-1][1] or pts[0][0] < pts[-1][0]  # generally eastbound


def test_resolve_towns_with_mock_reverse():
    coords = [[43.65, -79.38], [43.95, -78.20], [44.23, -76.50], [44.33, -76.16]]
    mapping = {
        (43.65, -79.38): "Toronto, ON",
        (43.95, -78.20): "Cobourg, ON",
        (44.23, -76.50): "Kingston, ON",
        (44.33, -76.16): "Gananoque, ON",
    }

    def rev(lat: float, lng: float):
        # nearest key
        best = min(mapping, key=lambda k: abs(k[0] - lat) + abs(k[1] - lng))
        return {"place": mapping[best], "lat": lat, "lng": lng, "provider": "mock"}

    towns = resolve_towns_along_route(
        coords, max_towns=6, min_spacing_km=20, reverse_fn=rev
    )
    names = [t["name"] for t in towns]
    assert any("Cobourg" in n for n in names)
    assert any("Kingston" in n for n in names)
    # Dedup
    assert len(names) == len(set(n.split(",")[0] for n in names))


def test_demo_ti_towns():
    towns = demo_towns_for_corridor("Toronto, ON", "Thousand Islands, ON")
    assert len(towns) >= 4
    assert any("Cobourg" in t["name"] for t in towns)


def test_along_corridor_searches_by_town_name():
    calls: list[dict] = []

    def fake_places(_name: str, args: dict):
        calls.append(dict(args))
        q = str(args.get("text_query") or "")
        return {
            "answers": {
                "places": [
                    {
                        "name": f"Sight for {q[:40]}",
                        "lat": float(args.get("lat") or 44.0),
                        "lng": float(args.get("lng") or -77.0),
                        "rating": 4.5,
                        "types": ["park"],
                    }
                ]
            },
            "field_status": {"places": "found"},
        }

    coords = [[43.65, -79.38], [43.95, -78.20], [44.23, -76.50], [44.33, -76.16]]

    def rev(lat: float, lng: float):
        if lng > -76.8:
            return {"place": "Gananoque, ON", "lat": lat, "lng": lng}
        if lng > -77.5:
            return {"place": "Kingston, ON", "lat": lat, "lng": lng}
        if lng > -78.5:
            return {"place": "Cobourg, ON", "lat": lat, "lng": lng}
        return {"place": "Oshawa, ON", "lat": lat, "lng": lng}

    # Patch resolve via injecting reverse through resolve — call _places with live
    # by monkeypatching resolve_towns_along_route inside the function via module
    import rv_tools.corridor_trip as ct
    import rv_tools.route_towns as rt

    orig = rt.resolve_towns_along_route

    def fake_resolve(*_a, **_k):
        return [
            {"name": "Cobourg, ON", "lat": 43.96, "lng": -78.17, "provider": "mock"},
            {"name": "Kingston, ON", "lat": 44.23, "lng": -76.49, "provider": "mock"},
            {"name": "Gananoque, ON", "lat": 44.33, "lng": -76.16, "provider": "mock"},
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

    assert calls, "Places should be called"
    town_queries = [c for c in calls if "Cobourg" in str(c.get("text_query") or "") or "Kingston" in str(c.get("text_query") or "")]
    assert town_queries, f"expected town-scoped queries, got {[c.get('text_query') for c in calls]}"
    assert out
    assert any(p.get("along_town") for p in out)
    _ = rev  # silence lint if unused in path
    _ = ct
