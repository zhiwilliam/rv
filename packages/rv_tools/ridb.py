"""Recreation.gov RIDB — federal campgrounds / facilities (official API)."""

from __future__ import annotations

import math
import os
from typing import Any

import httpx

BASE = "https://ridb.recreation.gov/api/v1"


def _api_key() -> str:
    return (
        os.environ.get("RIDB_API_KEY", "").strip()
        or os.environ.get("RECREATION_GOV_API_KEY", "").strip()
    )


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def ridb_search_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Search federal recreation facilities near a point.

    Args:
      lat, lng (required)
      radius_m (default 40000)
      query: optional text
      max_results: 1..50
      activity: optional e.g. CAMPING
    """
    key = _api_key()
    if not key:
        return {
            "answers": {
                "error": "RIDB_API_KEY not set",
                "hint": "Free key: https://ridb.recreation.gov/ — put RIDB_API_KEY in .env",
            },
            "field_status": {"ridb": "unknown"},
        }

    lat, lng = args.get("lat"), args.get("lng")
    if lat is None or lng is None:
        return {
            "answers": {"error": "need lat/lng"},
            "field_status": {"ridb": "unknown"},
        }

    radius_m = float(args.get("radius_m") or 40000)
    radius_miles = max(1.0, radius_m / 1609.34)
    max_results = min(int(args.get("max_results") or 15), 50)
    query = args.get("query") or args.get("text_query") or ""

    params: dict[str, Any] = {
        "latitude": float(lat),
        "longitude": float(lng),
        "radius": round(radius_miles, 2),
        "limit": max_results,
        "offset": 0,
    }
    if query:
        params["query"] = str(query)
    activity = args.get("activity")
    if activity:
        params["activity"] = str(activity)

    try:
        with httpx.Client(timeout=30) as client:
            r = client.get(
                f"{BASE}/facilities",
                params=params,
                headers={"apikey": key, "accept": "application/json"},
            )
            if r.status_code >= 400:
                return {
                    "answers": {"error": f"HTTP {r.status_code}: {r.text[:400]}"},
                    "field_status": {"ridb": "uncertain"},
                }
            data = r.json()

        places = []
        for f in data.get("RECDATA") or []:
            flat = f.get("FacilityLatitude")
            flng = f.get("FacilityLongitude")
            if flat is None or flng is None:
                continue
            try:
                flat_f, flng_f = float(flat), float(flng)
            except (TypeError, ValueError):
                continue
            d_km = _haversine_km(float(lat), float(lng), flat_f, flng_f)
            places.append(
                {
                    "id": f"ridb:{f.get('FacilityID')}",
                    "name": f.get("FacilityName"),
                    "lat": flat_f,
                    "lng": flng_f,
                    "category": f.get("FacilityTypeDescription") or "Federal Facility",
                    "description": (f.get("FacilityDescription") or "")[:500],
                    "reservation_url": f.get("FacilityReservationURL") or f.get("StayLimit"),
                    "phone": f.get("FacilityPhone"),
                    "distance_km": round(d_km, 2),
                    "provider": "ridb",
                    "raw_type": f.get("FacilityTypeDescription"),
                }
            )
        places.sort(key=lambda x: x["distance_km"])
        return {
            "answers": {
                "provider": "ridb",
                "center": {"lat": lat, "lng": lng, "radius_m": radius_m},
                "places": places,
                "count": len(places),
            },
            "field_status": {"ridb": "found" if places else "uncertain"},
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "answers": {"error": str(exc)},
            "field_status": {"ridb": "uncertain"},
        }
