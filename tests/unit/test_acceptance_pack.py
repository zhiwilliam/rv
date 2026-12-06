from __future__ import annotations

import json
from pathlib import Path

from rv_host.acceptance_report import run_acceptance_report
from rv_host.checkpoint3 import run_checkpoint3
from rv_tools.trip_export import coords_to_geojson, coords_to_gpx, write_trip_exports


def test_trip_export_gpx_geojson(tmp_path: Path):
    coords = [[37.77, -122.42], [37.75, -119.59]]
    wps = [{"name": "Camp", "lat": 37.76, "lng": -119.61, "kind": "overnight"}]
    gpx = coords_to_gpx(coords, name="t", waypoints=wps)
    assert "<trkpt" in gpx and "37.770000" in gpx
    assert "<wpt" in gpx and "Camp" in gpx
    geo = coords_to_geojson(coords, waypoints=wps)
    assert geo["type"] == "FeatureCollection"
    assert geo["features"][0]["geometry"]["type"] == "LineString"
    paths = write_trip_exports(tmp_path, coords, stem="x", waypoints=wps)
    assert Path(paths["gpx"]).is_file()
    assert Path(paths["geojson"]).is_file()


def test_acceptance_report_and_checkpoint3():
    pack = run_acceptance_report()
    assert Path(pack["markdown"]).is_file()
    assert Path(pack["pdf"]).read_bytes()[:4] == b"%PDF"
    assert "<trkpt" in Path(pack["gpx"]).read_text(encoding="utf-8")
    md = Path(pack["markdown"]).read_text(encoding="utf-8")
    for sid in [f"S{i}" for i in range(1, 9)]:
        assert sid in md
    assert pack["passed"] is True

    cp = run_checkpoint3(regenerate=False)
    assert cp["passed"] is True
    assert Path(cp["report_path"]).is_file()
    manifest = json.loads(
        (Path(pack["out_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert "exports" in manifest
