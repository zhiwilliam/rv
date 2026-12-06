"""Merge overnight candidates from iOverlander / live / Places / RIDB and score by prefs."""

from __future__ import annotations

import math
import re
from typing import Any

from rv_contracts.preferences import OvernightPreferences
from rv_tools.ioverlander import ioverlander_search_tool
from rv_tools.places import places_search_tool
from rv_tools.ridb import ridb_search_tool

_BOONDOCK_RE = re.compile(
    r"\b(?:boondock(?:ing)?|informal|dispersed|wild(?:\s+camp(?:ing)?)?)\b",
    re.IGNORECASE,
)
_FIELD_LABEL_NOISE_RE = re.compile(
    r"\b(?:electricity|water|sewer_dump|bears_wildlife|wifi|showers|toilets|"
    r"big_rig|price|reviews_summary|recent_reviews|category|description|"
    r"access|road_access)\s*:",
    re.IGNORECASE,
)

# Service stops — useful for rv_services, never overnight sleeping spots
_SERVICE_ONLY_CATS = {
    "dump station",
    "sanitation",
    "sanitation dump station",
    "water",
    "water point",
    "propane",
    "fuel station",
    "fuel",
    "showers",
    "laundromat",
    "laundry",
    "mechanic",
    "wifi",
    "atm",
}
_SERVICE_ONLY_RE = re.compile(
    r"\b(?:"
    r"dump\s*station|sanitation\s*dump|grey?\s*water\s*dump|"
    r"water\s*(?:point|fill|tap|source)|"
    r"propane(?:\s*fill)?|laundromat|laundry|"
    r"fuel\s*station|petrol\s*station|gas\s*station|"
    r"truck\s*stop\s*dump"
    r")\b",
    re.IGNORECASE,
)

# Not drive-to for an RV — hike/boat/pack-in or vehicle banned
_NON_ROAD_RE = re.compile(
    r"\b(?:"
    r"hike[\s\-]?in|walk[\s\-]?in|backpack(?:ing)?(?:\s+only)?|"
    r"boat[\s\-]?in|pack[\s\-]?in|raft[\s\-]?in|"
    r"foot\s+access(?:\s+only)?|pedestrian\s+only|"
    r"no\s+vehicle(?:s)?(?:\s+access)?|vehicles?\s+prohibited|"
    r"not\s+(?:vehicle|car|rv|drive|road)[\-\s]?accessible|"
    r"no\s+(?:road|drive|driving|vehicle)\s+access|"
    r"trail\s+access\s+only|access\s+by\s+(?:foot|trail|boat|hike)|"
    r"unreachable\s+by\s+(?:road|vehicle|car)|"
    r"4x4\s+only|4[\-\s]?wd\s+only|high[\-\s]?clearance\s+only|"
    r"jeep\s+only|atv\s+only"
    r")\b",
    re.IGNORECASE,
)


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _blob(c: dict[str, Any], *, strip_labels: bool = False) -> str:
    text = " ".join(
        str(c.get(k) or "")
        for k in (
            "name",
            "category",
            "description",
            "address",
            "types",
            "raw_type",
            "electricity",
            "water",
            "sewer_dump",
            "price",
            "bears_wildlife",
            "reviews_summary",
            "big_rig",
            "access",
            "road_access",
            "notes",
        )
    ).lower()
    if strip_labels:
        # Exported CSV/GPX often embeds "bears_wildlife: …" — "wild" must not match.
        text = _FIELD_LABEL_NOISE_RE.sub(" ", text)
        text = text.replace("wildlife", " fauna ")
    return text


def _normalize_io(p: dict[str, Any], center: tuple[float, float]) -> dict[str, Any]:
    lat, lng = p.get("lat"), p.get("lng")
    d = p.get("distance_km")
    if d is None and lat is not None and lng is not None:
        d = round(_haversine_km(center[0], center[1], float(lat), float(lng)), 2)
    provider = p.get("provider") or "ioverlander"
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "lat": lat,
        "lng": lng,
        "category": p.get("category") or "Unknown",
        "description": p.get("description") or "",
        "distance_km": d,
        "provider": provider,
        "rating": None,
        "electricity": p.get("electricity"),
        "water": p.get("water"),
        "sewer_dump": p.get("sewer_dump"),
        "price": p.get("price"),
        "bears_wildlife": p.get("bears_wildlife"),
        "reviews_summary": p.get("reviews_summary"),
        "big_rig": p.get("big_rig"),
        "access": p.get("access") or p.get("road_access"),
        "hookup_hints": [],
    }


def _normalize_places(p: dict[str, Any], center: tuple[float, float]) -> dict[str, Any]:
    lat, lng = p.get("lat"), p.get("lng")
    d = None
    if lat is not None and lng is not None:
        d = round(_haversine_km(center[0], center[1], float(lat), float(lng)), 2)
    types = p.get("types") or []
    return {
        "id": p.get("id") or f"places:{p.get('name')}",
        "name": p.get("name"),
        "lat": lat,
        "lng": lng,
        "category": types[0] if types else "place",
        "description": p.get("address") or "",
        "distance_km": d,
        "provider": "google_places",
        "rating": p.get("rating"),
        "ratings_count": p.get("ratings_count"),
        "maps_uri": p.get("maps_uri"),
        "website": p.get("website"),
        "price": p.get("price"),
        "price_level": p.get("price_level") or p.get("priceLevel"),
        "hookup_hints": [],
        "types": types,
    }


def _normalize_ridb(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "lat": p.get("lat"),
        "lng": p.get("lng"),
        "category": p.get("category") or "Federal Facility",
        "description": p.get("description") or "",
        "distance_km": p.get("distance_km"),
        "provider": "ridb",
        "rating": None,
        "reservation_url": p.get("reservation_url"),
        "hookup_hints": [],
    }


def _truthy_amenity(val: Any) -> bool:
    if val is None:
        return False
    s = str(val).strip().lower()
    if s in ("", "no", "none", "n", "false", "unknown", "0"):
        return False
    return True


def _has_structured_amenities(c: dict[str, Any]) -> bool:
    return any(c.get(k) is not None for k in ("electricity", "water", "sewer_dump"))


def _infer_hookups(c: dict[str, Any]) -> list[str]:
    hints: list[str] = []
    # Structured live fields first
    if _truthy_amenity(c.get("electricity")):
        hints.append("electric")
    if _truthy_amenity(c.get("water")):
        hints.append("water")
    if _truthy_amenity(c.get("sewer_dump")):
        hints.append("dump")
    if (
        _truthy_amenity(c.get("electricity"))
        and _truthy_amenity(c.get("water"))
        and _truthy_amenity(c.get("sewer_dump"))
    ):
        hints.append("full_hookup")

    # Blob fallback only when structured amenities are absent (avoid "electricity:no" → electric)
    if not _has_structured_amenities(c):
        blob = _blob(c, strip_labels=True)
        if any(x in blob for x in ("full hookup", "full-hookup", "30a", "50a")):
            hints.append("full_hookup")
            hints.append("electric")
        if re.search(r"\b(?:electric|power|hook.?up)\b", blob):
            hints.append("electric")
        if re.search(r"\b(?:fresh\s+water|potable|water)\b", blob):
            hints.append("water")
        if re.search(r"\b(?:dump|sanitation|sewer)\b", blob):
            hints.append("dump")
        if _BOONDOCK_RE.search(blob):
            hints.append("boondock")
    else:
        cat = str(c.get("category") or "").lower()
        if _BOONDOCK_RE.search(cat) or _BOONDOCK_RE.search(_blob(c, strip_labels=True)):
            hints.append("boondock")

    seen: set[str] = set()
    out: list[str] = []
    for h in hints:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def is_service_only_stop(c: dict[str, Any]) -> bool:
    """Dump/water/propane/etc. — not a place to sleep overnight."""
    cat = str(c.get("category") or "").strip().lower()
    if cat in _SERVICE_ONLY_CATS:
        return True
    # Category aliases
    if any(s in cat for s in ("dump station", "fuel station", "laundromat", "propane")):
        return True
    blob = _blob(c, strip_labels=True)
    name = str(c.get("name") or "").lower()
    # Name strongly signals service-only (avoid matching "Campground with dump")
    if _SERVICE_ONLY_RE.search(name) and not re.search(
        r"\b(?:campground|campsite|rv\s*park|overnight)\b", name
    ):
        return True
    # Category-less records that are clearly dump-only
    if cat in ("", "unknown", "other") and _SERVICE_ONLY_RE.search(blob):
        if not re.search(r"\b(?:campground|campsite|rv\s*park|wild\s+camping)\b", blob):
            return True
    return False


def is_road_accessible_for_rv(c: dict[str, Any]) -> bool:
    """False when site is hike/boat/pack-in or explicitly non-driveable."""
    access = str(c.get("access") or c.get("road_access") or "").lower()
    blob = _blob(c, strip_labels=True)
    text = f"{access} {blob}"
    if _NON_ROAD_RE.search(text):
        return False
    # Structured denial
    if access in ("hike", "hike-in", "walk-in", "boat", "boat-in", "foot", "none", "no"):
        return False
    return True


def overnight_eligible(c: dict[str, Any]) -> tuple[bool, str | None]:
    """Hard gate before scoring: must be a drive-to overnight stop."""
    if is_service_only_stop(c):
        return False, "service_only_not_overnight"
    if not is_road_accessible_for_rv(c):
        return False, "not_road_accessible"
    return True, None


def _style_allowed(c: dict[str, Any], prefs: OvernightPreferences) -> bool:
    blob = _blob(c, strip_labels=True)
    cat = str(c.get("category") or "").lower()
    is_boondock = bool(_BOONDOCK_RE.search(f"{blob} {cat}"))
    # Only treat commercial Places listings as "private park" for filtering
    is_private_listing = c.get("provider") == "google_places" and any(
        x in blob for x in ("rv park", "resort", "campground")
    )
    is_public = c.get("provider") == "ridb" or "national" in blob or "state park" in blob
    if is_boondock and not prefs.site_style.allow_boondock:
        return False
    if is_private_listing and not prefs.site_style.allow_private_campground:
        return False
    if is_public and not prefs.site_style.allow_public_park:
        return False
    if "walmart" in blob and not prefs.site_style.allow_uncertain_policy_stops:
        return False
    return True


def score_candidate(c: dict[str, Any], prefs: OvernightPreferences, radius_m: float) -> dict[str, Any]:
    """Preference-aware score in 0..100 — no hardcoded campsite list."""
    ok, reject = overnight_eligible(c)
    if not ok:
        return {
            **c,
            "score": 0.0,
            "hookup_hints": _infer_hookups(c),
            "score_reasons": [reject or "ineligible"],
            "overnight_eligible": False,
        }

    reasons: list[str] = []
    score = 50.0
    hints = _infer_hookups(c)
    c = {**c, "hookup_hints": hints, "overnight_eligible": True}

    d = c.get("distance_km")
    radius_km = max(radius_m / 1000.0, 1.0)
    if isinstance(d, (int, float)):
        proximity = max(0.0, 1.0 - float(d) / radius_km)
        score += 25.0 * proximity
        reasons.append(f"distance={d}km")

    provider = c.get("provider")
    if provider == "ioverlander_live":
        score += 14
        reasons.append("ioverlander_live_rich")
    elif provider == "ridb":
        score += 12
        reasons.append("official_ridb")
    elif provider == "ioverlander":
        score += 8
        reasons.append("ioverlander")
    elif provider == "google_places":
        score += 4
        reasons.append("places")

    level = prefs.hookup.level
    if level == "full_hookup":
        if "full_hookup" in hints or ("electric" in hints and "water" in hints and "dump" in hints):
            score += 15
            reasons.append("hookup_match")
        elif "boondock" in hints:
            score -= 20
            reasons.append("hookup_mismatch_boondock")
    elif level == "none_boondock":
        if "boondock" in hints:
            score += 12
            reasons.append("boondock_match")
        if "full_hookup" in hints:
            score -= 5

    must = set(prefs.hookup.must_have or [])
    mapping = {
        "electric": "electric",
        "water": "water",
        "fresh_water": "water",
        "dump": "dump",
        "sewer": "dump",
    }
    for m in must:
        key = mapping.get(m, m)
        if key in hints or (m == "sewer" and "full_hookup" in hints):
            score += 4
        else:
            score -= 6
            reasons.append(f"missing_{m}")

    rating = c.get("rating")
    if isinstance(rating, (int, float)):
        score += (float(rating) - 3.0) * 4.0
        reasons.append(f"rating={rating}")

    # Wildlife / price soft signals from live extracts
    bears = str(c.get("bears_wildlife") or "").lower()
    if "bear" in bears:
        score -= 2
        reasons.append("bears_noted")
    if c.get("reviews_summary"):
        score += 3
        reasons.append("has_reviews")

    if not _style_allowed(c, prefs):
        score -= 40
        reasons.append("style_filtered")

    score = max(0.0, min(100.0, score))
    return {**c, "score": round(score, 1), "score_reasons": reasons}


def merge_and_rank(
    *,
    lat: float,
    lng: float,
    radius_m: float,
    prefs: OvernightPreferences,
    max_results: int = 12,
    sources: list[str] | None = None,
    use_llm: bool = False,
    llm: Any = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # live exports sit under data/ioverlander/live/*.json and are also picked up by ioverlander_search
    wanted = sources or ["ioverlander", "ridb", "places"]
    raw_errors: dict[str, Any] = {}
    candidates: list[dict[str, Any]] = []
    center = (float(lat), float(lng))

    if "ioverlander" in wanted or "ioverlander_live" in wanted:
        out = ioverlander_search_tool(
            "ioverlander_search",
            {
                "lat": lat,
                "lng": lng,
                "radius_m": radius_m,
                "max_results": max(max_results, 20),
                "overnight_only": True,
            },
        )
        if out.get("answers", {}).get("error"):
            raw_errors["ioverlander"] = out["answers"].get("error")
        for p in out.get("answers", {}).get("places") or []:
            candidates.append(_normalize_io(p, center))

    if "ridb" in wanted:
        out = ridb_search_tool(
            "ridb_search",
            {
                "lat": lat,
                "lng": lng,
                "radius_m": radius_m,
                "max_results": max_results,
                "activity": "CAMPING",
            },
        )
        if out.get("answers", {}).get("error"):
            raw_errors["ridb"] = out["answers"].get("error")
        for p in out.get("answers", {}).get("places") or []:
            candidates.append(_normalize_ridb(p))

    if "places" in wanted:
        out = places_search_tool(
            "places_search",
            {
                "text_query": "RV park campground",
                "lat": lat,
                "lng": lng,
                "radius_m": radius_m,
                "max_results": max_results,
            },
        )
        if out.get("answers", {}).get("error"):
            raw_errors["places"] = out["answers"].get("error")
        for p in out.get("answers", {}).get("places") or []:
            candidates.append(_normalize_places(p, center))

    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for c in candidates:
        try:
            key = (
                f"{round(float(c['lat']), 3)},{round(float(c['lng']), 3)}:"
                f"{(c.get('name') or '')[:24].lower()}"
            )
        except (TypeError, ValueError):
            continue
        ok, reason = overnight_eligible(c)
        if not ok:
            excluded.append(
                {
                    "name": c.get("name"),
                    "category": c.get("category"),
                    "reason": reason,
                    "provider": c.get("provider"),
                }
            )
            continue
        if key in seen:
            for i, existing in enumerate(uniq):
                ek = (
                    f"{round(float(existing['lat']), 3)},{round(float(existing['lng']), 3)}:"
                    f"{(existing.get('name') or '')[:24].lower()}"
                )
                if ek == key and c.get("provider") == "ioverlander_live":
                    uniq[i] = c
                    break
            continue
        seen.add(key)
        uniq.append(c)

    ranked = [score_candidate(c, prefs, radius_m) for c in uniq]
    max_km = (radius_m / 1000.0) * 1.5
    ranked = [
        c
        for c in ranked
        if c.get("overnight_eligible", True)
        and (c.get("distance_km") is None or float(c["distance_km"]) <= max_km)
    ]
    ranked = [
        c
        for c in ranked
        if "style_filtered" not in (c.get("score_reasons") or []) or c["score"] >= 40
    ]
    ranked.sort(key=lambda x: (-x["score"], x.get("distance_km") or 999))
    ranked = ranked[: max(1, min(max_results, 30))] if ranked else []

    llm_meta: dict[str, Any] = {"applied": False, "mode": "off"}
    if use_llm and ranked:
        from rv_tools.overnight_llm import llm_rerank_overnight

        rr = llm_rerank_overnight(
            ranked,
            prefs,
            llm=llm,
            context=context,
        )
        llm_meta = {
            "applied": rr.get("applied"),
            "mode": rr.get("mode"),
            "thought": rr.get("thought"),
            "top_pick": rr.get("top_pick"),
            "tradeoffs": rr.get("tradeoffs"),
            "error": rr.get("error"),
        }
        if rr.get("applied") and rr.get("candidates"):
            ranked = list(rr["candidates"])[: max_results]

    return {
        "center": {"lat": lat, "lng": lng, "radius_m": radius_m},
        "preferences": prefs.model_dump(),
        "sources_requested": wanted,
        "source_errors": raw_errors,
        "excluded_count": len(excluded),
        "excluded_sample": excluded[:8],
        "llm_rerank": llm_meta,
        "candidates": ranked,
        "count": len(ranked),
    }


def overnight_candidates_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Planner tool: gather + rank overnight stops.

    Args:
      lat, lng (required)
      radius_m, max_results
      overnight: OvernightPreferences dict
      sources: optional list subset of ioverlander|ridb|places|ioverlander_live
      use_llm: bool — after hard filters, soft-rerank with planner LLM
      context: optional trip/day-leg context for the LLM
      llm: optional injected LLM client (tests)
    """
    lat, lng = args.get("lat"), args.get("lng")
    if lat is None or lng is None:
        return {
            "answers": {"error": "need lat/lng near day-leg target"},
            "field_status": {"overnight_candidates": "unknown"},
        }
    overnight_raw = args.get("overnight") or args.get("preferences") or {}
    if not overnight_raw and isinstance(args.get("hookup"), dict):
        overnight_raw = {
            "hookup": args.get("hookup"),
            "site_style": args.get("site_style") or {},
            "daily_drive": args.get("daily_drive") or {},
        }
    try:
        prefs = OvernightPreferences.model_validate(overnight_raw)
    except Exception:  # noqa: BLE001
        prefs = OvernightPreferences()

    try:
        out = merge_and_rank(
            lat=float(lat),
            lng=float(lng),
            radius_m=float(args.get("radius_m") or 30000),
            prefs=prefs,
            max_results=int(args.get("max_results") or 12),
            sources=list(args["sources"]) if args.get("sources") else None,
            use_llm=bool(args.get("use_llm")),
            llm=args.get("llm"),
            context=args.get("context") if isinstance(args.get("context"), dict) else None,
        )
        status = "found" if out["count"] else "uncertain"
        return {"answers": out, "field_status": {"overnight_candidates": status}}
    except Exception as exc:  # noqa: BLE001
        return {
            "answers": {"error": str(exc)},
            "field_status": {"overnight_candidates": "uncertain"},
        }
