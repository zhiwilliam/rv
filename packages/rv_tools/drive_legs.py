"""Distance / drive-time estimates between parking / stop points."""

from __future__ import annotations

import math
from typing import Any

# Fallback when no transport profile is set
_DEFAULT_TRANSPORT = "rv"

# Average moving speeds (km/h). Long legs use highway; short legs stay urban.
_TRANSPORT_SPEED: dict[str, dict[str, float]] = {
    "rv": {"urban": 38.0, "rural": 62.0, "highway": 82.0},
    "car": {"urban": 42.0, "rural": 70.0, "highway": 95.0},
    "motorcycle": {"urban": 40.0, "rural": 70.0, "highway": 95.0},
    "bicycle": {"urban": 14.0, "rural": 16.0, "highway": 16.0},
    "walk": {"urban": 4.5, "rural": 4.5, "highway": 4.5},
}


def normalize_transport(mode: str | None) -> str:
    m = (mode or _DEFAULT_TRANSPORT).strip().lower()
    aliases = {
        "motorhome": "rv",
        "camper": "rv",
        "van": "rv",
        "房车": "rv",
        "auto": "car",
        "sedan": "car",
        "suv": "car",
        "bike": "bicycle",
        "ebike": "bicycle",
        "cycling": "bicycle",
        "foot": "walk",
        "hiking": "walk",
    }
    m = aliases.get(m, m)
    return m if m in _TRANSPORT_SPEED else _DEFAULT_TRANSPORT


def road_km_from_straight(straight_km: float) -> float:
    """Apply a distance-dependent road factor (highways are closer to great-circle)."""
    if straight_km < 15:
        factor = 1.40
    elif straight_km < 80:
        factor = 1.30
    else:
        factor = 1.18
    return round(straight_km * factor, 2)


def speed_kmh_for_leg(road_km: float, transport: str = _DEFAULT_TRANSPORT) -> float:
    """Pick an average speed for the whole leg from transport + distance band."""
    cfg = _TRANSPORT_SPEED[normalize_transport(transport)]
    if road_km < 12:
        return cfg["urban"]
    if road_km < 60:
        # Blend urban → rural
        t = (road_km - 12) / 48.0
        return cfg["urban"] * (1 - t) + cfg["rural"] * t
    if road_km < 120:
        t = (road_km - 60) / 60.0
        return cfg["rural"] * (1 - t) + cfg["highway"] * t
    return cfg["highway"]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def estimate_drive_minutes(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    *,
    speed_kmh: float | None = None,
    transport: str = _DEFAULT_TRANSPORT,
) -> dict[str, Any]:
    """Straight-line distance + rough drive time by transport mode."""
    mode = normalize_transport(transport)
    straight = haversine_km(lat1, lng1, lat2, lng2)
    road_km = road_km_from_straight(straight)
    speed = float(speed_kmh) if speed_kmh is not None else speed_kmh_for_leg(road_km, mode)
    minutes = max(1, int(round((road_km / max(speed, 3.0)) * 60)))
    return {
        "distance_km": road_km,
        "straight_km": round(straight, 2),
        "duration_min": minutes,
        "speed_kmh": round(speed, 1),
        "transport": mode,
        "mode": "estimate",
    }


def google_travel_mode(transport: str = _DEFAULT_TRANSPORT) -> str:
    """Map traveler transport to Google Routes API travelMode."""
    mode = normalize_transport(transport)
    return {
        "rv": "DRIVE",
        "car": "DRIVE",
        "motorcycle": "TWO_WHEELER",
        "bicycle": "BICYCLE",
        "walk": "WALK",
    }.get(mode, "DRIVE")


def _route_cache_key(
    lat1: float, lng1: float, lat2: float, lng2: float, travel_mode: str
) -> str:
    return (
        f"{round(lat1, 4)},{round(lng1, 4)}|"
        f"{round(lat2, 4)},{round(lng2, 4)}|{travel_mode}"
    )


_GOOGLE_LEG_CACHE: dict[str, dict[str, Any]] = {}

# Continuous driving (one leg without an itinerary stop) before a rest break
REST_AFTER_CONTINUOUS_KM = 100.0
REST_DURATION_MIN = 20


def _cache_put_leg(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    *,
    travel_mode: str,
    payload: dict[str, Any],
) -> None:
    _GOOGLE_LEG_CACHE[_route_cache_key(lat1, lng1, lat2, lng2, travel_mode)] = dict(payload)


def _leg_payload_from_google(
    *,
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    transport: str,
    travel_mode: str,
    distance_km: float,
    duration_min: int,
    polyline: str = "",
) -> dict[str, Any]:
    straight = haversine_km(lat1, lng1, lat2, lng2)
    mins = max(1, int(duration_min))
    return {
        "distance_km": round(float(distance_km), 2),
        "straight_km": round(straight, 2),
        "duration_min": mins,
        "speed_kmh": round(float(distance_km) / (mins / 60.0), 1) if mins else None,
        "transport": transport,
        "travel_mode": travel_mode,
        "mode": "google",
        "provider": "google_routes_v2",
        "overview_polyline": polyline or "",
    }


def prefetch_google_chain(
    stops: list[dict[str, Any]],
    *,
    transport: str = _DEFAULT_TRANSPORT,
) -> dict[str, Any] | None:
    """One Routes API call for the whole stop chain; fills pairwise leg cache.

    Avoids N sequential Google calls (rate limits) when building a day's schedule.
    """
    import os

    if os.environ.get("RV_DRIVE_ESTIMATE_ONLY", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        return None
    from rv_tools.maps import has_maps_api_key, route_through_coords

    if not has_maps_api_key():
        return None
    geo = [s for s in stops if s.get("lat") is not None and s.get("lng") is not None]
    if len(geo) < 2:
        return None
    mode = normalize_transport(transport)
    gmode = google_travel_mode(mode)
    batch = route_through_coords(geo, travel_mode=gmode)
    if not batch and gmode == "TWO_WHEELER":
        batch = route_through_coords(geo, travel_mode="DRIVE")
        gmode = "DRIVE"
    if not batch:
        return None
    points = batch.get("points") or geo
    legs = batch.get("legs") or []
    # Align legs to consecutive cleaned points from the API response
    n = min(len(legs), len(points) - 1)
    for i in range(n):
        a, b = points[i], points[i + 1]
        leg = legs[i]
        dist_km = int(leg.get("distance_m") or 0) / 1000.0
        dur_min = max(1, int(round(int(leg.get("duration_s") or 0) / 60)))
        payload = _leg_payload_from_google(
            lat1=float(a["lat"]),
            lng1=float(a["lng"]),
            lat2=float(b["lat"]),
            lng2=float(b["lng"]),
            transport=mode,
            travel_mode=gmode,
            distance_km=dist_km,
            duration_min=dur_min,
            polyline=str(leg.get("polyline") or ""),
        )
        _cache_put_leg(
            float(a["lat"]),
            float(a["lng"]),
            float(b["lat"]),
            float(b["lng"]),
            travel_mode=gmode,
            payload=payload,
        )
    return batch


def google_drive_minutes(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    *,
    transport: str = _DEFAULT_TRANSPORT,
) -> dict[str, Any] | None:
    """Query Google Routes API for road distance/duration; None if unavailable."""
    import os

    if os.environ.get("RV_DRIVE_ESTIMATE_ONLY", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        return None
    from rv_tools.maps import has_maps_api_key, route_between_coords

    if not has_maps_api_key():
        return None
    mode = normalize_transport(transport)
    gmode = google_travel_mode(mode)
    key = _route_cache_key(lat1, lng1, lat2, lng2, gmode)
    if key in _GOOGLE_LEG_CACHE:
        return dict(_GOOGLE_LEG_CACHE[key])
    hit = route_between_coords(lat1, lng1, lat2, lng2, travel_mode=gmode)
    if not hit or not hit.get("duration_min"):
        # TWO_WHEELER may be unavailable — retry as DRIVE
        if gmode == "TWO_WHEELER":
            hit = route_between_coords(lat1, lng1, lat2, lng2, travel_mode="DRIVE")
            if hit:
                hit = {**hit, "travel_mode": "DRIVE"}
                gmode = "DRIVE"
        if not hit or not hit.get("duration_min"):
            return None
    out = _leg_payload_from_google(
        lat1=lat1,
        lng1=lng1,
        lat2=lat2,
        lng2=lng2,
        transport=mode,
        travel_mode=hit.get("travel_mode") or gmode,
        distance_km=float(hit["distance_km"]),
        duration_min=int(hit["duration_min"]),
        polyline=str(hit.get("overview_polyline") or ""),
    )
    _cache_put_leg(lat1, lng1, lat2, lng2, travel_mode=out["travel_mode"], payload=out)
    return out


def resolve_drive_minutes(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    *,
    transport: str = _DEFAULT_TRANSPORT,
    allow_google: bool = True,
) -> dict[str, Any]:
    """Prefer Google Routes; fall back to offline estimate."""
    if allow_google:
        g = google_drive_minutes(lat1, lng1, lat2, lng2, transport=transport)
        if g:
            return g
    return estimate_drive_minutes(lat1, lng1, lat2, lng2, transport=transport)


def _point_along_polyline_at_km(
    coords: list[tuple[float, float]],
    target_km: float,
) -> tuple[float, float] | None:
    """Return lat/lng at approximately target_km along a polyline."""
    if len(coords) < 2 or target_km <= 0:
        return None
    traveled = 0.0
    for i in range(len(coords) - 1):
        a, b = coords[i], coords[i + 1]
        seg = haversine_km(a[0], a[1], b[0], b[1])
        if seg <= 1e-9:
            continue
        if traveled + seg >= target_km:
            t = (target_km - traveled) / seg
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        traveled += seg
    return coords[-1]


def _interpolate_along_segment(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    frac: float,
) -> tuple[float, float]:
    f = max(0.0, min(1.0, frac))
    return (lat1 + (lat2 - lat1) * f, lng1 + (lng2 - lng1) * f)


def find_rest_stop_near(
    lat: float,
    lng: float,
    *,
    lang: str = "zh",
    index: int = 1,
) -> dict[str, Any]:
    """Find a nearby rest-friendly place; fall back to a labeled roadside point."""
    picked: dict[str, Any] | None = None
    try:
        from rv_tools.places import places_search_tool

        out = places_search_tool(
            "places_search",
            {
                "lat": lat,
                "lng": lng,
                "radius_m": 10000,
                "included_types": [
                    "rest_stop",
                    "gas_station",
                    "park",
                    "convenience_store",
                ],
                "max_results": 6,
                "language": "zh" if lang == "zh" else "en",
            },
        )
        places = (out.get("answers") or {}).get("places") or []
        prefer = ("rest_stop", "gas_station", "park", "convenience_store")
        ranked: list[tuple[int, dict[str, Any]]] = []
        for p in places:
            if p.get("lat") is None or p.get("lng") is None:
                continue
            types = [str(t).lower() for t in (p.get("types") or [])]
            score = 99
            for i, key in enumerate(prefer):
                if any(key in t for t in types):
                    score = i
                    break
            ranked.append((score, p))
        ranked.sort(key=lambda x: x[0])
        if ranked:
            picked = ranked[0][1]
    except Exception:  # noqa: BLE001
        picked = None

    if picked:
        return {
            "id": picked.get("id") or f"rest:{round(lat, 4)}:{round(lng, 4)}",
            "name": picked.get("name")
            or (f"途中休息站 #{index}" if lang == "zh" else f"Rest stop #{index}"),
            "lat": float(picked["lat"]),
            "lng": float(picked["lng"]),
            "kind": "rest",
            "category": "rest_stop",
            "dwell_min": REST_DURATION_MIN,
            "address": picked.get("address"),
        }
    return {
        "id": f"rest:{round(lat, 4)}:{round(lng, 4)}",
        "name": f"途中休息站 #{index}" if lang == "zh" else f"Rest stop #{index}",
        "lat": lat,
        "lng": lng,
        "kind": "rest",
        "category": "rest_stop",
        "dwell_min": REST_DURATION_MIN,
    }


def continuous_drive_rest_targets(
    distance_km: float,
    *,
    every_km: float = REST_AFTER_CONTINUOUS_KM,
) -> list[float]:
    """Km marks along ONE continuous drive where a rest is required.

    Only when uninterrupted driving reaches ~100 km (not total trip mileage).
    Example: 270 km continuous → rests at 100 and 200 km; a 40 km hop → none.
    """
    if distance_km < every_km:
        return []
    marks: list[float] = []
    mark = every_km
    # Leave a little room before the destination so the last rest isn't at arrival
    while mark <= distance_km - 25:
        marks.append(mark)
        mark += every_km
    return marks


def plan_rests_for_continuous_leg(
    a: dict[str, Any],
    b: dict[str, Any],
    leg: dict[str, Any],
    *,
    lang: str = "zh",
    transport: str = _DEFAULT_TRANSPORT,
    allow_google: bool = True,
) -> list[dict[str, Any]]:
    """If this single drive is long enough, find nearby rest stops along it.

    Returns rest-stop place dicts to insert between a and b (may be empty).
    """
    dist = float(leg.get("distance_km") or 0)
    marks = continuous_drive_rest_targets(dist)
    if not marks:
        return []

    coords: list[tuple[float, float]] = []
    poly = str(leg.get("overview_polyline") or "")
    if poly:
        try:
            from rv_tools.maps import decode_polyline

            coords = decode_polyline(poly)
        except Exception:  # noqa: BLE001
            coords = []

    rests: list[dict[str, Any]] = []
    for i, km in enumerate(marks, start=1):
        if coords:
            pt = _point_along_polyline_at_km(coords, km)
        else:
            pt = _interpolate_along_segment(
                float(a["lat"]),
                float(a["lng"]),
                float(b["lat"]),
                float(b["lng"]),
                km / max(dist, 1.0),
            )
        if not pt:
            continue
        rests.append(find_rest_stop_near(pt[0], pt[1], lang=lang, index=i))
    return rests


def prepare_route_chain(
    planned_stops: list[dict[str, Any]],
    *,
    lang: str = "zh",
    transport: str = _DEFAULT_TRANSPORT,
    allow_google: bool = True,
) -> tuple[list[dict[str, Any]], dict[tuple[str, str], list[dict[str, Any]]]]:
    """Batch-route the FULL trip stop list; insert rests only on long continuous drives.

    Call once with every waypoint across all days (not per-day). Uses at most ~2
    Google Routes requests for the whole trip (planned chain, then with rests).

    Returns (expanded_stop_chain, rests_between) where rests_between maps
    (from_key, to_key) → rest places for that continuous leg.
    """
    geo = [dict(s) for s in planned_stops if s.get("lat") is not None and s.get("lng") is not None]
    rests_between: dict[tuple[str, str], list[dict[str, Any]]] = {}
    if len(geo) < 2:
        return geo, rests_between

    def _key(p: dict[str, Any]) -> str:
        return f"{round(float(p['lat']), 4)},{round(float(p['lng']), 4)}"

    # 1) One batched call for all planned itinerary stops
    if allow_google:
        prefetch_google_chain(geo, transport=transport)

    expanded: list[dict[str, Any]] = [geo[0]]
    for i in range(len(geo) - 1):
        a, b = geo[i], geo[i + 1]
        leg = resolve_drive_minutes(
            float(a["lat"]),
            float(a["lng"]),
            float(b["lat"]),
            float(b["lng"]),
            transport=transport,
            allow_google=allow_google,
        )
        gmode = google_travel_mode(transport)
        cached = _GOOGLE_LEG_CACHE.get(
            _route_cache_key(
                float(a["lat"]), float(a["lng"]), float(b["lat"]), float(b["lng"]), gmode
            )
        )
        if cached and cached.get("overview_polyline"):
            leg = {**leg, "overview_polyline": cached["overview_polyline"]}
        rests = plan_rests_for_continuous_leg(
            a, b, leg, lang=lang, transport=transport, allow_google=allow_google
        )
        if rests:
            rests_between[(_key(a), _key(b))] = rests
            expanded.extend(rests)
        expanded.append(b)

    # 2) One batched call through planned + rest waypoints (accurate sub-leg times)
    if allow_google and rests_between:
        prefetch_google_chain(expanded, transport=transport)

    return expanded, rests_between


# Back-compat alias
prepare_day_route_chain = prepare_route_chain


def rests_between_stops(
    a: dict[str, Any] | None,
    b: dict[str, Any] | None,
    rests_map: dict[tuple[str, str], list[dict[str, Any]]] | None,
) -> list[dict[str, Any]]:
    if not a or not b or not rests_map:
        return []
    if a.get("lat") is None or b.get("lat") is None:
        return []
    key = (
        f"{round(float(a['lat']), 4)},{round(float(a['lng']), 4)}",
        f"{round(float(b['lat']), 4)},{round(float(b['lng']), 4)}",
    )
    return list(rests_map.get(key) or [])


def _leg_label(
    a: dict[str, Any],
    b: dict[str, Any],
    est: dict[str, Any],
    *,
    lang: str,
) -> str:
    mode_zh = {
        "rv": "RV",
        "car": "轿车",
        "motorcycle": "摩托",
        "bicycle": "自行车",
        "walk": "步行",
    }.get(est.get("transport") or "", est.get("transport") or "")
    src = (
        "Google Maps"
        if est.get("mode") == "google"
        else ("估算" if lang == "zh" else "estimate")
    )
    if lang == "zh":
        return (
            f"{a.get('name') or '?'} → {b.get('name') or '?'}："
            f"约 {est['distance_km']} km / {est['duration_min']} 分钟"
            f"（{mode_zh} · {src}）"
        )
    return (
        f"{a.get('name') or '?'} → {b.get('name') or '?'}:"
        f" ~{est['distance_km']} km / {est['duration_min']} min"
        f" ({est.get('transport')} · {src})"
    )


def pair_drive(
    a: dict[str, Any],
    b: dict[str, Any],
    *,
    lang: str = "zh",
    transport: str = _DEFAULT_TRANSPORT,
    allow_google: bool = True,
) -> dict[str, Any] | None:
    if a.get("lat") is None or a.get("lng") is None:
        return None
    if b.get("lat") is None or b.get("lng") is None:
        return None
    est = resolve_drive_minutes(
        float(a["lat"]),
        float(a["lng"]),
        float(b["lat"]),
        float(b["lng"]),
        transport=transport,
        allow_google=allow_google,
    )
    return {
        "from_id": a.get("id"),
        "from_name": a.get("name"),
        "to_id": b.get("id"),
        "to_name": b.get("name"),
        "from_kind": a.get("kind"),
        "to_kind": b.get("kind"),
        **est,
        "label": _leg_label(a, b, est, lang=lang),
    }


def build_drive_legs(
    stops: list[dict[str, Any]],
    *,
    lang: str = "zh",
    transport: str = _DEFAULT_TRANSPORT,
    allow_google: bool = True,
) -> list[dict[str, Any]]:
    """Ordered pairwise drive legs between geo stops (uses batched cache when warm)."""
    geo = [s for s in stops if s.get("lat") is not None and s.get("lng") is not None]
    if allow_google and len(geo) >= 2:
        gmode = google_travel_mode(transport)
        needs = False
        for i in range(len(geo) - 1):
            a, b = geo[i], geo[i + 1]
            key = _route_cache_key(
                float(a["lat"]), float(a["lng"]), float(b["lat"]), float(b["lng"]), gmode
            )
            if key not in _GOOGLE_LEG_CACHE:
                needs = True
                break
        if needs:
            prefetch_google_chain(geo, transport=transport)
    legs: list[dict[str, Any]] = []
    for i in range(len(geo) - 1):
        leg = pair_drive(
            geo[i],
            geo[i + 1],
            lang=lang,
            transport=transport,
            allow_google=allow_google,
        )
        if leg:
            legs.append(leg)
    return legs


def axis_progress(
    lat: float,
    lng: float,
    origin: tuple[float, float],
    destination: tuple[float, float],
) -> float:
    """
    Scalar progress of a point along origin→destination (0 at origin, 1 at dest).
    Used to prefer along-corridor ordering and avoid backtracking.
    """
    o_lat, o_lng = origin
    d_lat, d_lng = destination
    vx, vy = d_lat - o_lat, d_lng - o_lng
    wx, wy = lat - o_lat, lng - o_lng
    denom = vx * vx + vy * vy
    if denom < 1e-14:
        return 0.0
    return (wx * vx + wy * vy) / denom


def progress_on_polyline(
    lat: float,
    lng: float,
    coords: list[tuple[float, float]] | list[list[float]],
) -> float:
    """Normalized progress [0,1] of nearest point along a route polyline."""
    if not coords:
        return 0.0
    if len(coords) == 1:
        return 0.0
    best_t = 0.0
    best_d2 = float("inf")
    nseg = len(coords) - 1
    for i in range(nseg):
        a = coords[i]
        b = coords[i + 1]
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        vx, vy = bx - ax, by - ay
        wx, wy = lat - ax, lng - ay
        denom = vx * vx + vy * vy
        t = 0.0 if denom < 1e-14 else max(0.0, min(1.0, (wx * vx + wy * vy) / denom))
        px, py = ax + t * vx, ay + t * vy
        d2 = (lat - px) ** 2 + (lng - py) ** 2
        if d2 < best_d2:
            best_d2 = d2
            best_t = (i + t) / nseg
    return best_t


def order_along_corridor(
    stops: list[dict[str, Any]],
    *,
    origin: tuple[float, float] | None = None,
    destination: tuple[float, float] | None = None,
    route_coords: list[tuple[float, float]] | list[list[float]] | None = None,
) -> list[dict[str, Any]]:
    """
    Sort geo stops along the trip corridor (polyline if given, else origin→dest).
    Non-geo items keep relative order at the end.
    """
    geo: list[tuple[int, dict[str, Any]]] = []
    other: list[dict[str, Any]] = []
    for i, s in enumerate(stops):
        if s.get("lat") is not None and s.get("lng") is not None:
            geo.append((i, s))
        else:
            other.append(s)
    if not geo:
        return list(stops)

    if route_coords and len(route_coords) >= 2:
        scored = [
            (progress_on_polyline(float(s["lat"]), float(s["lng"]), route_coords), i, s)
            for i, s in geo
        ]
    elif origin and destination:
        scored = [
            (
                axis_progress(float(s["lat"]), float(s["lng"]), origin, destination),
                i,
                s,
            )
            for i, s in geo
        ]
    else:
        # Fall back: west→east then south→north (typical Canada corridor bias)
        scored = [((float(s["lng"]), float(s["lat"])), i, s) for i, s in geo]

    scored.sort(key=lambda x: (x[0], x[1]))
    return [s for _, _, s in scored] + other


def order_stops_minimize_backtrack(
    stops: list[dict[str, Any]],
    *,
    start: dict[str, Any] | tuple[float, float] | None = None,
    end: dict[str, Any] | tuple[float, float] | None = None,
) -> list[dict[str, Any]]:
    """
    Order day's parking stops to follow the corridor and avoid U-turns.

    Uses axis progress when start/end are known; otherwise greedy nearest-neighbor
    with a mild forward preference.
    """

    def _xy(p: dict[str, Any] | tuple[float, float] | None) -> tuple[float, float] | None:
        if p is None:
            return None
        if isinstance(p, (tuple, list)) and len(p) >= 2:
            return float(p[0]), float(p[1])
        if isinstance(p, dict) and p.get("lat") is not None and p.get("lng") is not None:
            return float(p["lat"]), float(p["lng"])
        return None

    origin = _xy(start)
    destination = _xy(end)
    geo = [dict(s) for s in stops if s.get("lat") is not None and s.get("lng") is not None]
    if len(geo) <= 1:
        return geo

    if origin and destination:
        ordered = order_along_corridor(geo, origin=origin, destination=destination)
        # Light 2-opt pass: swap adjacent if it shortens and doesn't reverse axis progress
        improved = list(ordered)
        for _ in range(min(8, len(improved))):
            changed = False
            for i in range(len(improved) - 1):
                a, b = improved[i], improved[i + 1]
                pa = axis_progress(float(a["lat"]), float(a["lng"]), origin, destination)
                pb = axis_progress(float(b["lat"]), float(b["lng"]), origin, destination)
                if pb + 1e-9 < pa:
                    improved[i], improved[i + 1] = b, a
                    changed = True
            if not changed:
                break
        return improved

    # Greedy NN from start (or westernmost)
    remaining = list(geo)
    if origin:
        cur = origin
    else:
        first = min(remaining, key=lambda s: (float(s["lng"]), float(s["lat"])))
        remaining.remove(first)
        ordered = [first]
        cur = (float(first["lat"]), float(first["lng"]))
        while remaining:
            nxt = min(
                remaining,
                key=lambda s: haversine_km(cur[0], cur[1], float(s["lat"]), float(s["lng"])),
            )
            remaining.remove(nxt)
            ordered.append(nxt)
            cur = (float(nxt["lat"]), float(nxt["lng"]))
        return ordered

    ordered = []
    while remaining:
        nxt = min(
            remaining,
            key=lambda s: haversine_km(cur[0], cur[1], float(s["lat"]), float(s["lng"])),
        )
        remaining.remove(nxt)
        ordered.append(nxt)
        cur = (float(nxt["lat"]), float(nxt["lng"]))
    return ordered


def path_backtrack_score(
    stops: list[dict[str, Any]],
    *,
    origin: tuple[float, float] | None = None,
    destination: tuple[float, float] | None = None,
) -> float:
    """Sum of negative progress deltas (higher = more backtracking). For tests/metrics."""
    if not origin or not destination or len(stops) < 2:
        return 0.0
    score = 0.0
    prev = axis_progress(float(stops[0]["lat"]), float(stops[0]["lng"]), origin, destination)
    for s in stops[1:]:
        cur = axis_progress(float(s["lat"]), float(s["lng"]), origin, destination)
        if cur < prev:
            score += prev - cur
        prev = cur
    return score


def distance_to_nearest_km(
    place: dict[str, Any],
    anchors: list[dict[str, Any]],
) -> float | None:
    if place.get("lat") is None or place.get("lng") is None:
        return None
    best: float | None = None
    for a in anchors:
        if a.get("lat") is None or a.get("lng") is None:
            continue
        d = haversine_km(
            float(place["lat"]), float(place["lng"]), float(a["lat"]), float(a["lng"])
        )
        if best is None or d < best:
            best = d
    return best


def distance_to_polyline_km(
    lat: float,
    lng: float,
    coords: list[tuple[float, float]] | list[list[float]] | None,
) -> float | None:
    """Approximate great-circle distance (km) from a point to the nearest route vertex."""
    if not coords:
        return None
    best: float | None = None
    for c in coords:
        try:
            d = haversine_km(lat, lng, float(c[0]), float(c[1]))
        except (TypeError, ValueError, IndexError):
            continue
        if best is None or d < best:
            best = d
    return best


def rank_by_proximity(
    candidates: list[dict[str, Any]],
    anchors: list[dict[str, Any]],
    *,
    max_km: float = 8.0,
    limit: int = 4,
    lang: str = "zh",
    transport: str = _DEFAULT_TRANSPORT,
) -> list[dict[str, Any]]:
    """
    Sort restaurants/pois by distance to nearest selected anchor.
    Mark too_far when beyond max_km; keep a few far options at the end with flag.
    """
    if not candidates:
        return []
    mode = normalize_transport(transport)
    if not anchors:
        # No selection → keep original order, clear distance flags
        out = []
        for c in candidates[:limit]:
            item = dict(c)
            item.pop("distance_km", None)
            item.pop("drive_min", None)
            item.pop("too_far", None)
            item.pop("near_label", None)
            out.append(item)
        return out

    scored: list[tuple[float, dict[str, Any]]] = []
    for c in candidates:
        item = dict(c)
        d = distance_to_nearest_km(item, anchors)
        if d is None:
            # Keep but push to end
            item["distance_km"] = None
            item["drive_min"] = None
            item["too_far"] = True
            scored.append((9999.0, item))
            continue
        nearest = min(
            anchors,
            key=lambda a: haversine_km(
                float(item["lat"]), float(item["lng"]), float(a["lat"]), float(a["lng"])
            )
            if a.get("lat") is not None
            else 1e9,
        )
        near_d = haversine_km(
            float(item["lat"]),
            float(item["lng"]),
            float(nearest["lat"]),
            float(nearest["lng"]),
        )
        est = estimate_drive_minutes(
            float(item["lat"]),
            float(item["lng"]),
            float(nearest["lat"]),
            float(nearest["lng"]),
            transport=mode,
        )
        road = est["distance_km"]
        mins = est["duration_min"]
        item["distance_km"] = road
        item["drive_min"] = mins
        item["too_far"] = road > max_km
        item["near_label"] = (
            f"距「{nearest.get('name')}」约 {road} km / {mins} 分钟"
            if lang == "zh"
            else f"~{road} km / {mins} min from {nearest.get('name')}"
        )
        scored.append((road, item))

    scored.sort(key=lambda x: x[0])
    near = [it for d, it in scored if not it.get("too_far")]
    far = [it for d, it in scored if it.get("too_far")]
    # Prefer nearby; if none nearby, show closest far ones with warning
    picked = near[:limit] if near else far[:limit]
    if near and len(picked) < limit:
        for it in far:
            if len(picked) >= limit:
                break
            picked.append(it)
    # Never return empty when we had candidates
    if not picked and scored:
        picked = [it for _, it in scored[:limit]]
    return picked
