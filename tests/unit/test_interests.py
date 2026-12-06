"""Interest / hobby ranking tests."""

from __future__ import annotations

from rv_tools.interests import (
    auto_select_attractions,
    interest_place_types,
    interest_search_queries,
    parse_interests,
    rank_attractions_by_interests,
    sample_points_on_corridor,
    score_attraction_for_interests,
)


def test_parse_interests_zh():
    ids = parse_interests("喜欢博物馆和自然徒步，也想坐游船")
    assert "museum" in ids
    assert "nature" in ids
    assert "water" in ids


def test_parse_beach_trail():
    ids = parse_interests("想去沙滩和步道")
    assert "nature" in ids


def test_outdoor_queries_first():
    qs = interest_search_queries(["museum", "nature", "water"], lang="zh")
    assert qs
    assert "公园" in qs[0] or "沙滩" in qs[0] or "步道" in qs[0]
    assert any("沙滩" in q or "海滩" in q for q in qs)
    types = interest_place_types(["nature", "water"])
    assert "park" in types or "beach" in types


def test_sample_points_on_google_polyline():
    # Fake ON-401-ish eastbound polyline
    coords = [[43.65, -79.38], [43.9, -78.8], [44.1, -77.5], [44.3, -76.5], [44.33, -76.16]]
    samples = sample_points_on_corridor(
        coords,
        {"lat": 43.65, "lng": -79.38},
        {"lat": 44.33, "lng": -76.16},
        max_samples=4,
    )
    assert len(samples) >= 3
    # Samples should stay near the corridor (not far north/south)
    for lat, lng in samples:
        assert 43.5 <= lat <= 44.5
        assert -79.5 <= lng <= -76.0


def test_rank_and_auto_select():
    items = [
        {"name": "Random Cafe", "category": "restaurant", "rating": 4.0},
        {"name": "Royal Ontario Museum", "category": "museum", "rating": 4.7, "types": ["museum"]},
        {"name": "Scenic Lookout", "category": "scenic", "rating": 4.5, "description": "park lookout trail"},
    ]
    ranked = rank_attractions_by_interests(items, ["museum", "nature"])
    assert ranked[0]["name"] in ("Royal Ontario Museum", "Scenic Lookout")
    selected = auto_select_attractions(items, ["museum"], max_select=2, min_score=1.0)
    picked = [x["name"] for x in selected if x.get("selected")]
    assert "Royal Ontario Museum" in picked
    assert score_attraction_for_interests(items[1], ["museum"]) > score_attraction_for_interests(
        items[0], ["museum"]
    )
