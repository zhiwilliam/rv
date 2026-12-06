"""Route replan from canvas avoid polygons / preferred overnight → via waypoints."""

from __future__ import annotations

import math
from typing import Any

from rv_tools.canvas_annotate import _point_in_ring
from rv_tools.maps import compute_routes, decode_polyline, encode_polyline


def polygon_centroid(ring: list[list[float]]) -> tuple[float, float]:
    lats = [float(p[0]) for p in ring]
    lngs = [float(p[1]) for p in ring]
    return sum(lats) / len(lats), sum(lngs) / len(lngs)


def polygon_bbox(ring: list[list[float]]) -> tuple[float, float, float, float]:
    lats = [float(p[0]) for p in ring]
    lngs = [float(p[1]) for p in ring]
    return min(lats), max(lats), min(lngs), max(lngs)


def segment_crosses_ring(
    a: tuple[float, float],
    b: tuple[float, float],
    ring: list[list[float]],
) -> bool:
    """True if segment AB enters the polygon (endpoint inside or edge crosses)."""
    if _point_in_ring(a[0], a[1], ring) or _point_in_ring(b[0], b[1], ring):
        return True
    # Sample midpoints along the segment
    for t in (0.25, 0.5, 0.75):
        lat = a[0] + (b[0] - a[0]) * t
        lng = a[1] + (b[1] - a[1]) * t
        if _point_in_ring(lat, lng, ring):
            return True
    return False


def polyline_hits_avoids(
    coords: list[tuple[float, float]],
    avoid_polygons: list[dict[str, Any]],
) -> list[str]:
    """Return labels of avoid polygons that the polyline intersects."""
    hits: list[str] = []
    if len(coords) < 2:
        return hits
    for poly in avoid_polygons or []:
        ring = poly.get("ring") or []
        if len(ring) < 3:
            continue
        label = str(poly.get("label") or "avoid")
        for i in range(len(coords) - 1):
            if segment_crosses_ring(coords[i], coords[i + 1], ring):
                hits.append(label)
                break
    return hits


def _offset_deg(lat: float, meters: float, bearing_rad: float) -> tuple[float, float]:
    """Approximate lat/lng offset by meters at bearing (0=N, π/2=E)."""
    dlat = (meters * math.cos(bearing_rad)) / 111_320.0
    dlng = (meters * math.sin(bearing_rad)) / (111_320.0 * max(math.cos(math.radians(lat)), 0.2))
    return dlat, dlng


def detour_via_for_polygon(
    ring: list[list[float]],
    route_coords: list[tuple[float, float]],
    *,
    side: int = 1,
) -> tuple[float, float] | None:
    """
    Place a via point outside the avoid polygon, roughly perpendicular to route
    direction near the first intersecting segment.
    """
    if len(ring) < 3:
        return None
    c_lat, c_lng = polygon_centroid(ring)
    min_lat, max_lat, min_lng, max_lng = polygon_bbox(ring)
    diag_m = math.hypot((max_lat - min_lat) * 111_320, (max_lng - min_lng) * 90_000)
    offset_m = max(diag_m * 0.7, 8_000)

    if len(route_coords) < 2:
        # No baseline: offset north/south of centroid
        bearing = 0.0 if side > 0 else math.pi
        for scale in (1.0, 1.5, 2.2, 3.0):
            odlat, odlng = _offset_deg(c_lat, offset_m * scale, bearing)
            cand = (c_lat + odlat, c_lng + odlng)
            if not _point_in_ring(cand[0], cand[1], ring):
                return cand
        return c_lat + 0.12 * side, c_lng

    hit_i = None
    for i in range(len(route_coords) - 1):
        if segment_crosses_ring(route_coords[i], route_coords[i + 1], ring):
            hit_i = i
            break
    if hit_i is None:
        return c_lat + 0.08 * side, c_lng

    a, b = route_coords[hit_i], route_coords[hit_i + 1]
    dlat, dlng = b[0] - a[0], b[1] - a[1]
    bearing = math.atan2(dlng, dlat)
    perp = bearing + (math.pi / 2) * side

    for scale in (1.0, 1.5, 2.2, 3.0):
        odlat, odlng = _offset_deg(c_lat, offset_m * scale, perp)
        cand = (c_lat + odlat, c_lng + odlng)
        if not _point_in_ring(cand[0], cand[1], ring):
            return cand
    return c_lat + 0.12 * side, c_lng + 0.12 * side


def build_via_waypoints(
    route_coords: list[tuple[float, float]],
    spatial_hints: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Build via waypoints ordered along the corridor (minimize backtracking)."""
    from rv_tools.drive_legs import order_along_corridor, progress_on_polyline

    spatial = spatial_hints or {}
    vias: list[dict[str, Any]] = []
    avoids = spatial.get("avoid_polygons") or []
    for i, poly in enumerate(avoids):
        ring = poly.get("ring") or []
        if len(ring) < 3:
            continue
        # Alternate sides to reduce stacking
        side = 1 if i % 2 == 0 else -1
        pt = detour_via_for_polygon(ring, route_coords, side=side)
        if not pt:
            continue
        # If still hits after first side, flip
        if _point_in_ring(pt[0], pt[1], ring):
            pt = detour_via_for_polygon(ring, route_coords, side=-side) or pt
        via = {
            "lat": round(pt[0], 5),
            "lng": round(pt[1], 5),
            "via": True,
            "reason": f"avoid:{poly.get('label') or i}",
            "kind": "avoid_detour",
        }
        if route_coords and len(route_coords) >= 2:
            via["_progress"] = progress_on_polyline(via["lat"], via["lng"], route_coords)
        vias.append(via)

    pref = spatial.get("preferred_overnight") or {}
    plat, plng = pref.get("lat"), pref.get("lng")
    if plat is not None and plng is not None:
        via = {
            "lat": float(plat),
            "lng": float(plng),
            "via": False,
            "reason": f"prefer:{pref.get('name') or 'overnight'}",
            "kind": "preferred_overnight",
        }
        if route_coords and len(route_coords) >= 2:
            via["_progress"] = progress_on_polyline(via["lat"], via["lng"], route_coords)
        vias.append(via)

    # User-selected itinerary stops — sort along corridor before appending
    raw_stops: list[dict[str, Any]] = []
    for i, stop in enumerate(spatial.get("selected_stops") or []):
        slat, slng = stop.get("lat"), stop.get("lng")
        if slat is None or slng is None:
            continue
        # Skip duplicate of preferred overnight
        if (
            plat is not None
            and plng is not None
            and abs(float(slat) - float(plat)) < 1e-5
            and abs(float(slng) - float(plng)) < 1e-5
        ):
            continue
        raw_stops.append(
            {
                "lat": float(slat),
                "lng": float(slng),
                "via": True,
                "reason": f"select:{stop.get('kind')}:{stop.get('name') or i}",
                "kind": f"selected_{stop.get('kind') or 'stop'}",
                "name": stop.get("name"),
                "day_index": stop.get("day_index"),
            }
        )

    origin = route_coords[0] if route_coords else None
    dest = route_coords[-1] if route_coords else None
    ordered_stops = order_along_corridor(
        raw_stops,
        origin=(float(origin[0]), float(origin[1])) if origin else None,
        destination=(float(dest[0]), float(dest[1])) if dest else None,
        route_coords=route_coords if route_coords else None,
    )
    for via in ordered_stops:
        if route_coords and len(route_coords) >= 2:
            via["_progress"] = progress_on_polyline(
                float(via["lat"]), float(via["lng"]), route_coords
            )
        vias.append(via)

    # Final order: along corridor progress so Maps intermediates do not zig-zag
    if route_coords and len(route_coords) >= 2:
        vias.sort(key=lambda v: (float(v.get("_progress") or 0.0), str(v.get("kind") or "")))
    else:
        vias = order_along_corridor(vias, origin=origin, destination=dest)

    for v in vias:
        v.pop("_progress", None)
    return vias


def demo_detour_polyline(
    base_coords: list[tuple[float, float]],
    vias: list[dict[str, Any]],
    avoid_polygons: list[dict[str, Any]] | None = None,
) -> list[tuple[float, float]]:
    """Offline geometric rewrite: drop points inside avoids, splice via detours."""
    if not base_coords:
        return base_coords
    rings = [p.get("ring") for p in (avoid_polygons or []) if p.get("ring") and len(p.get("ring") or []) >= 3]
    coords = list(base_coords)
    if rings:
        kept: list[tuple[float, float]] = []
        for i, pt in enumerate(coords):
            inside = any(_point_in_ring(pt[0], pt[1], ring) for ring in rings)
            # Keep endpoints even if somehow inside
            if inside and i not in (0, len(coords) - 1):
                continue
            kept.append(pt)
        coords = kept if len(kept) >= 2 else list(base_coords)

    for v in vias:
        vlat, vlng = float(v["lat"]), float(v["lng"])
        best_i = min(
            range(len(coords)),
            key=lambda i: (coords[i][0] - vlat) ** 2 + (coords[i][1] - vlng) ** 2,
        )
        insert_at = min(max(best_i, 1), len(coords) - 1)
        # Avoid duplicate consecutive points
        if coords[insert_at] != (vlat, vlng) and coords[insert_at - 1] != (vlat, vlng):
            coords.insert(insert_at, (vlat, vlng))
    return coords


def estimate_route_metrics(coords: list[tuple[float, float]]) -> dict[str, Any]:
    dist_m = 0.0
    for i in range(len(coords) - 1):
        a, b = coords[i], coords[i + 1]
        # haversine
        r = 6371000.0
        p1, p2 = math.radians(a[0]), math.radians(b[0])
        dphi = math.radians(b[0] - a[0])
        dlmb = math.radians(b[1] - a[1])
        x = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
        dist_m += 2 * r * math.asin(math.sqrt(x))
    # Assume ~80 km/h average for demo duration
    dur_s = int(dist_m / (80_000 / 3600)) if dist_m else 0
    return {
        "distance_m": int(dist_m),
        "duration_s": dur_s,
        "distance_km": round(dist_m / 1000, 1),
        "duration_hours": round(dur_s / 3600, 2),
    }


def replan_route(
    *,
    origin: str | dict[str, Any],
    destination: str | dict[str, Any],
    spatial_hints: dict[str, Any] | None = None,
    base_polyline: str | None = None,
    base_coords: list[tuple[float, float]] | list[list[float]] | None = None,
    demo: bool = False,
) -> dict[str, Any]:
    """
    Recompute route honoring avoid polygons and preferred overnight.

    Returns tool-shaped {answers, field_status}.
    """
    spatial = spatial_hints or {}
    origin_s = origin.get("place") if isinstance(origin, dict) else origin
    dest_s = destination.get("place") if isinstance(destination, dict) else destination
    if not origin_s or not dest_s:
        return {
            "answers": {"error": "origin/destination required"},
            "field_status": {"route": "unknown"},
        }

    # Baseline coordinates for geometry
    coords: list[tuple[float, float]] = []
    if base_coords:
        coords = [(float(p[0]), float(p[1])) for p in base_coords]
    elif base_polyline:
        coords = decode_polyline(base_polyline)
    elif demo or spatial.get("avoid_polygons"):
        # SF → Yosemite-ish corridor as geometry baseline when none provided
        coords = [
            (37.77, -122.42),
            (37.75, -121.45),
            (37.84, -120.85),
            (37.75, -119.59),
        ]

    vias = (
        build_via_waypoints(coords, spatial)
        if (
            coords
            or spatial.get("preferred_overnight")
            or spatial.get("selected_stops")
            or spatial.get("avoid_polygons")
        )
        else []
    )
    if not vias and spatial.get("preferred_overnight"):
        pref = spatial["preferred_overnight"]
        if pref.get("lat") is not None and pref.get("lng") is not None:
            vias = [
                {
                    "lat": float(pref["lat"]),
                    "lng": float(pref["lng"]),
                    "via": False,
                    "reason": f"prefer:{pref.get('name')}",
                    "kind": "preferred_overnight",
                }
            ]

    baseline_hits = polyline_hits_avoids(coords, spatial.get("avoid_polygons") or []) if coords else []

    # Offline / explicit demo path
    if demo:
        new_coords = (
            demo_detour_polyline(coords, vias, spatial.get("avoid_polygons") or [])
            if (vias or spatial.get("avoid_polygons"))
            else coords
        )
        metrics = estimate_route_metrics(new_coords)
        poly = encode_polyline(new_coords)
        after_hits = polyline_hits_avoids(new_coords, spatial.get("avoid_polygons") or [])
        # If still hitting, force-inject vias and drop midpoints again
        if after_hits and vias:
            new_coords = demo_detour_polyline(coords, vias, spatial.get("avoid_polygons") or [])
            # Also ensure no midpoint samples remain inside: densify only outside
            cleaned: list[tuple[float, float]] = [new_coords[0]]
            for pt in new_coords[1:-1]:
                if any(
                    _point_in_ring(pt[0], pt[1], p.get("ring") or [])
                    for p in (spatial.get("avoid_polygons") or [])
                ):
                    continue
                cleaned.append(pt)
            cleaned.append(new_coords[-1])
            new_coords = cleaned
            metrics = estimate_route_metrics(new_coords)
            poly = encode_polyline(new_coords)
            after_hits = polyline_hits_avoids(new_coords, spatial.get("avoid_polygons") or [])
        route = {
            "route_index": 0,
            "summary": "demo_replan",
            "legs": [],
            **metrics,
            "overview_polyline": poly,
            "overview_coords": [[c[0], c[1]] for c in new_coords],
            "warnings": [],
            "via_waypoints": vias,
            "avoid_hits_before": baseline_hits,
            "avoid_hits_after": after_hits,
            "replanned": bool(vias or baseline_hits),
            "mode": "demo",
        }
        return {
            "answers": {
                "provider": "demo_replan",
                "routes": [route],
                "selected_route_index": 0,
                "spatial_applied": {
                    "avoid_count": len(spatial.get("avoid_polygons") or []),
                    "preferred_overnight": spatial.get("preferred_overnight"),
                    "via_count": len(vias),
                },
            },
            "field_status": {"route": "found"},
        }

    if not vias:
        # Plain route — no spatial constraints
        try:
            raw = compute_routes(str(origin_s), str(dest_s), alternatives=False)
            from rv_tools.maps import _summarize_route

            summary = _summarize_route(raw)
            if not summary.get("routes"):
                return {
                    "answers": {"error": "no routes returned"},
                    "field_status": {"route": "uncertain"},
                }
            return {"answers": summary, "field_status": {"route": "found"}}
        except Exception as exc:  # noqa: BLE001
            return {
                "answers": {"error": str(exc)},
                "field_status": {"route": "uncertain"},
            }

    try:
        intermediates = [
            {
                "location": {"latLng": {"latitude": v["lat"], "longitude": v["lng"]}},
                "via": bool(v.get("via", True)),
            }
            for v in vias
        ]
        raw = compute_routes(
            str(origin_s),
            str(dest_s),
            alternatives=False,
            intermediates=intermediates,
        )
        from rv_tools.maps import _summarize_route

        summary = _summarize_route(raw)
        if not summary.get("routes"):
            return {
                "answers": {"error": "no routes returned", "via_waypoints": vias},
                "field_status": {"route": "uncertain"},
            }
        r0 = summary["routes"][0]
        poly = r0.get("overview_polyline") or ""
        new_coords = decode_polyline(poly) if poly else []
        after_hits = polyline_hits_avoids(new_coords, spatial.get("avoid_polygons") or [])
        r0["via_waypoints"] = vias
        r0["avoid_hits_before"] = baseline_hits
        r0["avoid_hits_after"] = after_hits
        r0["replanned"] = True
        r0["mode"] = "google_routes_v2"
        r0["overview_coords"] = [[c[0], c[1]] for c in new_coords]
        summary["spatial_applied"] = {
            "avoid_count": len(spatial.get("avoid_polygons") or []),
            "preferred_overnight": spatial.get("preferred_overnight"),
            "via_count": len(vias),
        }
        status = "found"
        if after_hits:
            status = "uncertain"
            r0.setdefault("warnings", []).append(
                f"route may still skim avoids: {', '.join(after_hits)}"
            )
        return {"answers": summary, "field_status": {"route": status}}
    except Exception as exc:  # noqa: BLE001
        fb = replan_route(
            origin=origin_s,
            destination=dest_s,
            spatial_hints=spatial,
            base_coords=coords or None,
            demo=True,
        )
        fb["answers"]["fallback_from_error"] = str(exc)[:300]
        fb["answers"]["provider"] = "demo_replan_fallback"
        return fb


def route_replan_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Tool wrapper: apply spatial_hints and recompute route."""
    spatial = args.get("spatial_hints") or {}
    # Also accept top-level avoid_polygons / preferred_overnight
    if args.get("avoid_polygons") and "avoid_polygons" not in spatial:
        spatial = {**spatial, "avoid_polygons": args["avoid_polygons"]}
    if args.get("preferred_overnight") and "preferred_overnight" not in spatial:
        spatial = {**spatial, "preferred_overnight": args["preferred_overnight"]}
    demo = bool(args.get("demo"))
    return replan_route(
        origin=args.get("origin") or args.get("from") or {},
        destination=args.get("destination") or args.get("to") or {},
        spatial_hints=spatial,
        base_polyline=args.get("overview_polyline") or args.get("base_polyline"),
        base_coords=args.get("base_coords") or args.get("route"),
        demo=demo,
    )
