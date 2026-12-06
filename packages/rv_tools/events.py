"""Local events that may crowd campgrounds or roads — Phase 2 C6.

Providers:
  - demo fixtures (always available)
  - Ticketmaster Discovery API v2 when TICKETMASTER_API_KEY is set
"""

from __future__ import annotations

import math
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

TM_BASE = "https://app.ticketmaster.com/discovery/v2/events.json"

# Deterministic fixtures for offline / demo planning
_DEMO_EVENTS: list[dict[str, Any]] = [
    {
        "id": "demo:yosemite-half-dome-lottery-season",
        "name": "Yosemite peak weekend demand",
        "category": "tourism_surge",
        "lat": 37.75,
        "lng": -119.59,
        "impact_radius_km": 40,
        "overnight_impact": 0.75,
        "traffic_impact": 0.4,
        "notes": "Summer weekends: campgrounds often full; book early.",
    },
    {
        "id": "demo:modesto-county-fair",
        "name": "Fixture County Fair",
        "category": "fair",
        "lat": 37.64,
        "lng": -120.99,
        "impact_radius_km": 25,
        "overnight_impact": 0.55,
        "traffic_impact": 0.6,
        "notes": "Demo fair — RV parks near Modesto fill up.",
    },
    {
        "id": "demo:sf-waterfront-festival",
        "name": "Fixture Waterfront Festival",
        "category": "festival",
        "lat": 37.80,
        "lng": -122.40,
        "impact_radius_km": 15,
        "overnight_impact": 0.35,
        "traffic_impact": 0.7,
        "notes": "Demo festival near SF waterfront.",
    },
]

# Ticketmaster segment → RV impact heuristics
_SEGMENT_IMPACT: dict[str, tuple[float, float, float]] = {
    # overnight_impact, traffic_impact, impact_radius_km
    "sports": (0.7, 0.85, 30),
    "music": (0.55, 0.65, 25),
    "arts & theatre": (0.25, 0.35, 12),
    "film": (0.2, 0.3, 10),
    "miscellaneous": (0.4, 0.45, 20),
    "undefined": (0.35, 0.4, 15),
}


def _api_key() -> str:
    return (
        os.environ.get("TICKETMASTER_API_KEY", "").strip()
        or os.environ.get("TM_API_KEY", "").strip()
    )


def _parse_day(value: Any, default: date) -> date:
    if value is None:
        return default
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    s = str(value)[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return default


def _event_window(start: date, end: date, seed: str) -> tuple[str, str]:
    """Stable pseudo-window inside the trip range based on event id."""
    span = max((end - start).days, 1)
    offset = sum(ord(c) for c in seed) % span
    length = 1 + (sum(ord(c) for c in seed) % min(3, span))
    a = start + timedelta(days=offset)
    b = min(end, a + timedelta(days=length))
    return a.isoformat(), b.isoformat()


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _iso_start(d: date) -> str:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_end(d: date) -> str:
    return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _impact_for_segment(segment: str) -> tuple[float, float, float]:
    key = (segment or "miscellaneous").strip().lower()
    return _SEGMENT_IMPACT.get(key, _SEGMENT_IMPACT["miscellaneous"])


def _parse_tm_local_date(dates: dict[str, Any] | None) -> tuple[str | None, str | None]:
    if not dates:
        return None, None
    start = (dates.get("start") or {}) if isinstance(dates, dict) else {}
    end = (dates.get("end") or {}) if isinstance(dates, dict) else {}
    w0 = start.get("localDate") or (start.get("dateTime") or "")[:10] or None
    w1 = end.get("localDate") or (end.get("dateTime") or "")[:10] or w0
    return w0, w1


def _map_ticketmaster_event(
    raw: dict[str, Any],
    center_lat: float,
    center_lng: float,
) -> dict[str, Any] | None:
    venues = ((raw.get("_embedded") or {}).get("venues") or [])
    venue = venues[0] if venues else {}
    loc = venue.get("location") or {}
    try:
        vlat = float(loc.get("latitude"))
        vlng = float(loc.get("longitude"))
    except (TypeError, ValueError):
        return None

    classifications = raw.get("classifications") or []
    segment = ""
    genre = ""
    if classifications:
        c0 = classifications[0] or {}
        segment = ((c0.get("segment") or {}).get("name")) or ""
        genre = ((c0.get("genre") or {}).get("name")) or ""

    overnight, traffic, radius_km = _impact_for_segment(segment)
    # Large sports / festivals bump radius slightly when genre hints stadium/festival
    g = genre.lower()
    if any(k in g for k in ("festival", "fair", "nfl", "mlb", "nba", "nhl", "racing")):
        overnight = min(0.95, overnight + 0.1)
        traffic = min(0.95, traffic + 0.1)
        radius_km = max(radius_km, 35)

    w0, w1 = _parse_tm_local_date(raw.get("dates"))
    d_km = _haversine_km(center_lat, center_lng, vlat, vlng)
    eid = raw.get("id") or raw.get("url") or "unknown"
    name = raw.get("name") or "Untitled event"
    city = ((venue.get("city") or {}).get("name")) or ""
    state = ((venue.get("state") or {}).get("stateCode")) or ""
    place = ", ".join(p for p in (venue.get("name"), city, state) if p)

    fee = None
    ranges = raw.get("priceRanges") or []
    if ranges and isinstance(ranges, list):
        r0 = ranges[0] or {}
        cur = r0.get("currency") or "CAD"
        mn, mx = r0.get("min"), r0.get("max")
        try:
            if mn is not None and mx is not None and float(mn) != float(mx):
                fee = f"{cur} {float(mn):g}–{float(mx):g}"
            elif mn is not None:
                fee = f"{cur} {float(mn):g}+"
            elif mx is not None:
                fee = f"up to {cur} {float(mx):g}"
        except (TypeError, ValueError):
            fee = None

    return {
        "id": f"tm:{eid}",
        "name": name,
        "category": (genre or segment or "event").lower().replace(" ", "_"),
        "lat": vlat,
        "lng": vlng,
        "impact_radius_km": radius_km,
        "overnight_impact": round(overnight, 2),
        "traffic_impact": round(traffic, 2),
        "distance_km": round(d_km, 1),
        "window_start": w0,
        "window_end": w1,
        "venue": place or None,
        "url": raw.get("url"),
        "segment": segment or None,
        "genre": genre or None,
        "fee": fee,
        "price": fee,
        "notes": f"Ticketmaster · {segment or 'event'}" + (f" · {place}" if place else ""),
        "provider": "ticketmaster",
    }


def _demo_events(
    lat_f: float,
    lng_f: float,
    radius_km: float,
    start: date,
    end: date,
    max_results: int,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for ev in _DEMO_EVENTS:
        d = _haversine_km(lat_f, lng_f, ev["lat"], ev["lng"])
        if d > radius_km:
            continue
        w0, w1 = _event_window(start, end, ev["id"])
        events.append(
            {
                **ev,
                "distance_km": round(d, 1),
                "window_start": w0,
                "window_end": w1,
                "provider": "demo",
            }
        )
    events.sort(key=lambda e: (-float(e["overnight_impact"]), e["distance_km"]))
    return events[:max_results]


def _ticketmaster_events(
    lat_f: float,
    lng_f: float,
    radius_km: float,
    start: date,
    end: date,
    max_results: int,
    keyword: str | None = None,
) -> dict[str, Any]:
    key = _api_key()
    if not key:
        return {
            "events": [],
            "count": 0,
            "error": "TICKETMASTER_API_KEY not set",
            "hint": "Free key: https://developer.ticketmaster.com/ — put TICKETMASTER_API_KEY in .env",
            "mode": "live_unconfigured",
        }

    params: dict[str, Any] = {
        "apikey": key,
        "latlong": f"{lat_f},{lng_f}",
        "radius": str(max(1, int(round(radius_km)))),
        "unit": "km",
        "startDateTime": _iso_start(start),
        "endDateTime": _iso_end(end),
        "size": min(max_results, 20),
        "sort": "date,asc",
    }
    if keyword:
        params["keyword"] = keyword

    try:
        with httpx.Client(timeout=30) as client:
            r = client.get(TM_BASE, params=params)
            if r.status_code >= 400:
                return {
                    "events": [],
                    "count": 0,
                    "error": f"HTTP {r.status_code}: {r.text[:400]}",
                    "mode": "live_error",
                }
            data = r.json()
    except httpx.HTTPError as exc:
        return {
            "events": [],
            "count": 0,
            "error": f"network: {exc}",
            "mode": "live_error",
        }

    embedded = data.get("_embedded") or {}
    raw_events = embedded.get("events") or []
    events: list[dict[str, Any]] = []
    for raw in raw_events:
        mapped = _map_ticketmaster_event(raw, lat_f, lng_f)
        if mapped is None:
            continue
        if mapped.get("distance_km", 999) > radius_km:
            continue
        events.append(mapped)

    events.sort(key=lambda e: (-float(e["overnight_impact"]), e["distance_km"]))
    events = events[:max_results]
    return {
        "events": events,
        "count": len(events),
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "mode": "ticketmaster",
        "provider": "ticketmaster",
    }


def local_events_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Find local events near a place or corridor that may affect overnight/traffic.

    Args:
      lat, lng: center (required unless demo with default Yosemite)
      radius_km: search radius (default 80)
      start_date, end_date: ISO dates (default: today .. +14d)
      demo: bool — True=fixtures; False=Ticketmaster; None=auto (key→live else demo)
      keyword: optional Ticketmaster keyword filter
      max_results: int
    """
    today = date.today()
    start = _parse_day(args.get("start_date"), today)
    end = _parse_day(args.get("end_date"), today + timedelta(days=14))
    if end < start:
        start, end = end, start

    lat = args.get("lat")
    lng = args.get("lng")
    if lat is None or lng is None:
        lat, lng = 37.75, -119.59
    lat_f, lng_f = float(lat), float(lng)
    radius_km = float(args.get("radius_km") or 80)
    max_results = min(int(args.get("max_results") or 8), 20)
    keyword = args.get("keyword")
    demo = args.get("demo")

    if demo is None:
        demo = not bool(_api_key())

    if demo:
        events = _demo_events(lat_f, lng_f, radius_km, start, end, max_results)
        return {
            "answers": {
                "events": events,
                "count": len(events),
                "window": {"start": start.isoformat(), "end": end.isoformat()},
                "mode": "demo",
            },
            "field_status": {"local_events": "found" if events else "unknown"},
        }

    live = _ticketmaster_events(
        lat_f,
        lng_f,
        radius_km,
        start,
        end,
        max_results,
        keyword=str(keyword) if keyword else None,
    )
    events = live.get("events") or []
    status = "found" if events else "unknown"
    if live.get("error") and not events:
        status = "uncertain" if live.get("mode") == "live_error" else "unknown"
    return {
        "answers": live,
        "field_status": {"local_events": status},
    }
