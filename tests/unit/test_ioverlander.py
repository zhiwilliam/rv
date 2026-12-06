from __future__ import annotations

from pathlib import Path

from rv_tools.ioverlander import (
    clear_ioverlander_cache,
    ioverlander_search_tool,
    search_ioverlander,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ioverlander"


def setup_function() -> None:
    clear_ioverlander_cache()


def test_search_radius_and_category():
    out = search_ioverlander(
        lat=37.75,
        lng=-119.59,
        radius_m=30000,
        categories=["Wild Camping", "Established Campground"],
        data_dir=FIXTURE,
    )
    assert out["index_size"] == 4
    assert out["count"] >= 2
    names = {p["name"] for p in out["places"]}
    assert any("Upper Pines" in n for n in names)
    assert any("Forest Pullout" in n for n in names)
    assert not any("Far Away" in n for n in names)


def test_tool_empty_index_hint(tmp_path: Path):
    clear_ioverlander_cache()
    r = ioverlander_search_tool(
        "ioverlander_search",
        {"lat": 37.7, "lng": -119.5, "data_dir": str(tmp_path)},
    )
    assert r["field_status"]["ioverlander"] == "uncertain"
    assert "hint" in r["answers"]


def test_tool_requires_lat_lng():
    r = ioverlander_search_tool("ioverlander_search", {})
    assert r["field_status"]["ioverlander"] == "unknown"
