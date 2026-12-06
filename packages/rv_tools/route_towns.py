"""Identify towns / localities along a Google route polyline, then search by place name."""

from __future__ import annotations

import os
import time
from typing import Any, Callable

import httpx

from rv_tools.drive_legs import haversine_km


ReverseFn = Callable[[float, float], dict[str, Any] | None]


def _api_key() -> str:
    return (os.environ.get("GOOGLE_MAPS_API_KEY") or "").strip()


def sample_points_by_distance(
    coords: list[list[float]] | list[tuple[float, float]] | None,
    *,
    max_samples: int = 10,
    min_spacing_km: float = 28.0,
    include_ends: bool = False,
) -> list[tuple[float, float]]:
    """Sample points roughly every ``min_spacing_km`` along the polyline."""
    if not coords or len(coords) < 2:
        return []
    pts = [(float(c[0]), float(c[1])) for c in coords]
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + haversine_km(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]))
    total = cum[-1]
    if total < 1e-3:
        return [pts[len(pts) // 2]]

    targets: list[float] = []
    if include_ends:
        targets.append(0.0)
    step = max(min_spacing_km, total / (max_samples + 1))
    d = step
    while d < total - (step * 0.35) and len(targets) < max_samples:
        targets.append(d)
        d += step
    if include_ends:
        targets.append(total)

    out: list[tuple[float, float]] = []
    for t in targets:
        # nearest cumulative index
        best_i = 0
        best_d = abs(cum[0] - t)
        for i, c in enumerate(cum):
            dd = abs(c - t)
            if dd < best_d:
                best_d = dd
                best_i = i
        p = pts[best_i]
        if out and haversine_km(out[-1][0], out[-1][1], p[0], p[1]) < min_spacing_km * 0.45:
            continue
        out.append(p)
    return out[: max_samples + (2 if include_ends else 0)]


def _town_from_google_components(components: list[dict[str, Any]], *, state_pref: str | None = None) -> str | None:
    by_type: dict[str, str] = {}
    for c in components:
        name = c.get("long_name") or c.get("short_name")
        if not name:
            continue
        for t in c.get("types") or []:
            by_type[str(t)] = str(name)
    city = (
        by_type.get("locality")
        or by_type.get("postal_town")
        or by_type.get("sublocality")
        or by_type.get("administrative_area_level_3")
        or by_type.get("administrative_area_level_2")
    )
    state = by_type.get("administrative_area_level_1") or state_pref
    if not city:
        return None
    if state:
        # Prefer short province codes when Google gives "Ontario"
        short = {
            "Ontario": "ON",
            "Quebec": "QC",
            "British Columbia": "BC",
            "Alberta": "AB",
            "Manitoba": "MB",
            "Saskatchewan": "SK",
            "Nova Scotia": "NS",
            "New Brunswick": "NB",
            "Newfoundland and Labrador": "NL",
            "Prince Edward Island": "PE",
            "Yukon": "YT",
            "Northwest Territories": "NT",
            "Nunavut": "NU",
        }.get(state, state)
        return f"{city}, {short}"
    return city


def reverse_geocode_google(lat: float, lng: float, *, language: str = "en") -> dict[str, Any] | None:
    key = _api_key()
    if not key:
        return None
    try:
        with httpx.Client(timeout=15) as client:
            r = client.get(
                "https://maps.googleapis.com/maps/api/geocode/json",
                params={
                    "latlng": f"{float(lat)},{float(lng)}",
                    "key": key,
                    "language": "zh-CN" if language.startswith("zh") else "en",
                    "result_type": "locality|postal_town|administrative_area_level_3|administrative_area_level_2",
                },
            )
            if r.status_code >= 400:
                return None
            data = r.json()
        results = data.get("results") or []
        if not results:
            # Broader fallback without result_type filter
            with httpx.Client(timeout=15) as client:
                r2 = client.get(
                    "https://maps.googleapis.com/maps/api/geocode/json",
                    params={
                        "latlng": f"{float(lat)},{float(lng)}",
                        "key": key,
                        "language": "zh-CN" if language.startswith("zh") else "en",
                    },
                )
                if r2.status_code >= 400:
                    return None
                results = (r2.json().get("results") or [])
        if not results:
            return None
        hit = results[0]
        place = _town_from_google_components(hit.get("address_components") or [])
        if not place:
            # formatted_address first segment
            place = (hit.get("formatted_address") or "").split(",")[0].strip() or None
        if not place:
            return None
        loc = (hit.get("geometry") or {}).get("location") or {}
        return {
            "place": place,
            "lat": float(loc.get("lat") or lat),
            "lng": float(loc.get("lng") or lng),
            "display_name": hit.get("formatted_address"),
            "provider": "google_geocode",
        }
    except Exception:  # noqa: BLE001
        return None


def reverse_geocode_point(lat: float, lng: float, *, language: str = "en") -> dict[str, Any] | None:
    """Prefer Google Geocoding; fall back to Nominatim."""
    hit = reverse_geocode_google(lat, lng, language=language)
    if hit:
        return hit
    from rv_tools.weather import reverse_geocode

    return reverse_geocode(lat, lng, language=language)


def _norm_town_key(name: str) -> str:
    return " ".join(str(name or "").lower().replace("，", ",").split())


def resolve_towns_along_route(
    coords: list[list[float]] | list[tuple[float, float]] | None,
    *,
    language: str = "en",
    max_towns: int = 8,
    min_spacing_km: float = 28.0,
    reverse_fn: ReverseFn | None = None,
    sleep_s: float = 0.0,
) -> list[dict[str, Any]]:
    """
    Reverse-geocode samples on the route into distinct towns/localities.

    Returns [{name, lat, lng, provider, display_name}, ...] ordered along the route.
    """
    samples = sample_points_by_distance(
        coords, max_samples=max(max_towns + 2, 8), min_spacing_km=min_spacing_km
    )
    if not samples:
        return []

    fn = reverse_fn or (lambda la, ln: reverse_geocode_point(la, ln, language=language))
    towns: list[dict[str, Any]] = []
    seen: set[str] = set()
    for lat, lng in samples:
        if sleep_s > 0 and towns:
            time.sleep(sleep_s)
        hit = fn(float(lat), float(lng))
        if not hit:
            continue
        name = str(hit.get("place") or "").strip()
        if not name:
            continue
        key = _norm_town_key(name)
        # Also collapse "Cobourg" vs "Cobourg, ON"
        short = key.split(",")[0].strip()
        if key in seen or short in seen:
            continue
        seen.add(key)
        seen.add(short)
        towns.append(
            {
                "name": name,
                "lat": float(hit.get("lat") or lat),
                "lng": float(hit.get("lng") or lng),
                "provider": hit.get("provider") or "reverse",
                "display_name": hit.get("display_name"),
            }
        )
        if len(towns) >= max_towns:
            break
    return towns


# Demo / offline fallback for the common Toronto → Thousand Islands corridor
_DEMO_TI_TOWNS: list[dict[str, Any]] = [
    {"name": "Oshawa, ON", "lat": 43.8971, "lng": -78.8658},
    {"name": "Port Hope, ON", "lat": 43.9512, "lng": -78.2928},
    {"name": "Cobourg, ON", "lat": 43.9592, "lng": -78.1652},
    {"name": "Belleville, ON", "lat": 44.1628, "lng": -77.3832},
    {"name": "Kingston, ON", "lat": 44.2312, "lng": -76.4860},
    {"name": "Gananoque, ON", "lat": 44.3300, "lng": -76.1620},
]


def demo_towns_for_corridor(
    origin: str | None,
    destination: str | None,
) -> list[dict[str, Any]]:
    blob = f"{origin or ''} {destination or ''}".lower()
    if any(x in blob for x in ("toronto", "多伦多")) and any(
        x in blob for x in ("thousand", "千岛", "gananoque", "甘纳")
    ):
        return [dict(t, provider="demo_towns") for t in _DEMO_TI_TOWNS]
    return []
