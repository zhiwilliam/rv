import os

import pytest
from dotenv import load_dotenv

from pathlib import Path

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from rv_tools.maps import route_maps_tool, polyline_to_gpx


@pytest.mark.skipif(not os.environ.get("GOOGLE_MAPS_API_KEY"), reason="no Google Maps key")
def test_route_maps_sf_yosemite():
    out = route_maps_tool(
        "route_maps",
        {
            "origin": {"place": "San Francisco, CA"},
            "destination": {"place": "Yosemite National Park, CA"},
        },
    )
    assert out["field_status"]["route"] == "found"
    routes = out["answers"]["routes"]
    assert routes
    assert routes[0]["distance_m"] > 100_000
    gpx = polyline_to_gpx(routes[0]["overview_polyline"])
    assert "<trkpt" in gpx
