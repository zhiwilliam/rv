"""
iOverlander live nearby search via L3 WebAgent (user login, personal use).

No public API. Bulk country GPX/CSV still requires Unlimited + official email download.
This tool opens explore map near lat/lng, pauses for login if needed, extracts place
cards (amenities / reviews / price / wildlife), and writes a personal GPX+CSV cache.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

from rv_contracts.browse import BrowseResult, BrowseTask
from rv_tools.ioverlander import clear_ioverlander_cache
from rv_tools.ioverlander_export import write_places_export

BrowseRunner = Callable[[BrowseTask], BrowseResult]

EXTRACT_SCHEMA: dict[str, Any] = {
    "places": [
        {
            "name": "string",
            "lat": "number",
            "lng": "number",
            "access": "string — drive-in|hike-in|boat-in|unknown",
            "category": "Established Campground|Informal Campsite|Wild Camping|Dump Station|Water|Other",
            "electricity": "yes|no|unknown|amps note",
            "water": "yes|no|potable|unknown",
            "sewer_dump": "yes|no|unknown",
            "price": "free|amount+currency|unknown",
            "bears_wildlife": "none|bears|other|unknown + short note",
            "wifi": "yes|no|unknown",
            "showers": "yes|no|unknown",
            "toilets": "yes|no|unknown",
            "big_rig": "yes|no|unknown",
            "last_verified": "string or unknown",
            "rating_or_sentiment": "string",
            "reviews_summary": "1-3 sentence summary of traveler check-ins",
            "recent_reviews": ["short quotes without personal PII"],
            "description": "string",
            "url": "string",
        }
    ],
    "search_center": {"lat": "number", "lng": "number"},
    "notes": "string",
}


def explore_url(lat: float, lng: float) -> str:
    return f"https://ioverlander.com/explore?center={lat}%2C{lng}"


def build_browse_goal(lat: float, lng: float, radius_km: float, max_places: int) -> str:
    return (
        f"You are researching overnight/camping spots on iOverlander for PERSONAL trip planning only.\n"
        f"Map center: lat={lat}, lng={lng}. Prefer places within ~{radius_km} km.\n"
        "Steps:\n"
        "1. If login wall appears, action=pause_for_login (do NOT invent passwords).\n"
        "2. After login, ensure map is centered near the given coordinates (Zoom to Location / Go if needed).\n"
        "3. For overnight lodging, ONLY include drive-to sleep spots: "
        "Established Campground, Informal Campsite, Wild Camping, Farm camping, Short-term Parking. "
        "NEVER list Dump Station / Water fill / Propane / Laundry as overnight candidates "
        "(those are services only). Exclude hike-in, walk-in, boat-in, or no-vehicle-access sites.\n"
        "4. Open several nearby place pins/list items (up to "
        f"{max_places}"
        ") and for EACH capture: name, coordinates, category, electricity, water, sewer/dump, "
        "access (drive-in vs hike-in), price, bears/wildlife warnings, wifi, showers, toilets, "
        "big-rig friendliness, last verified, short reviews summary and 1-3 recent check-in "
        "quotes (no emails/phones).\n"
        "5. action=extract with JSON matching extract_schema.places, then finish.\n"
        "Do not download or redistribute iOverlander bulk country packs unless the user already "
        "started an official Unlimited export; focus on nearby place details visible after login."
    )


def _normalize_places(raw: Any, *, lat: float, lng: float) -> list[dict[str, Any]]:
    places: list[dict[str, Any]] = []
    if isinstance(raw, dict) and isinstance(raw.get("places"), list):
        items = raw["places"]
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    for p in items:
        if not isinstance(p, dict):
            continue
        try:
            plat = float(p.get("lat"))
            plng = float(p.get("lng"))
        except (TypeError, ValueError):
            # Keep if name only — still useful text evidence
            plat = float(lat)
            plng = float(lng)
            p = {**p, "lat": plat, "lng": plng, "coord_guess": "center_fallback"}
        places.append({**p, "lat": plat, "lng": plng, "provider": "ioverlander_live"})
    return places


def run_ioverlander_live(
    *,
    browse: BrowseRunner,
    lat: float,
    lng: float,
    radius_km: float = 40,
    max_places: int = 8,
    headed_hint: bool = True,
    out_dir: Path | None = None,
    use_demo: bool = False,
    demo_base: str = "http://127.0.0.1:8787",
) -> dict[str, Any]:
    browse_id = f"io_{uuid.uuid4().hex[:8]}"
    if use_demo:
        start = f"{demo_base.rstrip('/')}/demo/ioverlander?lat={lat}&lng={lng}"
        domains = ["127.0.0.1", "localhost"]
    else:
        start = explore_url(lat, lng)
        domains = ["ioverlander.com"]

    task = BrowseTask(
        browse_id=browse_id,
        start_url=start,
        goal=build_browse_goal(lat, lng, radius_km, max_places),
        extract_schema=EXTRACT_SCHEMA,
        allowed_domains=domains,
        limits={"max_steps": 18, "timeout_sec": 300, "max_fail_streak": 3},
    )
    result = browse(task)

    payload: dict[str, Any] = {
        "provider": "ioverlander_live",
        "browse_id": browse_id,
        "status": result.status,
        "final_url": result.final_url,
        "resume_handle": result.resume_handle,
        "steps_taken": result.steps_taken,
        "error": result.error,
        "canvas_post": result.canvas_post,
        "headed_recommended": headed_hint,
        "official_bulk_export": (
            "Country GPX/CSV still requires iOverlander Unlimited + "
            "https://ioverlander.com/countries/ email download (personal use only)."
        ),
    }

    if result.status == "paused_for_login":
        payload["hint"] = "请在弹出浏览器完成 iOverlander 登录后，对同一 browse 会话执行 resume"
        return {
            "answers": payload,
            "field_status": {"ioverlander_live": "uncertain"},
        }

    places = _normalize_places(result.extracted, lat=lat, lng=lng)
    # Sometimes model puts places under nested keys
    if not places and isinstance(result.extracted, dict):
        for key in ("places", "candidates", "results"):
            if key in result.extracted:
                places = _normalize_places({key: result.extracted[key]}, lat=lat, lng=lng)
                if places:
                    break

    payload["places"] = places
    payload["count"] = len(places)
    payload["extracted_raw"] = result.extracted

    if places:
        paths = write_places_export(
            places,
            out_dir=out_dir,
            stem=f"near_{lat:.3f}_{lng:.3f}_{browse_id}",
        )
        payload["export_paths"] = paths
        clear_ioverlander_cache()
        return {
            "answers": payload,
            "field_status": {"ioverlander_live": "found"},
        }

    payload["hint"] = "未抽到地点；可 resume 后继续点选更多 pin，或检查登录/订阅权限"
    return {
        "answers": payload,
        "field_status": {"ioverlander_live": "uncertain"},
    }


def make_ioverlander_live_tool(browse: BrowseRunner) -> Callable[[str, dict[str, Any]], dict[str, Any]]:
    def ioverlander_live_search_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
        lat, lng = args.get("lat"), args.get("lng")
        if lat is None or lng is None:
            return {
                "answers": {"error": "need lat/lng"},
                "field_status": {"ioverlander_live": "unknown"},
            }
        out_dir = Path(args["out_dir"]) if args.get("out_dir") else None
        return run_ioverlander_live(
            browse=browse,
            lat=float(lat),
            lng=float(lng),
            radius_km=float(args.get("radius_km") or args.get("radius_m", 40000) / 1000.0),
            max_places=int(args.get("max_places") or 8),
            use_demo=bool(args.get("use_demo")),
            demo_base=str(args.get("demo_base") or "http://127.0.0.1:8787"),
            out_dir=out_dir,
        )

    return ioverlander_live_search_tool


def ioverlander_live_search_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Placeholder until host injects browse runner via make_ioverlander_live_tool."""
    return {
        "answers": {
            "error": "browse runner not wired",
            "hint": "Host must register make_ioverlander_live_tool(web.run)",
        },
        "field_status": {"ioverlander_live": "unknown"},
    }
