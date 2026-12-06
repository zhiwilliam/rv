"""iOverlander overnight POI search from a personal offline export.

iOverlander has no public developer API. Subscribers may download GPX/CSV/KML
for personal use from https://ioverlander.com/countries/ — place those files
under data/ioverlander/ (gitignored). This tool only queries the local copy.
"""

from __future__ import annotations

import csv
import math
import os
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any

# Typical overnight-relevant categories on iOverlander
OVERNIGHT_CATEGORIES = {
    "established campground",
    "informal campsite",
    "wild camping",
    "farm & vineyard camping",
    "farm and vineyard camping",
    "short-term parking",
    "hotel",
    "hostel",
}

SERVICE_CATEGORIES = {
    "dump station",
    "water",
    "sanitation",
    "propane",
    "fuel station",
    "showers",
    "laundromat",
}


def _default_data_dir() -> Path:
    env = os.environ.get("IOVERLANDER_DATA_DIR", "").strip()
    if env:
        return Path(env)
    # packages/rv_tools -> repo root
    return Path(__file__).resolve().parents[2] / "data" / "ioverlander"


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _text(el: ET.Element | None) -> str:
    if el is None or el.text is None:
        return ""
    return el.text.strip()


def _infer_category(name: str, desc: str, explicit: str = "") -> str:
    if explicit:
        return explicit.strip()
    blob = f"{name} {desc}".lower()
    for cat in list(OVERNIGHT_CATEGORIES) + list(SERVICE_CATEGORIES):
        if cat in blob:
            return cat.title() if cat != "farm & vineyard camping" else "Farm & Vineyard Camping"
    # iOverlander GPX often prefixes: "Wild Camping - Place Name"
    m = re.match(r"^([^-:|]+)\s*[-:|]\s*", name.strip())
    if m:
        return m.group(1).strip()
    return "Unknown"


def _parse_gpx(path: Path) -> list[dict[str, Any]]:
    tree = ET.parse(path)
    root = tree.getroot()
    places: list[dict[str, Any]] = []
    for el in root.iter():
        if _local(el.tag) != "wpt":
            continue
        try:
            lat = float(el.attrib["lat"])
            lng = float(el.attrib["lon"])
        except (KeyError, ValueError):
            continue
        name = ""
        desc = ""
        cmt = ""
        typ = ""
        for child in el:
            loc = _local(child.tag)
            if loc == "name":
                name = _text(child)
            elif loc == "desc":
                desc = _text(child)
            elif loc == "cmt":
                cmt = _text(child)
            elif loc == "type":
                typ = _text(child)
        category = _infer_category(name, f"{desc} {cmt}", typ)
        places.append(
            {
                "id": f"gpx:{path.name}:{lat:.5f},{lng:.5f}",
                "name": name or f"unnamed@{lat:.4f},{lng:.4f}",
                "lat": lat,
                "lng": lng,
                "category": category,
                "description": desc or cmt,
                "source_file": path.name,
            }
        )
    return places


def _csv_field(row: dict[str, str], *names: str) -> str:
    lower = {k.lower().strip(): v for k, v in row.items() if k}
    for n in names:
        if n.lower() in lower and lower[n.lower()] is not None:
            return str(lower[n.lower()]).strip()
    return ""


def _parse_csv(path: Path) -> list[dict[str, Any]]:
    places: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            lat_s = _csv_field(row, "latitude", "lat", "y")
            lng_s = _csv_field(row, "longitude", "lng", "lon", "long", "x")
            try:
                lat = float(lat_s)
                lng = float(lng_s)
            except ValueError:
                continue
            name = _csv_field(row, "name", "title", "place", "placename")
            category = _csv_field(row, "category", "categories", "place category", "type")
            desc = _csv_field(row, "description", "desc", "notes", "comment")
            if not category:
                category = _infer_category(name, desc)
            places.append(
                {
                    "id": f"csv:{path.name}:{i}:{lat:.5f},{lng:.5f}",
                    "name": name or f"unnamed@{lat:.4f},{lng:.4f}",
                    "lat": lat,
                    "lng": lng,
                    "category": category,
                    "description": desc,
                    "source_file": path.name,
                }
            )
    return places


def load_places(data_dir: Path | None = None) -> list[dict[str, Any]]:
    root = data_dir or _default_data_dir()
    if not root.exists():
        return []
    places: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suf = path.suffix.lower()
        try:
            if suf == ".gpx":
                places.extend(_parse_gpx(path))
            elif suf == ".csv":
                places.extend(_parse_csv(path))
            elif suf == ".json":
                places.extend(_parse_live_json(path))
        except Exception:  # noqa: BLE001
            continue
    return places


def _parse_live_json(path: Path) -> list[dict[str, Any]]:
    """Load live extract JSON (list of places or {places:[...]})."""
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("places") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for i, p in enumerate(items):
        if not isinstance(p, dict):
            continue
        try:
            lat = float(p["lat"])
            lng = float(p["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        # Fold amenity fields into description for keyword search
        extras = []
        for k in (
            "electricity",
            "water",
            "sewer_dump",
            "price",
            "bears_wildlife",
            "reviews_summary",
            "category",
        ):
            if p.get(k):
                extras.append(f"{k}:{p[k]}")
        out.append(
            {
                "id": p.get("id") or f"json:{path.name}:{i}:{lat:.5f},{lng:.5f}",
                "name": p.get("name") or f"unnamed@{lat:.4f},{lng:.4f}",
                "lat": lat,
                "lng": lng,
                "category": p.get("category") or "Unknown",
                "description": " | ".join(
                    [str(p.get("description") or "")] + extras
                ).strip(" |"),
                "source_file": path.name,
                "electricity": p.get("electricity"),
                "water": p.get("water"),
                "sewer_dump": p.get("sewer_dump"),
                "price": p.get("price"),
                "bears_wildlife": p.get("bears_wildlife"),
                "reviews_summary": p.get("reviews_summary"),
                "provider": p.get("provider") or "ioverlander_live",
            }
        )
    return out


@lru_cache(maxsize=4)
def _cached_places(data_dir_str: str) -> tuple[dict[str, Any], ...]:
    return tuple(load_places(Path(data_dir_str) if data_dir_str else None))


def clear_ioverlander_cache() -> None:
    _cached_places.cache_clear()


def _category_match(place_cat: str, wanted: list[str] | None) -> bool:
    if not wanted:
        return True
    pc = place_cat.lower()
    for w in wanted:
        wl = w.lower().strip()
        if not wl:
            continue
        if wl in pc or pc in wl:
            return True
    return False


def _text_match(place: dict[str, Any], query: str | None) -> bool:
    if not query:
        return True
    q = query.lower()
    blob = f"{place.get('name','')} {place.get('category','')} {place.get('description','')}".lower()
    return all(tok in blob for tok in q.split() if tok)


def search_ioverlander(
    *,
    lat: float,
    lng: float,
    radius_m: float = 25000,
    max_results: int = 12,
    categories: list[str] | None = None,
    text_query: str | None = None,
    overnight_only: bool = False,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    root = data_dir or _default_data_dir()
    all_places = list(_cached_places(str(root.resolve()) if root else ""))
    radius_km = float(radius_m) / 1000.0
    wanted = list(categories or [])
    if overnight_only and not wanted:
        wanted = list(OVERNIGHT_CATEGORIES)

    hits: list[dict[str, Any]] = []
    for p in all_places:
        if not _category_match(str(p.get("category") or ""), wanted or None):
            continue
        if not _text_match(p, text_query):
            continue
        d_km = _haversine_km(lat, lng, float(p["lat"]), float(p["lng"]))
        if d_km > radius_km:
            continue
        hits.append({**p, "distance_km": round(d_km, 2), "distance_m": int(d_km * 1000)})

    hits.sort(key=lambda x: x["distance_km"])
    hits = hits[: max(1, min(int(max_results), 50))]
    return {
        "provider": "ioverlander_local",
        "data_dir": str(root),
        "index_size": len(all_places),
        "center": {"lat": lat, "lng": lng, "radius_m": radius_m},
        "categories_filter": wanted,
        "places": hits,
        "count": len(hits),
    }


def ioverlander_search_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Planner-facing tool. AI supplies lat/lng/radius/categories.

    Args:
      lat, lng (required)
      radius_m, max_results
      categories: list[str] e.g. ["Wild Camping", "Informal Campsite", "Dump Station"]
      text_query: optional keyword filter on name/desc
      overnight_only: if true and no categories, filter to overnight-ish categories
      data_dir: optional override
    """
    lat, lng = args.get("lat"), args.get("lng")
    if lat is None or lng is None:
        return {
            "answers": {
                "error": "need lat/lng (plan corridor first, then search near day-leg target)",
                "hint": "Put personal GPX/CSV under data/ioverlander/ from iOverlander Unlimited export",
            },
            "field_status": {"ioverlander": "unknown"},
        }
    try:
        data_dir = Path(args["data_dir"]) if args.get("data_dir") else None
        out = search_ioverlander(
            lat=float(lat),
            lng=float(lng),
            radius_m=float(args.get("radius_m") or 25000),
            max_results=int(args.get("max_results") or 12),
            categories=list(args.get("categories") or []) or None,
            text_query=args.get("text_query") or args.get("query"),
            overnight_only=bool(args.get("overnight_only", False)),
            data_dir=data_dir,
        )
        if out["index_size"] == 0:
            return {
                "answers": {
                    **out,
                    "error": "empty local index",
                    "hint": (
                        "Login to iOverlander Unlimited → Download Places by Country (GPX/CSV) "
                        "→ save under data/ioverlander/ (personal use only)"
                    ),
                },
                "field_status": {"ioverlander": "uncertain"},
            }
        status = "found" if out["count"] else "uncertain"
        return {"answers": out, "field_status": {"ioverlander": status}}
    except Exception as exc:  # noqa: BLE001
        return {
            "answers": {"error": str(exc)},
            "field_status": {"ioverlander": "uncertain"},
        }
