"""Apply canvas U2 annotations (avoid polygon / overnight pick) → replan hints."""

from __future__ import annotations

from typing import Any


def _point_in_ring(lat: float, lng: float, ring: list[list[float]]) -> bool:
    """Ray casting; ring is [[lat,lng], ...] (closed or open)."""
    if len(ring) < 3:
        return False
    pts = ring[:]
    if pts[0] != pts[-1]:
        pts = pts + [pts[0]]
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        yi, xi = float(pts[i][0]), float(pts[i][1])
        yj, xj = float(pts[j][0]), float(pts[j][1])
        intersect = ((yi > lat) != (yj > lat)) and (
            lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        )
        if intersect:
            inside = not inside
        j = i
    return inside


def apply_canvas_annotation(
    trip: dict[str, Any] | None,
    annotation: dict[str, Any],
) -> dict[str, Any]:
    """
    Merge a user canvas annotation into trip state and emit a replan_log entry.

    annotation kinds:
      - avoid_polygon: { kind, ring: [[lat,lng],...], label? }
      - select_overnight: { kind, place: {id?, name, lat, lng, ...} }
      - select_itinerary_items: { kind, items: [{day_index, kind, id|name, selected}] }
    """
    trip = dict(trip or {})
    kind = str(annotation.get("kind") or annotation.get("type") or "").strip()
    log: list[dict[str, Any]] = list(trip.get("replan_log") or [])
    spatial = dict(trip.get("spatial_hints") or {})
    overnight = dict(trip.get("overnight") or {})

    if kind in ("select_itinerary_items", "itinerary_select", "select_items"):
        from rv_tools.itinerary_select import apply_itinerary_selections

        lang = str(annotation.get("lang") or trip.get("language") or "zh")
        places_fn = annotation.get("places_fn")  # usually injected by server
        return apply_itinerary_selections(
            trip,
            list(annotation.get("items") or []),
            lang=lang,
            places_fn=places_fn if callable(places_fn) else None,
            live_refresh=bool(annotation.get("live_refresh")),
        )

    if kind == "avoid_polygon":
        ring = annotation.get("ring") or annotation.get("coordinates") or []
        if len(ring) < 3:
            return {
                "ok": False,
                "error": "avoid_polygon needs >=3 vertices",
                "trip": trip,
            }
        avoids = list(spatial.get("avoid_polygons") or [])
        entry = {
            "ring": ring,
            "label": annotation.get("label") or f"avoid_{len(avoids)+1}",
            "source": "canvas_u2",
        }
        avoids.append(entry)
        spatial["avoid_polygons"] = avoids
        # Soft constraint note for planner
        notes = str(overnight.get("notes") or "")
        tag = f"[avoid:{entry['label']}]"
        if tag not in notes:
            overnight["notes"] = (notes + " " + tag).strip()
        log.append(
            {
                "op": "add_avoid_polygon",
                "label": entry["label"],
                "vertices": len(ring),
                "source": "canvas_u2",
            }
        )
        trip["spatial_hints"] = spatial
        trip["overnight"] = overnight
        trip["replan_log"] = log
        trip["needs_replan"] = True
        return {
            "ok": True,
            "kind": kind,
            "confirmation": f"已记录避让区「{entry['label']}」（{len(ring)} 点），将触发改线。",
            "trip": trip,
            "replan_log": log,
        }

    if kind == "select_overnight":
        place = annotation.get("place") or annotation
        from rv_tools.overnight import overnight_eligible

        ok, reason = overnight_eligible(
            {
                "name": place.get("name"),
                "category": place.get("category"),
                "description": place.get("description") or "",
                "access": place.get("access") or place.get("road_access"),
            }
        )
        if not ok:
            label = {
                "service_only_not_overnight": "这是补给/排污点，不能作为过夜营地",
                "not_road_accessible": "该点不通公路或不可驾车抵达，不能作为 RV 过夜候选",
            }.get(reason or "", "该点不适合作为过夜营地")
            return {
                "ok": False,
                "error": label,
                "trip": trip,
                "reject_reason": reason,
            }
        name = place.get("name") or "selected_stop"
        pick = {
            "id": place.get("id"),
            "name": name,
            "lat": place.get("lat"),
            "lng": place.get("lng"),
            "category": place.get("category"),
            "provider": place.get("provider") or "canvas",
            "source": "canvas_u2",
        }
        spatial["preferred_overnight"] = pick
        overnight["preferred_stop"] = pick
        notes = str(overnight.get("notes") or "")
        tag = f"[prefer:{name}]"
        if tag not in notes:
            overnight["notes"] = (notes + " " + tag).strip()
        log.append(
            {
                "op": "select_overnight",
                "name": name,
                "lat": pick.get("lat"),
                "lng": pick.get("lng"),
                "source": "canvas_u2",
            }
        )
        trip["spatial_hints"] = spatial
        trip["overnight"] = overnight
        trip["replan_log"] = log
        trip["needs_replan"] = True
        return {
            "ok": True,
            "kind": kind,
            "confirmation": f"已点选营地「{name}」作为过夜偏好，将触发 overnight 调整。",
            "trip": trip,
            "replan_log": log,
            "preferred_overnight": pick,
        }

    return {"ok": False, "error": f"unknown annotation kind: {kind}", "trip": trip}


def filter_pois_outside_avoids(
    pois: list[dict[str, Any]],
    avoid_polygons: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Drop POIs that fall inside any avoid ring."""
    rings = [p.get("ring") for p in (avoid_polygons or []) if p.get("ring")]
    if not rings:
        return pois
    kept = []
    for p in pois:
        lat, lng = p.get("lat"), p.get("lng")
        if lat is None or lng is None:
            kept.append(p)
            continue
        if any(_point_in_ring(float(lat), float(lng), ring) for ring in rings):
            continue
        kept.append(p)
    return kept
