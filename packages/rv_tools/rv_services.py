"""Along-route RV services (dump / water / propane / fuel) — Phase 2 C2."""

from __future__ import annotations

import math
from typing import Any

from rv_tools.maps import sample_polyline
from rv_tools.places import places_search_tool

SERVICE_QUERIES: dict[str, str] = {
    "dump_station": "RV dump station",
    "fresh_water": "RV fresh water fill",
    "propane": "propane fill RV",
    "fuel": "gas station truck stop",
    "power_hookup": "RV park electric hookup",
    "laundry": "laundromat",
    "shower": "public shower",
    "rv_repair": "RV repair",
    "overnight_parking": "RV overnight parking",
}

# Demo corridor fixtures (SF → Yosemite corridor approx) — no API key required
_DEMO_POIS: list[dict[str, Any]] = [
    {
        "name": "Fixture Oakdale Dump",
        "lat": 37.84,
        "lng": -120.85,
        "service_types": ["dump_station", "fresh_water"],
        "provider": "demo",
        "notes": "Demo dump + rinse water",
    },
    {
        "name": "Fixture Manteca Propane",
        "lat": 37.80,
        "lng": -121.22,
        "service_types": ["propane"],
        "provider": "demo",
        "notes": "Demo propane fill",
    },
    {
        "name": "Fixture Tracy Fuel Plaza",
        "lat": 37.74,
        "lng": -121.43,
        "service_types": ["fuel", "overnight_parking"],
        "provider": "demo",
        "notes": "Demo truck stop; overnight policy uncertain",
        "policy_uncertain": True,
    },
    {
        "name": "Fixture Groveland Water",
        "lat": 37.84,
        "lng": -120.23,
        "service_types": ["fresh_water", "dump_station"],
        "provider": "demo",
        "notes": "Demo water + dump near corridor",
    },
]


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _point_in_corridor(
    lat: float,
    lng: float,
    samples: list[tuple[float, float]],
    corridor_km: float,
) -> float | None:
    """Return min distance_km to sample points, or None if outside corridor."""
    if not samples:
        return None
    best = min(_haversine_km(lat, lng, s[0], s[1]) for s in samples)
    return best if best <= corridor_km else None


def _demo_services(
    *,
    samples: list[tuple[float, float]],
    service_types: list[str],
    corridor_km: float,
    max_results: int,
) -> list[dict[str, Any]]:
    wanted = set(service_types)
    hits: list[dict[str, Any]] = []
    for poi in _DEMO_POIS:
        types = [t for t in poi["service_types"] if t in wanted]
        if not types:
            continue
        d = _point_in_corridor(poi["lat"], poi["lng"], samples, corridor_km)
        if d is None and samples:
            # If no polyline, allow all demo POIs with synthetic distance from first type
            continue
        if not samples:
            d = 0.0
        hits.append(
            {
                "id": f"demo:{poi['name']}",
                "name": poi["name"],
                "lat": poi["lat"],
                "lng": poi["lng"],
                "service_types": types,
                "distance_to_route_km": round(float(d or 0), 2),
                "provider": "demo",
                "notes": poi.get("notes"),
                "policy_uncertain": bool(poi.get("policy_uncertain")),
                "must_stop_before": None,
            }
        )
    hits.sort(key=lambda x: x["distance_to_route_km"])
    return hits[:max_results]


def _places_services(
    *,
    samples: list[tuple[float, float]],
    service_types: list[str],
    radius_m: int,
    max_results: int,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    errors: dict[str, str] = {}
    seen: set[str] = set()
    hits: list[dict[str, Any]] = []
    for lat, lng in samples:
        for st in service_types:
            q = SERVICE_QUERIES.get(st, st.replace("_", " "))
            out = places_search_tool(
                "places_search",
                {
                    "text_query": q,
                    "lat": lat,
                    "lng": lng,
                    "radius_m": radius_m,
                    "max_results": min(4, max_results),
                },
            )
            if out.get("field_status", {}).get("places") not in ("found", "uncertain"):
                err = (out.get("answers") or {}).get("error")
                if err:
                    errors[st] = str(err)[:200]
                continue
            for p in (out.get("answers") or {}).get("places") or []:
                pid = str(p.get("id") or p.get("name"))
                if pid in seen:
                    continue
                seen.add(pid)
                plat, plng = p.get("lat"), p.get("lng")
                d = None
                if plat is not None and plng is not None:
                    d = round(_haversine_km(float(plat), float(plng), lat, lng), 2)
                hits.append(
                    {
                        "id": pid,
                        "name": p.get("name"),
                        "lat": plat,
                        "lng": plng,
                        "service_types": [st],
                        "distance_to_route_km": d,
                        "provider": "google_places",
                        "rating": p.get("rating"),
                        "address": p.get("address"),
                        "maps_uri": p.get("maps_uri"),
                        "policy_uncertain": st == "overnight_parking",
                        "must_stop_before": None,
                    }
                )
    hits.sort(key=lambda x: (x.get("distance_to_route_km") is None, x.get("distance_to_route_km") or 99))
    return hits[:max_results], errors


def rv_services_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Search RV services along a route corridor.

    Args:
      overview_polyline: Google encoded polyline (preferred)
      samples: optional [[lat,lng], ...] if no polyline
      service_types: list (default dump_station, fresh_water, propane, fuel)
      corridor_km: buffer half-width (default 25)
      radius_m: Places search radius per sample (default 20000)
      max_results: int
      demo: bool — use fixture POIs (no API)
      day_legs: optional [{day_index, distance_km|drive_hours}] for must_stop_before
      vehicle: optional {tank_caps, burn_rates, start_fill}
      plan_tanks: bool (default True) — run tank simulation + annotate
    """
    from rv_tools.tank_plan import plan_must_stops

    service_types = list(
        args.get("service_types")
        or ["dump_station", "fresh_water", "propane", "fuel"]
    )
    corridor_km = float(args.get("corridor_km") or 25)
    radius_m = int(args.get("radius_m") or 20000)
    max_results = min(int(args.get("max_results") or 12), 30)
    demo = bool(args.get("demo"))
    plan_tanks = args.get("plan_tanks")
    if plan_tanks is None:
        plan_tanks = True

    samples: list[tuple[float, float]] = []
    poly = args.get("overview_polyline") or args.get("polyline")
    if poly:
        samples = sample_polyline(str(poly), max_samples=int(args.get("max_samples") or 5))
    elif args.get("samples"):
        samples = [(float(a[0]), float(a[1])) for a in args["samples"]]
    elif args.get("lat") is not None and args.get("lng") is not None:
        samples = [(float(args["lat"]), float(args["lng"]))]

    mode = "demo"
    errors: dict[str, str] = {}
    if demo or not samples:
        if not samples:
            samples = [
                (37.77, -122.42),
                (37.75, -121.45),
                (37.84, -120.85),
                (37.75, -119.59),
            ]
        pois = _demo_services(
            samples=samples,
            service_types=service_types,
            corridor_km=corridor_km,
            max_results=max_results,
        )
        mode = "demo"
    else:
        try:
            pois, errors = _places_services(
                samples=samples,
                service_types=service_types,
                radius_m=radius_m,
                max_results=max_results,
            )
            mode = "places"
        except Exception as exc:  # noqa: BLE001
            return {
                "answers": {"error": str(exc), "services": [], "count": 0},
                "field_status": {"rv_services": "uncertain"},
            }

    day_legs = args.get("day_legs")
    if not day_legs:
        # Default SF→Yosemite-ish 2-day split for tank planning demos
        day_legs = [
            {"day_index": 1, "distance_km": 180, "from": "SF", "to": "Central Valley"},
            {"day_index": 2, "distance_km": 120, "from": "Central Valley", "to": "Yosemite"},
        ]

    tank_plan = None
    if plan_tanks:
        tank_plan = plan_must_stops(
            services=pois,
            day_legs=list(day_legs),
            samples=samples,
            vehicle=args.get("vehicle") if isinstance(args.get("vehicle"), dict) else None,
        )
        pois = tank_plan["services"]

    status = "found" if pois else ("uncertain" if errors else "unknown")
    return {
        "answers": {
            "services": pois,
            "count": len(pois),
            "corridor_km": corridor_km,
            "sample_count": len(samples),
            "mode": mode,
            "source_errors": errors or None,
            "day_legs": day_legs,
            "tank_plan": {
                "deadlines": (tank_plan or {}).get("simulation", {}).get("deadlines"),
                "timeline": (tank_plan or {}).get("simulation", {}).get("timeline"),
                "uncovered_deadlines": (tank_plan or {}).get("uncovered_deadlines"),
                "ok": (tank_plan or {}).get("ok"),
            }
            if tank_plan
            else None,
        },
        "field_status": {"rv_services": status},
    }
