"""Google Maps Routes API (v2) + light helpers."""

from __future__ import annotations

import os
from typing import Any

import httpx


def _api_key() -> str:
    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not set (put it in .env)")
    return key


def has_maps_api_key() -> bool:
    return bool(os.environ.get("GOOGLE_MAPS_API_KEY", "").strip())


def _waypoint(place: str | dict[str, Any]) -> dict[str, Any]:
    """Build a Routes API v2 Waypoint from an address string or lat/lng dict."""
    if isinstance(place, dict):
        if "address" in place or "location" in place or "placeId" in place:
            return dict(place)
        lat = place.get("lat", place.get("latitude"))
        lng = place.get("lng", place.get("longitude"))
        if lat is not None and lng is not None:
            return {
                "location": {
                    "latLng": {"latitude": float(lat), "longitude": float(lng)}
                }
            }
    return {"address": str(place)}


def compute_routes(
    origin: str | dict[str, Any],
    destination: str | dict[str, Any],
    *,
    alternatives: bool = False,
    intermediates: list[dict[str, Any]] | None = None,
    travel_mode: str = "DRIVE",
) -> dict[str, Any]:
    """Call Routes API v2 computeRoutes.

    origin/destination: address string or {"lat": …, "lng": …}.
    intermediates: optional list of Waypoint dicts
      e.g. {"location": {"latLng": {"latitude": …, "longitude": …}}, "via": true}
    travel_mode: DRIVE | BICYCLE | WALK | TWO_WHEELER | TRANSIT
    """
    mode = (travel_mode or "DRIVE").upper()
    if mode not in ("DRIVE", "BICYCLE", "WALK", "TWO_WHEELER", "TRANSIT"):
        mode = "DRIVE"
    body: dict[str, Any] = {
        "origin": _waypoint(origin),
        "destination": _waypoint(destination),
        "travelMode": mode,
        "computeAlternativeRoutes": alternatives,
        "languageCode": "en-US",
        "units": "METRIC",
    }
    if mode == "DRIVE":
        body["routingPreference"] = "TRAFFIC_UNAWARE"
    if intermediates:
        body["intermediates"] = intermediates[:25]
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": _api_key(),
        "X-Goog-FieldMask": (
            "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline,"
            "routes.legs.distanceMeters,routes.legs.duration,"
            "routes.legs.polyline.encodedPolyline,"
            "routes.legs.startLocation,routes.legs.endLocation,"
            "routes.description,routes.warnings"
        ),
    }
    with httpx.Client(timeout=30) as client:
        r = client.post(
            "https://routes.googleapis.com/directions/v2:computeRoutes",
            headers=headers,
            json=body,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Routes API HTTP {r.status_code}: {r.text[:500]}")
        return r.json()


def route_through_coords(
    points: list[dict[str, Any]],
    *,
    travel_mode: str = "DRIVE",
) -> dict[str, Any] | None:
    """One Routes API call through ordered lat/lng stopovers; returns per-leg summaries.

    Middle points are stopovers (not via), so Google returns one leg between each pair.
    Max 25 intermediates (Google limit) — extras are dropped from the middle.
    """
    geo = [
        p
        for p in points
        if isinstance(p, dict) and p.get("lat") is not None and p.get("lng") is not None
    ]
    if len(geo) < 2 or not has_maps_api_key():
        return None
    # Deduplicate consecutive near-identical points
    cleaned: list[dict[str, Any]] = [geo[0]]
    for p in geo[1:]:
        prev = cleaned[-1]
        if abs(float(p["lat"]) - float(prev["lat"])) < 1e-5 and abs(
            float(p["lng"]) - float(prev["lng"])
        ) < 1e-5:
            continue
        cleaned.append(p)
    if len(cleaned) < 2:
        return None
    # Trim to origin + ≤25 intermediates + destination
    if len(cleaned) > 27:
        head, tail = cleaned[0], cleaned[-1]
        mid = cleaned[1:-1]
        step = max(1, len(mid) / 25)
        picked = [mid[int(i * step)] for i in range(25)]
        cleaned = [head, *picked, tail]

    origin, dest = cleaned[0], cleaned[-1]
    intermediates = [
        {
            "location": {
                "latLng": {"latitude": float(p["lat"]), "longitude": float(p["lng"])}
            },
            "via": False,
        }
        for p in cleaned[1:-1]
    ]
    try:
        raw = compute_routes(
            {"lat": float(origin["lat"]), "lng": float(origin["lng"])},
            {"lat": float(dest["lat"]), "lng": float(dest["lng"])},
            intermediates=intermediates or None,
            travel_mode=travel_mode,
        )
    except Exception:  # noqa: BLE001
        return None
    summary = _summarize_route(raw)
    routes = summary.get("routes") or []
    if not routes:
        return None
    r0 = routes[0]
    return {
        "points": cleaned,
        "legs": r0.get("legs") or [],
        "distance_km": float(r0.get("distance_km") or 0),
        "duration_s": int(r0.get("duration_s") or 0),
        "overview_polyline": r0.get("overview_polyline") or "",
        "provider": "google_routes_v2",
        "travel_mode": travel_mode,
        "mode": "google",
    }


def route_between_coords(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    *,
    travel_mode: str = "DRIVE",
) -> dict[str, Any] | None:
    """One-leg Google route summary, or None if unavailable / empty."""
    batch = route_through_coords(
        [{"lat": lat1, "lng": lng1}, {"lat": lat2, "lng": lng2}],
        travel_mode=travel_mode,
    )
    if not batch:
        return None
    legs = batch.get("legs") or []
    if not legs:
        return None
    leg0 = legs[0]
    return {
        "distance_km": round(int(leg0.get("distance_m") or 0) / 1000.0, 2),
        "duration_min": max(1, int(round(int(leg0.get("duration_s") or 0) / 60))),
        "duration_s": int(leg0.get("duration_s") or 0),
        "overview_polyline": leg0.get("polyline") or batch.get("overview_polyline") or "",
        "provider": "google_routes_v2",
        "travel_mode": travel_mode,
        "mode": "google",
    }


def _parse_duration_s(duration: str | None) -> int:
    # e.g. "1234s"
    if not duration:
        return 0
    if duration.endswith("s"):
        try:
            return int(float(duration[:-1]))
        except ValueError:
            return 0
    return 0


def _summarize_route(data: dict[str, Any]) -> dict[str, Any]:
    routes = data.get("routes") or []
    out_routes = []
    for i, route in enumerate(routes):
        total_m = int(route.get("distanceMeters") or 0)
        total_s = _parse_duration_s(route.get("duration"))
        legs_out = []
        for leg in route.get("legs") or []:
            dist = int(leg.get("distanceMeters") or 0)
            dur = _parse_duration_s(leg.get("duration"))
            leg_poly = ((leg.get("polyline") or {}).get("encodedPolyline")) or ""
            legs_out.append(
                {
                    "distance_m": dist,
                    "duration_s": dur,
                    "distance_text": f"{round(dist/1000, 1)} km",
                    "duration_text": f"{round(dur/60)} min",
                    "polyline": leg_poly,
                }
            )
            if not total_m:
                total_m += dist
            if not total_s:
                total_s += dur
        poly = ((route.get("polyline") or {}).get("encodedPolyline")) or ""
        out_routes.append(
            {
                "route_index": i,
                "summary": route.get("description") or f"route_{i}",
                "legs": legs_out,
                "distance_m": total_m,
                "duration_s": total_s,
                "distance_km": round(total_m / 1000, 1),
                "duration_hours": round(total_s / 3600, 2),
                "overview_polyline": poly,
                "warnings": route.get("warnings") or [],
            }
        )
    return {
        "provider": "google_routes_v2",
        "routes": out_routes,
        "selected_route_index": 0,
    }


def route_maps_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Planner/Search-compatible tool for capability=route_maps.

    When spatial_hints contain avoid_polygons or preferred_overnight, delegates to
    route replan (via waypoints). Pass demo=true for offline geometry.
    """
    spatial = args.get("spatial_hints") or {}
    has_spatial = bool(
        spatial.get("avoid_polygons")
        or spatial.get("preferred_overnight")
        or spatial.get("selected_stops")
    )
    if has_spatial or args.get("demo") or args.get("replan"):
        from rv_tools.route_replan import route_replan_tool

        return route_replan_tool("route_replan", args)

    origin = (args.get("origin") or {}).get("place") or args.get("origin") or args.get("from")
    dest = (args.get("destination") or {}).get("place") or args.get("destination") or args.get("to")
    if not origin or not dest:
        return {
            "answers": {"error": "origin/destination required"},
            "field_status": {"route": "unknown"},
        }
    try:
        intermediates = args.get("intermediates") or []
        raw = compute_routes(
            origin if isinstance(origin, dict) else str(origin),
            dest if isinstance(dest, dict) else str(dest),
            alternatives=bool(args.get("alternatives")),
            intermediates=list(intermediates) if intermediates else None,
            travel_mode=str(args.get("travel_mode") or "DRIVE"),
        )
        summary = _summarize_route(raw)
        if not summary.get("routes"):
            return {
                "answers": {"error": "no routes returned", "raw_keys": list(raw.keys())},
                "field_status": {"route": "uncertain"},
            }
        return {"answers": summary, "field_status": {"route": "found"}}
    except Exception as exc:  # noqa: BLE001
        return {
            "answers": {"error": str(exc)},
            "field_status": {"route": "uncertain"},
        }


def encode_polyline(coords: list[tuple[float, float]]) -> str:
    """Encode (lat, lng) list to Google polyline algorithm."""

    def _encode_signed(num: int) -> str:
        num = num << 1
        if num < 0:
            num = ~num
        out = []
        while num >= 0x20:
            out.append(chr((0x20 | (num & 0x1F)) + 63))
            num >>= 5
        out.append(chr(num + 63))
        return "".join(out)

    last_lat = 0
    last_lng = 0
    result: list[str] = []
    for lat, lng in coords:
        ilat = int(round(lat * 1e5))
        ilng = int(round(lng * 1e5))
        result.append(_encode_signed(ilat - last_lat))
        result.append(_encode_signed(ilng - last_lng))
        last_lat, last_lng = ilat, ilng
    return "".join(result)


def decode_polyline(polyline: str) -> list[tuple[float, float]]:
    """Decode Google encoded polyline to (lat, lng) list."""
    coordinates: list[tuple[float, float]] = []
    index = 0
    lat = 0
    lng = 0
    length = len(polyline)
    while index < length:
        result = 0
        shift = 0
        while True:
            b = ord(polyline[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result >> 1) if result & 1 else (result >> 1)
        lat += dlat
        result = 0
        shift = 0
        while True:
            b = ord(polyline[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlng = ~(result >> 1) if result & 1 else (result >> 1)
        lng += dlng
        coordinates.append((lat / 1e5, lng / 1e5))
    return coordinates


def sample_polyline(
    polyline: str,
    *,
    max_samples: int = 6,
) -> list[tuple[float, float]]:
    """Evenly sample points along an encoded polyline for corridor searches."""
    coords = decode_polyline(polyline)
    if not coords:
        return []
    if len(coords) <= max_samples:
        return coords
    step = (len(coords) - 1) / (max_samples - 1)
    return [coords[int(round(i * step))] for i in range(max_samples)]


def polyline_to_gpx(polyline: str, name: str = "rv-route") -> str:
    coords = decode_polyline(polyline)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="rv-travel-planner">',
        f"  <trk><name>{name}</name><trkseg>",
    ]
    for lat, lng in coords:
        lines.append(f'    <trkpt lat="{lat}" lon="{lng}"></trkpt>')
    lines += ["  </trkseg></trk>", "</gpx>"]
    return "\n".join(lines)


# Back-compat alias
_decode_polyline = decode_polyline
