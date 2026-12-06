"""Google Places (New) search — parameters supplied by Planner/Search LLM."""

from __future__ import annotations

import math
import os
from typing import Any

import httpx


def _api_key() -> str:
    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not set")
    return key


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def places_search_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Flexible Places lookup. Caller (AI) decides query / location / types.

    Supported args (any subset):
      - text_query: str (preferred)
      - lat, lng, radius_m: for nearby circle (hard-filtered; text search uses locationRestriction)
      - included_types: list[str] Places types
      - max_results: int (1..20)
      - language: str
    """
    text_query = args.get("text_query") or args.get("query")
    lat, lng = args.get("lat"), args.get("lng")
    radius_m = int(args.get("radius_m") or 15000)
    max_results = min(int(args.get("max_results") or 8), 20)
    language = args.get("language") or "en"
    included_types = args.get("included_types") or args.get("types") or []

    try:
        if text_query:
            body: dict[str, Any] = {
                "textQuery": str(text_query),
                "languageCode": language,
                "pageSize": max_results,
            }
            if lat is not None and lng is not None:
                # Soft bias + post-filter below. (Text Search locationRestriction is
                # rectangle-only; a circle here would 400 and empty the result set.)
                body["locationBias"] = {
                    "circle": {
                        "center": {"latitude": float(lat), "longitude": float(lng)},
                        "radius": float(min(radius_m, 50000)),
                    }
                }
            endpoint = "https://places.googleapis.com/v1/places:searchText"
        elif lat is not None and lng is not None:
            body = {
                "maxResultCount": max_results,
                "languageCode": language,
                "locationRestriction": {
                    "circle": {
                        "center": {"latitude": float(lat), "longitude": float(lng)},
                        "radius": float(radius_m),
                    }
                },
            }
            if included_types:
                body["includedTypes"] = list(included_types)[:5]
            endpoint = "https://places.googleapis.com/v1/places:searchNearby"
        else:
            return {
                "answers": {"error": "need text_query or lat/lng"},
                "field_status": {"places": "unknown"},
            }

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": _api_key(),
            "X-Goog-FieldMask": (
                "places.id,places.displayName,places.formattedAddress,"
                "places.location,places.types,places.rating,"
                "places.userRatingCount,places.googleMapsUri,"
                "places.websiteUri,places.editorialSummary,"
                "places.generativeSummary,places.reviews,"
                "places.regularOpeningHours,places.currentOpeningHours,"
                "places.parkingOptions,places.businessStatus,places.priceLevel"
            ),
        }
        with httpx.Client(timeout=30) as client:
            r = client.post(endpoint, headers=headers, json=body)
            if r.status_code >= 400:
                return {
                    "answers": {"error": f"HTTP {r.status_code}: {r.text[:400]}"},
                    "field_status": {"places": "uncertain"},
                }
            data = r.json()

        places = []
        center_lat = float(lat) if lat is not None else None
        center_lng = float(lng) if lng is not None else None
        max_km = (radius_m / 1000.0) * 1.15
        for p in data.get("places") or []:
            loc = p.get("location") or {}
            plat, plng = loc.get("latitude"), loc.get("longitude")
            if (
                center_lat is not None
                and center_lng is not None
                and plat is not None
                and plng is not None
                and _haversine_km(center_lat, center_lng, float(plat), float(plng)) > max_km
            ):
                continue
            name = (p.get("displayName") or {}).get("text")
            editorial = p.get("editorialSummary") or {}
            if isinstance(editorial, dict):
                description = editorial.get("text") or editorial.get("overview")
            else:
                description = str(editorial) if editorial else None
            gen = p.get("generativeSummary") or {}
            if isinstance(gen, dict):
                overview = gen.get("overview") or {}
                if isinstance(overview, dict):
                    description = description or overview.get("text")
                gen_text = overview.get("text") if isinstance(overview, dict) else None
            else:
                gen_text = None
            review_snippets: list[str] = []
            for rev in (p.get("reviews") or [])[:5]:
                text = ((rev.get("text") or {}) if isinstance(rev.get("text"), dict) else {})
                body_txt = text.get("text") if isinstance(text, dict) else rev.get("text")
                if body_txt:
                    review_snippets.append(str(body_txt)[:400])
            hours = p.get("regularOpeningHours") or p.get("currentOpeningHours") or {}
            weekday = hours.get("weekdayDescriptions") if isinstance(hours, dict) else None
            parking = _format_parking(p.get("parkingOptions"))
            places.append(
                {
                    "id": p.get("id"),
                    "name": name,
                    "address": p.get("formattedAddress"),
                    "lat": plat,
                    "lng": plng,
                    "types": p.get("types") or [],
                    "rating": p.get("rating"),
                    "ratings_count": p.get("userRatingCount"),
                    "maps_uri": p.get("googleMapsUri"),
                    "website": p.get("websiteUri"),
                    "description": description or gen_text,
                    "parking": parking,
                    "business_status": p.get("businessStatus"),
                    "price_level": p.get("priceLevel"),
                    "review_snippets": review_snippets,
                    "opening_hours": weekday,
                }
            )
        return {
            "answers": {
                "provider": "google_places_new",
                "query": text_query,
                "center": {"lat": lat, "lng": lng, "radius_m": radius_m},
                "places": places,
                "count": len(places),
            },
            "field_status": {"places": "found" if places else "uncertain"},
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "answers": {"error": str(exc)},
            "field_status": {"places": "uncertain"},
        }


def _format_parking(opts: Any) -> str | None:
    """Human-readable parking summary from Places parkingOptions."""
    if not opts or not isinstance(opts, dict):
        return None
    labels = {
        "freeParkingLot": "free lot",
        "paidParkingLot": "paid lot",
        "freeStreetParking": "free street",
        "paidStreetParking": "paid street",
        "valetParking": "valet",
        "freeGarageParking": "free garage",
        "paidGarageParking": "paid garage",
    }
    found = [labels[k] for k, v in opts.items() if v and k in labels]
    return ", ".join(found) if found else None

