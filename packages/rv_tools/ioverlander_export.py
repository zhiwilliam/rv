"""Export personal iOverlander research artifacts (GPX/CSV) from extracted places."""

from __future__ import annotations

import csv
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PLACE_FIELDS = [
    "name",
    "lat",
    "lng",
    "category",
    "electricity",
    "water",
    "sewer_dump",
    "price",
    "bears_wildlife",
    "wifi",
    "showers",
    "toilets",
    "big_rig",
    "last_verified",
    "rating_or_sentiment",
    "reviews_summary",
    "recent_reviews",
    "description",
    "url",
]


def _default_out_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "ioverlander" / "live"


def places_to_gpx(places: list[dict[str, Any]], *, name: str = "iOverlander live") -> str:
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
    ET.SubElement(meta, "time").text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for p in places:
        try:
            lat = float(p["lat"])
            lng = float(p["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        wpt = ET.SubElement(gpx, "wpt", {"lat": f"{lat:.6f}", "lon": f"{lng:.6f}"})
        ET.SubElement(wpt, "name").text = str(p.get("name") or "unnamed")
        cat = p.get("category") or ""
        if cat:
            ET.SubElement(wpt, "type").text = str(cat)
        desc_parts = []
        for key in (
            "electricity",
            "water",
            "sewer_dump",
            "price",
            "bears_wildlife",
            "wifi",
            "showers",
            "reviews_summary",
            "description",
        ):
            val = p.get(key)
            if val not in (None, "", []):
                desc_parts.append(f"{key}: {val}")
        if p.get("recent_reviews"):
            desc_parts.append(f"recent_reviews: {p.get('recent_reviews')}")
        if desc_parts:
            ET.SubElement(wpt, "desc").text = " | ".join(str(x) for x in desc_parts)[:2000]
    return ET.tostring(gpx, encoding="unicode")


def places_to_csv_rows(places: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows = []
    for p in places:
        row = {}
        for f in PLACE_FIELDS:
            v = p.get(f)
            if isinstance(v, (list, dict)):
                row[f] = json.dumps(v, ensure_ascii=False)
            else:
                row[f] = "" if v is None else str(v)
        rows.append(row)
    return rows


def write_places_export(
    places: list[dict[str, Any]],
    *,
    out_dir: Path | None = None,
    stem: str | None = None,
) -> dict[str, str]:
    """Write GPX + CSV for personal use; returns paths."""
    root = out_dir or _default_out_dir()
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = stem or f"live_{stamp}"
    gpx_path = root / f"{base}.gpx"
    csv_path = root / f"{base}.csv"
    json_path = root / f"{base}.json"

    gpx_path.write_text(places_to_gpx(places, name=base), encoding="utf-8")
    rows = places_to_csv_rows(places)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PLACE_FIELDS)
        w.writeheader()
        w.writerows(rows)
    json_path.write_text(json.dumps(places, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"gpx": str(gpx_path), "csv": str(csv_path), "json": str(json_path)}
