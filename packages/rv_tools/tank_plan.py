"""RV tank / resource burn model → must_stop_before markers for corridor services.

Not a campsite list: only consumption physics + day-leg distances.
Defaults approximate a mid-size Class C; callers may override.
"""

from __future__ import annotations

from typing import Any


DEFAULT_CAPS: dict[str, float] = {
    "fresh_gal": 40.0,
    "gray_gal": 40.0,
    "black_gal": 25.0,
    "propane_lb": 40.0,
    "fuel_gal": 55.0,
}

DEFAULT_RATES: dict[str, float] = {
    "fresh_gal_per_day": 12.0,
    "gray_gal_per_day": 10.0,
    "black_gal_per_day": 4.0,
    "propane_lb_per_day": 2.0,
    "mpg": 8.0,  # miles per gallon, Class C-ish
}

# Soft reserves: stop before we hit these levels
DEFAULT_THRESHOLDS: dict[str, float] = {
    "fresh_min_frac": 0.20,  # refill before <20% fresh
    "gray_max_frac": 0.80,
    "black_max_frac": 0.80,
    "propane_min_frac": 0.25,
    "fuel_min_frac": 0.25,
}


def _f(d: dict[str, Any] | None, key: str, default: float) -> float:
    if not d:
        return default
    try:
        return float(d.get(key, default))
    except (TypeError, ValueError):
        return default


def project_distance_along_route_km(
    lat: float,
    lng: float,
    samples: list[tuple[float, float]],
) -> float | None:
    """Approximate along-route km as distance to nearest sample * sample index spacing."""
    if not samples:
        return None
    import math

    def hav(a: tuple[float, float], b: tuple[float, float]) -> float:
        r = 6371.0
        p1, p2 = math.radians(a[0]), math.radians(b[0])
        dphi = math.radians(b[0] - a[0])
        dlmb = math.radians(b[1] - a[1])
        x = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
        return 2 * r * math.asin(math.sqrt(x))

    # Cumulative length along samples
    cum = [0.0]
    for i in range(1, len(samples)):
        cum.append(cum[-1] + hav(samples[i - 1], samples[i]))
    best_i = 0
    best_d = float("inf")
    for i, s in enumerate(samples):
        d = hav((lat, lng), s)
        if d < best_d:
            best_d = d
            best_i = i
    return round(cum[best_i], 1)


def simulate_day_legs(
    day_legs: list[dict[str, Any]],
    *,
    caps: dict[str, float] | None = None,
    rates: dict[str, float] | None = None,
    thresholds: dict[str, float] | None = None,
    start_fill: dict[str, float] | None = None,
) -> dict[str, Any]:
    """
    Walk day legs and emit resource deadlines.

    day_legs items: {day_index, distance_km?, drive_hours?}
    Returns deadlines like:
      [{"resource":"fresh_water","must_stop_before_day":2,"reason":"..."}, ...]
    """
    caps_m = {**DEFAULT_CAPS, **(caps or {})}
    rates_m = {**DEFAULT_RATES, **(rates or {})}
    thr = {**DEFAULT_THRESHOLDS, **(thresholds or {})}

    # Start full unless overridden (fill fractions 0..1 or absolute gallons)
    state = {
        "fresh": caps_m["fresh_gal"],
        "gray": 0.0,
        "black": 0.0,
        "propane": caps_m["propane_lb"],
        "fuel": caps_m["fuel_gal"],
    }
    if start_fill:
        for k, sk in (
            ("fresh_gal", "fresh"),
            ("gray_gal", "gray"),
            ("black_gal", "black"),
            ("propane_lb", "propane"),
            ("fuel_gal", "fuel"),
        ):
            if k in start_fill:
                state[sk] = float(start_fill[k])

    deadlines: list[dict[str, Any]] = []
    timeline: list[dict[str, Any]] = []
    mpg = max(rates_m["mpg"], 1.0)

    def add_deadline(resource: str, day: int, reason: str) -> None:
        if any(d["resource"] == resource for d in deadlines):
            return  # first breach wins
        deadlines.append(
            {
                "resource": resource,
                "must_stop_before_day": int(day),
                "reason": reason,
            }
        )

    legs = sorted(day_legs or [], key=lambda x: int(x.get("day_index") or 0))
    if not legs:
        # Synthetic single day if none provided
        legs = [{"day_index": 1, "distance_km": 250}]

    for leg in legs:
        day = int(leg.get("day_index") or 1)
        dist_km = leg.get("distance_km")
        if dist_km is None and leg.get("drive_hours") is not None:
            # ~65 km/h RV average
            dist_km = float(leg["drive_hours"]) * 65.0
        dist_km = float(dist_km or 200.0)
        dist_mi = dist_km * 0.621371

        # Daily living burn (independent of miles)
        state["fresh"] -= rates_m["fresh_gal_per_day"]
        state["gray"] += rates_m["gray_gal_per_day"]
        state["black"] += rates_m["black_gal_per_day"]
        state["propane"] -= rates_m["propane_lb_per_day"]
        fuel_burn = dist_mi / mpg
        state["fuel"] -= fuel_burn

        snap = {
            "day_index": day,
            "distance_km": round(dist_km, 1),
            "fresh_gal": round(state["fresh"], 1),
            "gray_gal": round(state["gray"], 1),
            "black_gal": round(state["black"], 1),
            "propane_lb": round(state["propane"], 1),
            "fuel_gal": round(state["fuel"], 1),
        }
        timeline.append(snap)

        if state["fresh"] < caps_m["fresh_gal"] * thr["fresh_min_frac"]:
            add_deadline(
                "fresh_water",
                day,
                f"淡水将低于 {int(thr['fresh_min_frac']*100)}%（约 {state['fresh']:.0f} gal）",
            )
        if state["gray"] > caps_m["gray_gal"] * thr["gray_max_frac"]:
            add_deadline(
                "dump_station",
                day,
                f"灰水将超过 {int(thr['gray_max_frac']*100)}%（约 {state['gray']:.0f} gal）",
            )
        if state["black"] > caps_m["black_gal"] * thr["black_max_frac"]:
            add_deadline(
                "dump_station",
                day,
                f"黑水将超过 {int(thr['black_max_frac']*100)}%（约 {state['black']:.0f} gal）",
            )
        if state["propane"] < caps_m["propane_lb"] * thr["propane_min_frac"]:
            add_deadline(
                "propane",
                day,
                f"丙烷将低于 {int(thr['propane_min_frac']*100)}%",
            )
        if state["fuel"] < caps_m["fuel_gal"] * thr["fuel_min_frac"]:
            add_deadline(
                "fuel",
                day,
                f"燃油将低于 {int(thr['fuel_min_frac']*100)}%（本段约耗 {fuel_burn:.1f} gal）",
            )

    return {
        "caps": caps_m,
        "rates": rates_m,
        "thresholds": thr,
        "timeline": timeline,
        "deadlines": deadlines,
    }


def annotate_services_must_stop(
    services: list[dict[str, Any]],
    *,
    deadlines: list[dict[str, Any]],
    day_legs: list[dict[str, Any]],
    samples: list[tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """
    Attach must_stop_before to each service that can satisfy a deadline,
    and mark urgency if the POI lies before the deadline day along the route.
    """
    # Map day -> cumulative distance end
    legs = sorted(day_legs or [], key=lambda x: int(x.get("day_index") or 0))
    if not legs:
        legs = [{"day_index": 1, "distance_km": 250}]
    cum_end: dict[int, float] = {}
    total = 0.0
    for leg in legs:
        day = int(leg.get("day_index") or 1)
        dist = float(leg.get("distance_km") or 200.0)
        if leg.get("distance_km") is None and leg.get("drive_hours") is not None:
            dist = float(leg["drive_hours"]) * 65.0
        total += dist
        cum_end[day] = total

    resource_to_types = {
        "fresh_water": {"fresh_water"},
        "dump_station": {"dump_station"},
        "propane": {"propane"},
        "fuel": {"fuel"},
    }

    out: list[dict[str, Any]] = []
    for s in services:
        row = dict(s)
        types = set(row.get("service_types") or [])
        lat, lng = row.get("lat"), row.get("lng")
        along = row.get("distance_along_route_km")
        if along is None and samples and lat is not None and lng is not None:
            along = project_distance_along_route_km(float(lat), float(lng), samples)
            row["distance_along_route_km"] = along

        matches: list[dict[str, Any]] = []
        for dl in deadlines:
            need = dl["resource"]
            ok_types = resource_to_types.get(need, {need})
            if not (types & ok_types):
                continue
            day = int(dl["must_stop_before_day"])
            limit_km = cum_end.get(day, total)
            useful = True
            if along is not None and along > limit_km + 15:
                # Service is past the deadline window along the route
                useful = False
            matches.append(
                {
                    "resource": need,
                    "must_stop_before_day": day,
                    "reason": dl["reason"],
                    "along_route_before_deadline": useful,
                }
            )

        if matches:
            # Prefer the earliest deadline this POI can serve
            matches.sort(key=lambda m: m["must_stop_before_day"])
            best = matches[0]
            row["must_stop_before"] = {
                "day_index": best["must_stop_before_day"],
                "resource": best["resource"],
                "reason": best["reason"],
                "urgent": bool(best["along_route_before_deadline"]),
            }
            row["deadline_matches"] = matches
        else:
            row["must_stop_before"] = None
        out.append(row)

    # Sort: urgent must-stops first, then nearer to route
    def sort_key(x: dict[str, Any]) -> tuple:
        m = x.get("must_stop_before") or {}
        urgent = 0 if m.get("urgent") else 1
        day = int(m.get("day_index") or 99)
        dist = x.get("distance_to_route_km")
        dist_v = float(dist) if isinstance(dist, (int, float)) else 99.0
        return (urgent, day, dist_v)

    out.sort(key=sort_key)
    return out


def plan_must_stops(
    *,
    services: list[dict[str, Any]],
    day_legs: list[dict[str, Any]] | None = None,
    samples: list[tuple[float, float]] | None = None,
    vehicle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run tank simulation and annotate services."""
    vehicle = vehicle or {}
    caps = vehicle.get("tank_caps") or vehicle.get("caps")
    rates = vehicle.get("burn_rates") or vehicle.get("rates")
    start_fill = vehicle.get("start_fill")
    sim = simulate_day_legs(
        list(day_legs or []),
        caps=caps if isinstance(caps, dict) else None,
        rates=rates if isinstance(rates, dict) else None,
        start_fill=start_fill if isinstance(start_fill, dict) else None,
    )
    annotated = annotate_services_must_stop(
        services,
        deadlines=sim["deadlines"],
        day_legs=list(day_legs or []),
        samples=samples,
    )
    missing = []
    for dl in sim["deadlines"]:
        need = dl["resource"]
        covered = any(
            (s.get("must_stop_before") or {}).get("resource") == need
            and (s.get("must_stop_before") or {}).get("urgent")
            for s in annotated
        )
        if not covered:
            missing.append(dl)
    return {
        "simulation": sim,
        "services": annotated,
        "uncovered_deadlines": missing,
        "ok": len(missing) == 0 or not sim["deadlines"],
    }
