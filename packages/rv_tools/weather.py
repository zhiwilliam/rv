"""Open-Meteo weather tool (no API key)."""

from __future__ import annotations

from typing import Any

import httpx


def geocode_place(place: str) -> dict[str, float] | None:
    url = "https://geocoding-api.open-meteo.com/v1/search"
    with httpx.Client(timeout=20) as client:
        r = client.get(url, params={"name": place, "count": 1, "language": "en", "format": "json"})
        r.raise_for_status()
        data = r.json()
    results = data.get("results") or []
    if not results:
        return None
    hit = results[0]
    return {"lat": float(hit["latitude"]), "lng": float(hit["longitude"]), "name": hit.get("name")}


def reverse_geocode(lat: float, lng: float, *, language: str = "en") -> dict[str, Any] | None:
    """Map coordinates to a human place label (city / locality)."""
    try:
        # Nominatim (OSM) — no key; identify app politely
        with httpx.Client(
            timeout=12,
            headers={"User-Agent": "rv-travel-planner/1.0 (local; trip origin)"},
        ) as client:
            r = client.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={
                    "lat": float(lat),
                    "lon": float(lng),
                    "format": "jsonv2",
                    "zoom": 10,
                    "addressdetails": 1,
                    "accept-language": "zh" if language.startswith("zh") else "en",
                },
            )
            if r.status_code >= 400:
                return None
            data = r.json()
        addr = data.get("address") or {}
        city = (
            addr.get("city")
            or addr.get("town")
            or addr.get("village")
            or addr.get("municipality")
            or addr.get("county")
            or addr.get("state")
        )
        state = addr.get("state") or addr.get("region")
        country = addr.get("country_code") or ""
        if city and state:
            place = f"{city}, {state}"
        elif city:
            place = str(city)
        else:
            place = (data.get("name") or data.get("display_name") or "").split(",")[0].strip()
        if not place:
            return None
        if country.upper() == "CA" and state and state not in place:
            # Keep Canadian-style "City, ON" when we can
            place = f"{city}, {state}" if city else place
        return {
            "place": place,
            "lat": float(lat),
            "lng": float(lng),
            "display_name": data.get("display_name"),
            "provider": "nominatim",
        }
    except Exception:  # noqa: BLE001
        return None


def weather_forecast_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    origin = (args.get("origin") or {}).get("place") or args.get("place") or "San Francisco"
    dest = (args.get("destination") or {}).get("place")
    places = [origin] + ([dest] if dest else [])
    try:
        summaries = []
        for place in places:
            geo = geocode_place(str(place))
            if not geo:
                summaries.append({"place": place, "error": "geocode_failed"})
                continue
            with httpx.Client(timeout=20) as client:
                r = client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": geo["lat"],
                        "longitude": geo["lng"],
                        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
                        "timezone": "auto",
                        "forecast_days": 7,
                    },
                )
                r.raise_for_status()
                daily = r.json().get("daily") or {}
            summaries.append(
                {
                    "place": geo.get("name") or place,
                    "lat": geo["lat"],
                    "lng": geo["lng"],
                    "dates": daily.get("time") or [],
                    "temp_max_c": daily.get("temperature_2m_max") or [],
                    "temp_min_c": daily.get("temperature_2m_min") or [],
                    "precip_mm": daily.get("precipitation_sum") or [],
                }
            )
        return {
            "answers": {"summary": summaries, "provider": "open-meteo"},
            "field_status": {"summary": "found"},
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "answers": {"summary": "weather unavailable", "error": str(exc)},
            "field_status": {"summary": "uncertain"},
        }
