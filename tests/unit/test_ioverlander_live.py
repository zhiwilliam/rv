from __future__ import annotations

from pathlib import Path

from rv_tools.ioverlander_export import places_to_csv_rows, places_to_gpx, write_places_export
from rv_tools.ioverlander_live import make_ioverlander_live_tool, run_ioverlander_live
from rv_contracts.browse import BrowseResult, BrowseTask


def test_export_gpx_csv_contains_amenities(tmp_path: Path):
    places = [
        {
            "name": "Test Camp",
            "lat": 37.75,
            "lng": -119.59,
            "category": "Established Campground",
            "electricity": "30A",
            "water": "potable",
            "sewer_dump": "yes",
            "price": "36 USD",
            "bears_wildlife": "bears",
            "reviews_summary": "ok",
        }
    ]
    gpx = places_to_gpx(places)
    assert "Test Camp" in gpx
    assert "electricity" in gpx
    rows = places_to_csv_rows(places)
    assert rows[0]["sewer_dump"] == "yes"
    paths = write_places_export(places, out_dir=tmp_path, stem="t1")
    assert Path(paths["gpx"]).exists()
    assert Path(paths["csv"]).exists()


def test_live_tool_with_mock_browse(tmp_path: Path):
    def browse(task: BrowseTask) -> BrowseResult:
        assert "ioverlander.com" in task.start_url or "demo/ioverlander" in task.start_url
        return BrowseResult(
            browse_id=task.browse_id,
            status="ok",
            extracted={
                "places": [
                    {
                        "name": "Mock Wild",
                        "lat": 37.76,
                        "lng": -119.55,
                        "category": "Wild Camping",
                        "electricity": "no",
                        "water": "no",
                        "sewer_dump": "no",
                        "price": "free",
                        "bears_wildlife": "possible",
                        "reviews_summary": "quiet",
                        "recent_reviews": ["nice night"],
                    }
                ]
            },
        )

    out = run_ioverlander_live(
        browse=browse,
        lat=37.75,
        lng=-119.59,
        out_dir=tmp_path,
        use_demo=True,
    )
    assert out["field_status"]["ioverlander_live"] == "found"
    assert out["answers"]["count"] == 1
    assert Path(out["answers"]["export_paths"]["gpx"]).exists()

    tool = make_ioverlander_live_tool(browse)
    r = tool("ioverlander_live", {"lat": 37.7, "lng": -119.5, "use_demo": True, "out_dir": str(tmp_path)})
    assert r["field_status"]["ioverlander_live"] == "found"
