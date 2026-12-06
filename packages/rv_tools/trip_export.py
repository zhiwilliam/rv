"""Trip route export: GPX track + optional waypoints, GeoJSON LineString/FeatureCollection."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.dom import minidom


def _f(v: Any) -> float:
    return float(v)


def coords_to_gpx(
    coords: list[list[float] | tuple[float, float]],
    *,
    name: str = "rv-route",
    waypoints: list[dict[str, Any]] | None = None,
) -> str:
    """Build GPX 1.1 with one track and optional waypoints (camps / services)."""
    gpx = ET.Element(
        "gpx",
        {
            "version": "1.1",
            "creator": "rv-travel-planner",
            "xmlns": "http://www.topografix.com/GPX/1/1",
        },
    )
    meta = ET.SubElement(gpx, "metadata")
    ET.SubElement(meta, "name").text = name

    for wp in waypoints or []:
        try:
            lat, lng = _f(wp["lat"]), _f(wp["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        wpt = ET.SubElement(gpx, "wpt", {"lat": f"{lat:.6f}", "lon": f"{lng:.6f}"})
        if wp.get("name"):
            ET.SubElement(wpt, "name").text = str(wp["name"])
        if wp.get("desc") or wp.get("category"):
            ET.SubElement(wpt, "desc").text = str(wp.get("desc") or wp.get("category"))
        if wp.get("type") or wp.get("kind"):
            ET.SubElement(wpt, "type").text = str(wp.get("type") or wp.get("kind"))

    trk = ET.SubElement(gpx, "trk")
    ET.SubElement(trk, "name").text = name
    seg = ET.SubElement(trk, "trkseg")
    for c in coords:
        if len(c) < 2:
            continue
        ET.SubElement(seg, "trkpt", {"lat": f"{_f(c[0]):.6f}", "lon": f"{_f(c[1]):.6f}"})

    rough = ET.tostring(gpx, encoding="unicode")
    return minidom.parseString(rough).toprettyxml(indent="  ")


def coords_to_geojson(
    coords: list[list[float] | tuple[float, float]],
    *,
    name: str = "rv-route",
    waypoints: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """GeoJSON FeatureCollection: LineString route + Point waypoints."""
    line_coords = [[_f(c[1]), _f(c[0])] for c in coords if len(c) >= 2]  # lon, lat
    features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "properties": {"name": name, "kind": "route"},
            "geometry": {"type": "LineString", "coordinates": line_coords},
        }
    ]
    for wp in waypoints or []:
        try:
            lat, lng = _f(wp["lat"]), _f(wp["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "name": wp.get("name"),
                    "kind": wp.get("kind") or wp.get("type") or "waypoint",
                    "category": wp.get("category"),
                },
                "geometry": {"type": "Point", "coordinates": [lng, lat]},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def write_trip_exports(
    out_dir: Path | str,
    coords: list[list[float] | tuple[float, float]],
    *,
    stem: str = "sample_trip",
    name: str = "RV sample trip",
    waypoints: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Write .gpx and .geojson under out_dir; return absolute paths."""
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    gpx_path = root / f"{stem}.gpx"
    geo_path = root / f"{stem}.geojson"
    gpx_path.write_text(
        coords_to_gpx(coords, name=name, waypoints=waypoints),
        encoding="utf-8",
    )
    geo_path.write_text(
        json.dumps(coords_to_geojson(coords, name=name, waypoints=waypoints), indent=2),
        encoding="utf-8",
    )
    return {"gpx": str(gpx_path.resolve()), "geojson": str(geo_path.resolve())}
