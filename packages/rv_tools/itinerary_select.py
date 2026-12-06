"""Apply user itinerary checkbox selections → schedule + route vias + meal refresh."""

from __future__ import annotations

from typing import Any, Callable

from rv_tools.drive_legs import build_drive_legs, prepare_route_chain, rank_by_proximity

ToolRunner = Callable[[str, dict[str, Any]], dict[str, Any]]

# Soft max road-km from selected sights before a restaurant is considered "too far"
_MEAL_MAX_KM = 8.0


def apply_itinerary_selections(
    trip: dict[str, Any],
    items: list[dict[str, Any]],
    *,
    lang: str = "zh",
    places_fn: ToolRunner | None = None,
    live_refresh: bool = False,
    allow_google: bool = True,
) -> dict[str, Any]:
    """
    Mark selected activities/meals/overnight on day_plans, refresh nearby meal
    options from selected attractions, rebuild schedule + drive legs, and stash
    selected stops into spatial_hints for route replan.

    items: [{day_index, kind, id|name, selected: bool}]
    kinds: attraction | event | lunch | dinner | overnight | service

    Pass items=[] to keep existing ``selected`` flags (used after corridor
    auto-pick to materialize a dwell-based schedule without UI checkboxes).
    """
    trip = dict(trip or {})
    day_plans = [dict(d) for d in (trip.get("day_plans") or [])]
    if not day_plans:
        return {"ok": False, "error": "no day_plans on trip", "trip": trip}

    # Index selections
    sel_map: dict[tuple[int, str, str], bool] = {}
    for it in items or []:
        di = int(it.get("day_index") or 0)
        kind = str(it.get("kind") or "")
        key = str(it.get("id") or it.get("name") or "")
        if not di or not kind or not key:
            continue
        sel_map[(di, kind, key)] = bool(it.get("selected"))

    selected_stops: list[dict[str, Any]] = []
    schedule_notes: list[str] = []
    all_legs: list[dict[str, Any]] = []
    prev_overnight: dict[str, Any] | None = None

    from rv_tools.traveler_profile import clock_to_hours, normalize_profile

    profile = normalize_profile(trip.get("traveler_profile"))
    wake_h = clock_to_hours(profile.get("wake_time"), 9.0) or 9.0
    sleep_h = clock_to_hours(profile.get("sleep_time"), None)
    transport = str(profile.get("primary_transport") or "rv")

    # Pass 1: mark selections + refresh meals (no Google yet)
    for d in day_plans:
        di = int(d.get("day_index") or 0)
        d["attractions"] = _mark_list(d.get("attractions"), di, "attraction", sel_map)
        d["events"] = _mark_list(d.get("events"), di, "event", sel_map)
        meals = dict(d.get("meals") or {})
        pool = dict(d.get("meal_pool") or {})
        if not pool.get("lunch"):
            pool["lunch"] = list(meals.get("lunch") or [])
        if not pool.get("dinner"):
            pool["dinner"] = list(meals.get("dinner") or [])
        d["meal_pool"] = pool

        meals["lunch"] = _mark_list(meals.get("lunch"), di, "lunch", sel_map)
        meals["dinner"] = _mark_list(meals.get("dinner"), di, "dinner", sel_map)

        anchors = _selection_anchors(d)
        meals["lunch"] = _refresh_meal_list(
            pool.get("lunch") or meals.get("lunch") or [],
            anchors,
            di,
            "lunch",
            sel_map,
            lang=lang,
            places_fn=places_fn if live_refresh else None,
            place_label=str(d.get("place") or d.get("label") or ""),
            day_lat=d.get("lat"),
            day_lng=d.get("lng"),
        )
        meals["dinner"] = _refresh_meal_list(
            pool.get("dinner") or meals.get("dinner") or [],
            anchors,
            di,
            "dinner",
            sel_map,
            lang=lang,
            places_fn=places_fn if live_refresh else None,
            place_label=str(d.get("place") or d.get("label") or ""),
            day_lat=d.get("lat"),
            day_lng=d.get("lng"),
        )
        d["meals"] = meals
        d["overnight"] = _mark_list(d.get("overnight"), di, "overnight", sel_map)
        d["services"] = _mark_list(d.get("services"), di, "service", sel_map)
        d["attractions"] = _merge_landmark_restaurants(
            d.get("attractions") or [],
            pool,
            di,
            sel_map,
            lang=lang,
        )

    # Pass 2: merge ALL trip waypoints, then ONE Google Routes batch (+ rests)
    trip_chain: list[dict[str, Any]] = []
    link: dict[str, Any] | None = None
    for d in day_plans:
        di = int(d.get("day_index") or 0)
        day_chain = _collect_day_planned_stops(d, start_from=link)
        if trip_chain and day_chain and _same_geo(trip_chain[-1], day_chain[0]):
            trip_chain.extend(day_chain[1:])
        else:
            trip_chain.extend(day_chain)
        ov_sel = [
            o
            for o in (d.get("overnight") or [])
            if o.get("selected") and o.get("lat") is not None
        ]
        if ov_sel:
            link = {**ov_sel[0], "day_index": di, "kind": "overnight"}
        elif day_chain:
            link = dict(day_chain[-1])

    _, rests_map = prepare_route_chain(
        trip_chain,
        lang=lang,
        transport=transport,
        allow_google=allow_google,
    )

    # Pass 3: build each day schedule using the shared trip rests map / leg cache
    prev_overnight = None
    for d in day_plans:
        di = int(d.get("day_index") or 0)
        sched, stops = _build_day_schedule(
            d,
            lang=lang,
            start_from=prev_overnight,
            wake_h=wake_h,
            sleep_h=sleep_h,
            transport=transport,
            allow_google=allow_google,
            rests_map=rests_map,
        )
        legs = build_drive_legs(
            stops, lang=lang, transport=transport, allow_google=allow_google
        )
        sched["drive_legs"] = legs
        if legs:
            total_km = round(sum(float(x.get("distance_km") or 0) for x in legs), 1)
            total_min = sum(int(x.get("duration_min") or 0) for x in legs)
            sched["drive_summary"] = (
                f"停车点间合计约 {total_km} km / {total_min} 分钟"
                if lang == "zh"
                else f"Between stops ~{total_km} km / {total_min} min"
            )
            sched["summary"] = f"{sched.get('summary') or ''} · {sched['drive_summary']}".strip(" ·")
        d["schedule"] = sched
        d["drive_legs"] = legs
        selected_stops.extend(stops)
        all_legs.extend(legs)
        if sched.get("summary"):
            schedule_notes.append(sched["summary"])

        ov_sel = [
            o
            for o in (d.get("overnight") or [])
            if o.get("selected") and o.get("lat") is not None
        ]
        if ov_sel:
            prev_overnight = {**ov_sel[0], "day_index": di, "kind": "overnight"}
        elif stops:
            for s in reversed(stops):
                if s.get("lat") is not None:
                    prev_overnight = dict(s)
                    break

    spatial = dict(trip.get("spatial_hints") or {})
    # Order vias along trip corridor so Maps does not zig-zag / backtrack
    from rv_tools.drive_legs import order_along_corridor

    origin_ll = None
    dest_ll = None
    o = trip.get("origin") or {}
    d = trip.get("destination") or {}
    route = trip.get("route") or {}
    coords = route.get("overview_coords") or []
    if day_plans:
        first = day_plans[0]
        last = day_plans[-1]
        origin_ll = (
            float(first["lat"]),
            float(first["lng"]),
        ) if first.get("lat") is not None and first.get("lng") is not None else None
        dest_ll = (
            float(last["lat"]),
            float(last["lng"]),
        ) if last.get("lat") is not None and last.get("lng") is not None else None
    if origin_ll is None and o.get("lat") is not None:
        origin_ll = (float(o["lat"]), float(o["lng"]))
    if dest_ll is None and d.get("lat") is not None:
        dest_ll = (float(d["lat"]), float(d["lng"]))

    ordered_stops = order_along_corridor(
        selected_stops,
        origin=origin_ll,
        destination=dest_ll,
        route_coords=coords if coords else None,
    )
    spatial["selected_stops"] = ordered_stops
    spatial["routing_policy"] = "along_corridor_minimize_backtrack"
    # Prefer last overnight along corridor as preferred overnight for via routing
    for s in reversed(ordered_stops):
        if s.get("kind") == "overnight" and s.get("lat") is not None:
            spatial["preferred_overnight"] = {
                "id": s.get("id"),
                "name": s.get("name"),
                "lat": s.get("lat"),
                "lng": s.get("lng"),
                "source": "itinerary_select",
            }
            break

    log = list(trip.get("replan_log") or [])
    log.append(
        {
            "op": "select_itinerary_items",
            "selected_count": sum(1 for v in sel_map.values() if v),
            "stops": len(ordered_stops),
            "drive_legs": len(all_legs),
            "routing_policy": "along_corridor_minimize_backtrack",
            "source": "web_ui",
        }
    )
    trip["day_plans"] = day_plans
    trip["spatial_hints"] = spatial
    trip["replan_log"] = log
    trip["needs_replan"] = True
    trip["selection_summary"] = {
        "selected_count": sum(1 for v in sel_map.values() if v),
        "stops": ordered_stops,
        "notes": schedule_notes,
        "drive_legs": all_legs,
    }

    conf = (
        f"已按顺路顺序更新时间表（{len(ordered_stops)} 个停车点"
        f"{f'，约 {len(all_legs)} 段车程' if all_legs else ''}），尽量避免折返。"
        if lang == "zh"
        else (
            f"Updated schedule in along-corridor order ({len(ordered_stops)} stops"
            f"{f', {len(all_legs)} drive legs' if all_legs else ''}); minimize backtracking."
        )
    )
    return {
        "ok": True,
        "kind": "select_itinerary_items",
        "confirmation": conf,
        "trip": trip,
        "day_plans": day_plans,
        "selected_stops": ordered_stops,
        "drive_legs": all_legs,
        "replan_log": log,
    }


def _same_geo(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    if not a or not b:
        return False
    if a.get("lat") is None or b.get("lat") is None:
        return False
    return abs(float(a["lat"]) - float(b["lat"])) < 1e-4 and abs(
        float(a["lng"]) - float(b["lng"])
    ) < 1e-4


def _collect_day_planned_stops(
    day: dict[str, Any],
    *,
    start_from: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Ordered geo waypoints for one day (for whole-trip Google batching)."""
    from rv_tools.drive_legs import order_stops_minimize_backtrack

    attrs = [dict(a) for a in (day.get("attractions") or []) if a.get("selected")]
    events = [dict(e) for e in (day.get("events") or []) if e.get("selected")]
    from rv_tools.day_select import first_selected

    lunch = first_selected((day.get("meals") or {}).get("lunch"))
    dinner = first_selected((day.get("meals") or {}).get("dinner"))
    overnight = first_selected(day.get("overnight"))

    corridor = day.get("corridor") or {}
    start_pt = corridor.get("from") or {"lat": day.get("lat"), "lng": day.get("lng")}
    end_pt = corridor.get("to")
    if overnight and overnight[0].get("lat") is not None:
        end_pt = overnight[0]
    elif not end_pt:
        end_pt = start_pt

    sight_pool: list[dict[str, Any]] = []
    for a in attrs:
        sight_pool.append({**a, "_sched_kind": "attraction"})
    for e in events:
        sight_pool.append({**e, "_sched_kind": "event"})
    ordered_sights = order_stops_minimize_backtrack(
        sight_pool,
        start=start_pt if start_pt.get("lat") is not None else None,
        end=end_pt if isinstance(end_pt, dict) and end_pt.get("lat") is not None else None,
    )

    planned: list[dict[str, Any]] = []
    if start_from and start_from.get("lat") is not None and start_from.get("lng") is not None:
        planned.append(dict(start_from))
    mid = max(1, (len(ordered_sights) + 1) // 2) if ordered_sights else 0
    for i, s in enumerate(ordered_sights):
        if i == mid and lunch and lunch[0].get("lat") is not None:
            planned.append(lunch[0])
        if s.get("lat") is not None and s.get("lng") is not None:
            planned.append(s)
    if lunch and lunch[0].get("lat") is not None and all(
        (x.get("id"), x.get("name")) != (lunch[0].get("id"), lunch[0].get("name"))
        for x in planned
    ):
        planned.append(lunch[0])
    if dinner and dinner[0].get("lat") is not None:
        planned.append(dinner[0])
    if overnight and overnight[0].get("lat") is not None:
        planned.append(overnight[0])
    return planned


def _item_key(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("name") or "")


def _mark_list(
    rows: list[dict[str, Any]] | None,
    day_index: int,
    kind: str,
    sel_map: dict[tuple[int, str, str], bool],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, raw in enumerate(rows or []):
        item = dict(raw)
        key = _item_key(item) or f"{kind}_{day_index}_{i}"
        if "id" not in item or not item.get("id"):
            item["id"] = key
        if (day_index, kind, key) in sel_map:
            item["selected"] = sel_map[(day_index, kind, key)]
        elif (day_index, kind, str(item.get("name") or "")) in sel_map:
            item["selected"] = sel_map[(day_index, kind, str(item.get("name") or ""))]
        else:
            item.setdefault("selected", False)
        out.append(item)
    return out


def _selection_anchors(day: dict[str, Any]) -> list[dict[str, Any]]:
    anchors: list[dict[str, Any]] = []
    for a in day.get("attractions") or []:
        if a.get("selected") and a.get("lat") is not None:
            anchors.append(a)
    for e in day.get("events") or []:
        if e.get("selected") and e.get("lat") is not None:
            anchors.append(e)
    return anchors


def _refresh_meal_list(
    pool: list[dict[str, Any]],
    anchors: list[dict[str, Any]],
    day_index: int,
    kind: str,
    sel_map: dict[tuple[int, str, str], bool],
    *,
    lang: str,
    places_fn: ToolRunner | None,
    place_label: str,
    day_lat: float | None,
    day_lng: float | None,
) -> list[dict[str, Any]]:
    candidates = [dict(c) for c in pool]
    # Optional live top-up near selected sights
    if places_fn and anchors:
        lat = float(anchors[0]["lat"])
        lng = float(anchors[0]["lng"])
        q = (
            f"restaurants near {anchors[0].get('name') or place_label}"
            if lang == "en"
            else f"{anchors[0].get('name') or place_label} 附近餐厅"
        )
        try:
            out = places_fn(
                "places_search",
                {
                    "text_query": q,
                    "lat": lat,
                    "lng": lng,
                    "radius_m": 5000,
                    "max_results": 4,
                    "language": "zh" if lang == "zh" else "en",
                },
            )
            for i, p in enumerate((out.get("answers") or {}).get("places") or []):
                candidates.append(
                    {
                        "id": p.get("id") or f"{kind}_live_{day_index}_{i}",
                        "name": p.get("name"),
                        "address": p.get("address"),
                        "lat": p.get("lat"),
                        "lng": p.get("lng"),
                        "rating": p.get("rating"),
                        "website": p.get("website"),
                        "description": p.get("description"),
                        "parking": p.get("parking"),
                        "maps_uri": p.get("maps_uri"),
                        "provider": "google_places",
                        "kind": kind,
                        "day_index": day_index,
                    }
                )
        except Exception:  # noqa: BLE001
            pass

    # Deduplicate by name
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for c in candidates:
        nm = str(c.get("name") or "").lower()
        if not nm or nm in seen:
            continue
        seen.add(nm)
        uniq.append(c)

    ranked = rank_by_proximity(
        uniq,
        anchors,
        max_km=_MEAL_MAX_KM,
        limit=4,
        lang=lang,
    )
    if not ranked and pool:
        ranked = [dict(c) for c in pool[:4]]
    if not ranked:
        # Always keep lunch/dinner choices visible in the dialog
        place = place_label or ("today" if lang == "en" else "今日停靠点")
        if lang == "zh":
            ranked = [
                {
                    "id": f"{kind}_fallback_{day_index}_0",
                    "name": f"{place}附近{'午餐' if kind == 'lunch' else '晚餐'}餐馆 A",
                    "description": "备选餐馆（将按勾选景点距离刷新）",
                    "kind": kind,
                    "day_index": day_index,
                },
                {
                    "id": f"{kind}_fallback_{day_index}_1",
                    "name": f"{place}附近{'午餐' if kind == 'lunch' else '晚餐'}餐馆 B",
                    "description": "备选餐馆",
                    "kind": kind,
                    "day_index": day_index,
                },
            ]
        else:
            ranked = [
                {
                    "id": f"{kind}_fallback_{day_index}_0",
                    "name": f"Nearby {kind} restaurant A near {place}",
                    "description": "Fallback option; refreshed by selected sights.",
                    "kind": kind,
                    "day_index": day_index,
                },
                {
                    "id": f"{kind}_fallback_{day_index}_1",
                    "name": f"Nearby {kind} restaurant B near {place}",
                    "description": "Fallback option.",
                    "kind": kind,
                    "day_index": day_index,
                },
            ]
    # Re-apply selection; keep user checks even if too_far (warn only)
    out: list[dict[str, Any]] = []
    for i, raw in enumerate(ranked):
        item = dict(raw)
        key = _item_key(item) or f"{kind}_{day_index}_{i}"
        item["id"] = key
        item["kind"] = kind
        item["day_index"] = day_index
        selected = False
        if (day_index, kind, key) in sel_map:
            selected = sel_map[(day_index, kind, key)]
        elif (day_index, kind, str(item.get("name") or "")) in sel_map:
            selected = sel_map[(day_index, kind, str(item.get("name") or ""))]
        item["selected"] = selected
        out.append(item)

    # Ensure any explicitly selected meal from pool stays in the list (not dropped by proximity limit)
    have = {str(x.get("id") or x.get("name") or "").lower() for x in out}
    for c in uniq:
        key = _item_key(c) or ""
        name = str(c.get("name") or "")
        want = False
        if key and (day_index, kind, key) in sel_map and sel_map[(day_index, kind, key)]:
            want = True
        elif name and (day_index, kind, name) in sel_map and sel_map[(day_index, kind, name)]:
            want = True
        if not want:
            continue
        token = (key or name).lower()
        if token in have:
            continue
        item = dict(c)
        item["id"] = key or f"{kind}_{day_index}_{len(out)}"
        item["kind"] = kind
        item["day_index"] = day_index
        item["selected"] = True
        out.insert(0, item)
        have.add(token)
    return out


def _merge_landmark_restaurants(
    attractions: list[dict[str, Any]],
    pool: dict[str, Any],
    day_index: int,
    sel_map: dict[tuple[int, str, str], bool],
    *,
    lang: str,
) -> list[dict[str, Any]]:
    """Famous restaurants can appear as attractions (landmark_restaurant)."""
    existing = {str(a.get("name") or "").lower() for a in attractions}
    out = list(attractions)
    for meal_kind in ("lunch", "dinner"):
        for r in pool.get(meal_kind) or []:
            if not r.get("landmark_restaurant") and not r.get("as_attraction"):
                continue
            nm = str(r.get("name") or "")
            if nm.lower() in existing:
                continue
            item = dict(r)
            item["id"] = item.get("id") or f"attraction_food_{day_index}_{len(out)}"
            item["kind"] = "attraction"
            item["category"] = item.get("category") or "landmark_restaurant"
            item["day_index"] = day_index
            if lang == "zh":
                item["description"] = (
                    (item.get("description") or "")
                    + (" · 著名餐馆（可当景点）" if "著名餐馆" not in str(item.get("description") or "") else "")
                ).strip(" ·")
            else:
                item["description"] = (
                    (item.get("description") or "")
                    + (
                        " · Famous restaurant (also listed as a sight)"
                        if "Famous restaurant" not in str(item.get("description") or "")
                        else ""
                    )
                ).strip(" ·")
            key = _item_key(item)
            if (day_index, "attraction", key) in sel_map:
                item["selected"] = sel_map[(day_index, "attraction", key)]
            else:
                item.setdefault("selected", False)
            out.append(item)
            existing.add(nm.lower())
    return out


def _build_day_schedule(
    day: dict[str, Any],
    *,
    lang: str,
    start_from: dict[str, Any] | None = None,
    wake_h: float = 9.0,
    sleep_h: float | None = None,
    transport: str = "rv",
    allow_google: bool = True,
    rests_map: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Propose time blocks with per-stop dwell windows (HH:MM–HH:MM).

    start_from: previous day's overnight (or other geo) so morning drive is scheduled.
    wake_h: habitual wake time (fractional hours) — day timeline starts here.
    transport: rv|car|bicycle|… — used for Google Routes / offline speed model.
    rests_map: from prepare_route_chain over the WHOLE trip (preferred); if None,
      falls back to a local chain prepare (avoid — prefer trip-level batch).
    """
    from rv_tools.day_select import first_selected
    from rv_tools.drive_legs import (
        REST_DURATION_MIN,
        order_stops_minimize_backtrack,
        pair_drive,
        prepare_route_chain,
        rests_between_stops,
    )
    from rv_tools.dwell import apply_dwell_fields, meal_duration_hours

    LUNCH_PREF_START = 12.0
    DINNER_PREF_START = 18.5
    MAX_SLIDE_H = 2.0
    DAY_START = max(5.0, min(11.0, float(wake_h)))

    di = int(day.get("day_index") or 0)
    attrs = [
        apply_dwell_fields(dict(a), kind="attraction", lang=lang)
        for a in (day.get("attractions") or [])
        if a.get("selected")
    ]
    events = [
        apply_dwell_fields(dict(e), kind="event", lang=lang)
        for e in (day.get("events") or [])
        if e.get("selected")
    ]
    # One meal / overnight stop per day even if UI somehow multi-checked
    lunch = [
        apply_dwell_fields(dict(m), kind="lunch", lang=lang)
        for m in first_selected((day.get("meals") or {}).get("lunch"))
    ]
    dinner = [
        apply_dwell_fields(dict(m), kind="dinner", lang=lang)
        for m in first_selected((day.get("meals") or {}).get("dinner"))
    ]
    overnight = first_selected(day.get("overnight"))

    lunch_dur = meal_duration_hours(lunch[0] if lunch else {"kind": "lunch"})
    dinner_dur = meal_duration_hours(dinner[0] if dinner else {"kind": "dinner"})

    corridor = day.get("corridor") or {}
    start_pt = corridor.get("from") or {
        "lat": day.get("lat"),
        "lng": day.get("lng"),
    }
    end_pt = corridor.get("to")
    if overnight and overnight[0].get("lat") is not None:
        end_pt = overnight[0]
    elif not end_pt:
        end_pt = start_pt

    sight_pool: list[dict[str, Any]] = []
    for a in attrs:
        sight_pool.append({**a, "_sched_kind": "attraction"})
    for e in events:
        sight_pool.append({**e, "_sched_kind": "event"})
    ordered_sights = order_stops_minimize_backtrack(
        sight_pool,
        start=start_pt if start_pt.get("lat") is not None else None,
        end=end_pt if isinstance(end_pt, dict) and end_pt.get("lat") is not None else None,
    )
    geo_ids = {id(x) for x in ordered_sights}
    for s in sight_pool:
        if id(s) not in geo_ids and s.get("lat") is None:
            ordered_sights.append(s)

    # Corridor order (already minimized backtrack). Meals inserted by clock later.
    corridor_sights = list(ordered_sights)

    planned_chain: list[dict[str, Any]] = []
    if start_from and start_from.get("lat") is not None and start_from.get("lng") is not None:
        planned_chain.append(dict(start_from))
    mid = max(1, (len(corridor_sights) + 1) // 2) if corridor_sights else 0
    for i, s in enumerate(corridor_sights):
        if i == mid and lunch and lunch[0].get("lat") is not None:
            planned_chain.append(lunch[0])
        if s.get("lat") is not None and s.get("lng") is not None:
            planned_chain.append(s)
    if lunch and lunch[0].get("lat") is not None and all(
        id(x) != id(lunch[0]) for x in planned_chain
    ):
        planned_chain.append(lunch[0])
    if dinner and dinner[0].get("lat") is not None:
        planned_chain.append(dinner[0])
    if overnight and overnight[0].get("lat") is not None:
        planned_chain.append(overnight[0])
    if rests_map is None:
        _, rests_map = prepare_route_chain(
            planned_chain,
            lang=lang,
            transport=transport,
            allow_google=allow_google,
        )

    cursor_h = DAY_START
    blocks: list[dict[str, Any]] = []
    stops: list[dict[str, Any]] = []
    last_stop: dict[str, Any] | None = None

    # Seed from previous overnight so day-2+ includes camp → first sight drive
    if start_from and start_from.get("lat") is not None and start_from.get("lng") is not None:
        last_stop = {
            "day_index": int(start_from.get("day_index") or max(0, di - 1)),
            "kind": str(start_from.get("kind") or "overnight"),
            "id": start_from.get("id"),
            "name": start_from.get("name"),
            "lat": start_from.get("lat"),
            "lng": start_from.get("lng"),
            "depart_by": _fmt_time(DAY_START),
        }
        stops.append(last_stop)
        blocks.append(
            {
                "kind": "depart",
                "label": (
                    f"出发 · 离开 {start_from.get('name') or '营地'}"
                    if lang == "zh"
                    else f"Depart · leave {start_from.get('name') or 'camp'}"
                ),
                "start": _fmt_time(DAY_START),
                "end": _fmt_time(DAY_START),
                "duration_min": 0,
            }
        )

    def _estimate_drive_h(item: dict[str, Any], kind: str) -> float:
        if (
            not last_stop
            or item.get("lat") is None
            or item.get("lng") is None
            or last_stop.get("lat") is None
        ):
            return 0.0
        dest = {**item, "kind": kind}
        rests = rests_between_stops(last_stop, dest, rests_map)
        chain = [last_stop, *rests, dest]
        total = 0.0
        for i in range(len(chain) - 1):
            leg = pair_drive(
                chain[i],
                chain[i + 1],
                lang=lang,
                transport=transport,
                allow_google=allow_google,
            )
            if leg and leg.get("duration_min"):
                total += float(leg["duration_min"]) / 60.0
        total += len(rests) * (REST_DURATION_MIN / 60.0)
        return total

    def _resolve_meal_start(preferred: float, arrive_h: float) -> tuple[float, float]:
        earliest = preferred - MAX_SLIDE_H
        latest = preferred + MAX_SLIDE_H
        if arrive_h <= preferred:
            start = preferred
        else:
            start = min(arrive_h, latest)
        start = max(start, earliest)
        return start, abs(start - preferred)

    def _add_wait(label: str, until_h: float) -> None:
        nonlocal cursor_h
        if until_h <= cursor_h + 0.08:
            return
        blocks.append(
            {
                "kind": "buffer",
                "label": label,
                "start": _fmt_time(cursor_h),
                "end": _fmt_time(until_h),
                "duration_min": max(1, int(round((until_h - cursor_h) * 60))),
            }
        )
        cursor_h = until_h

    def _drive_to(item: dict[str, Any], kind: str, *, arrive_by: float | None = None) -> None:
        """Insert drive from last stop; rest only after continuous ~100 km driving."""
        nonlocal cursor_h, last_stop
        if not last_stop:
            return
        dest = {**item, "kind": kind}
        rests = rests_between_stops(last_stop, dest, rests_map)
        chain = [last_stop, *rests, dest]
        drove = False
        for i in range(len(chain) - 1):
            a, b = chain[i], chain[i + 1]
            leg = pair_drive(
                a,
                b,
                lang=lang,
                transport=transport,
                allow_google=allow_google,
            )
            if not leg or not leg.get("duration_min"):
                continue
            drive_h = float(leg["duration_min"]) / 60.0
            if drive_h <= 0:
                continue
            drove = True
            drive_start = cursor_h
            blocks.append(
                {
                    "kind": "drive",
                    "label": leg["label"],
                    "start": _fmt_time(drive_start),
                    "end": _fmt_time(drive_start + drive_h),
                    "distance_km": leg.get("distance_km"),
                    "duration_min": leg.get("duration_min"),
                }
            )
            cursor_h = drive_start + drive_h + 0.05
            if i < len(rests):
                rest = rests[i]
                rest_h = REST_DURATION_MIN / 60.0
                rest_start = cursor_h
                rest_end = rest_start + rest_h
                blocks.append(
                    {
                        "kind": "rest",
                        "id": rest.get("id"),
                        "name": rest.get("name"),
                        "label": (
                            f"休息 · {rest.get('name')}（连续驾驶满约 100 km）"
                            if lang == "zh"
                            else f"Rest · {rest.get('name')} (after ~100 km continuous driving)"
                        ),
                        "start": _fmt_time(rest_start),
                        "end": _fmt_time(rest_end),
                        "duration_min": REST_DURATION_MIN,
                        "dwell_min": REST_DURATION_MIN,
                        "category": "rest_stop",
                    }
                )
                stops.append(
                    {
                        "day_index": di,
                        "kind": "rest",
                        "id": rest.get("id"),
                        "name": rest.get("name"),
                        "lat": rest.get("lat"),
                        "lng": rest.get("lng"),
                        "arrive_by": _fmt_time(rest_start),
                        "depart_by": _fmt_time(rest_end),
                        "dwell_min": REST_DURATION_MIN,
                    }
                )
                cursor_h = rest_end + 0.02
        if not drove:
            return
        if arrive_by is not None and arrive_by > cursor_h + 0.08:
            _add_wait(
                "现场自由活动 / 等候" if lang == "zh" else "On-site free time / wait",
                arrive_by,
            )
    def _place_sight(
        item: dict[str, Any],
        kind: str,
        label_prefix: str,
        *,
        hard_end: float | None = None,
    ) -> None:
        nonlocal cursor_h, last_stop
        dwell_h = float(item.get("dwell_hours") or (float(item.get("dwell_min") or 90) / 60.0))
        dwell_h = max(0.5, dwell_h)
        pref_s = item.get("preferred_start_h")
        if kind == "event" and pref_s is not None:
            target = float(pref_s)
            drive_h = _estimate_drive_h(item, kind)
            # Drive to arrive near event start (not hours early with a silent wait)
            _drive_to(item, kind, arrive_by=target if drive_h > 0 else None)
            if cursor_h < target:
                _add_wait(
                    "等候活动开始" if lang == "zh" else "Wait for event start",
                    target,
                )
            start = cursor_h
            end = start + dwell_h
            if item.get("preferred_end_h") is not None:
                end = max(start + 0.5, min(float(item["preferred_end_h"]), start + 3.5))
        else:
            _drive_to(item, kind)
            start = cursor_h
            end = start + dwell_h
        if hard_end is not None and end > hard_end:
            end = max(start + 0.75, hard_end)
        duration_min = max(1, int(round((end - start) * 60)))
        blocks.append(
            {
                "kind": kind,
                "id": item.get("id"),
                "name": item.get("name"),
                "start": _fmt_time(start),
                "end": _fmt_time(end),
                "label": f"{label_prefix}{item.get('name')}",
                "duration_min": duration_min,
                "dwell_min": duration_min,
                "dwell_note": item.get("dwell_note"),
                "category": item.get("category"),
            }
        )
        if item.get("lat") is not None and item.get("lng") is not None:
            stop = {
                "day_index": di,
                "kind": kind,
                "id": item.get("id"),
                "name": item.get("name"),
                "lat": item.get("lat"),
                "lng": item.get("lng"),
                "arrive_by": _fmt_time(start),
                "depart_by": _fmt_time(end),
                "dwell_min": duration_min,
            }
            stops.append(stop)
            last_stop = stop
        cursor_h = end + 0.1

    def _place_meal(
        item: dict[str, Any],
        kind: str,
        preferred_start: float,
        duration: float,
        label_prefix: str,
    ) -> dict[str, Any]:
        nonlocal cursor_h, last_stop
        if last_stop is not None and item.get("lat") is not None:
            _drive_to(item, kind)
        arrive = cursor_h
        start, slid = _resolve_meal_start(preferred_start, arrive)
        end = start + duration
        if cursor_h < start:
            _add_wait(
                "现场休整 / 等候开餐" if lang == "zh" else "On-site rest / wait for meal",
                start,
            )
        duration_min = max(1, int(round(duration * 60)))
        meta = {
            "kind": kind,
            "id": item.get("id"),
            "name": item.get("name"),
            "start": _fmt_time(start),
            "end": _fmt_time(end),
            "label": f"{label_prefix}{item.get('name')}",
            "preferred_start": _fmt_time(preferred_start),
            "preferred_end": _fmt_time(preferred_start + duration),
            "slid_hours": round(slid, 2),
            "flexible_window": True,
            "duration_min": duration_min,
            "dwell_min": duration_min,
            "dwell_note": item.get("dwell_note")
            or (f"用餐约 {duration:.1f} 小时" if lang == "zh" else f"Meal ~{duration:.1f} h"),
        }
        blocks.append(meta)
        if item.get("lat") is not None and item.get("lng") is not None:
            stop = {
                "day_index": di,
                "kind": kind,
                "id": item.get("id"),
                "name": item.get("name"),
                "lat": item.get("lat"),
                "lng": item.get("lng"),
                "arrive_by": _fmt_time(start),
                "depart_by": _fmt_time(end),
                "dwell_min": duration_min,
            }
            stops.append(stop)
            last_stop = stop
        cursor_h = end + 0.1
        return meta

    def _should_break_for_meal(preferred: float, next_item: dict[str, Any], kind: str) -> bool:
        """Insert meal when the next sight would land in / past the meal window."""
        drive_est = _estimate_drive_h(next_item, kind)
        arrive = cursor_h + drive_est
        dwell_h = float(
            next_item.get("dwell_hours")
            or (float(next_item.get("dwell_min") or 90) / 60.0)
        )
        dwell_h = max(0.5, dwell_h)
        # Already into the meal window, or this visit would overrun the ideal slot
        if arrive >= preferred - 0.35:
            return True
        if arrive + dwell_h >= preferred + 0.75 and cursor_h >= preferred - MAX_SLIDE_H:
            return True
        return False

    lunch_meta: dict[str, Any] | None = None
    dinner_meta: dict[str, Any] | None = None
    soft_end = float(sleep_h) if sleep_h is not None else 22.5

    try:
        from rv_tools.plan_log import plog

        plog(
            "schedule day %s | wake=%.2f sleep=%s | sights=%s | lunch=%s dinner=%s ov=%s",
            di,
            DAY_START,
            sleep_h,
            [s.get("name") for s in corridor_sights],
            lunch[0].get("name") if lunch else None,
            dinner[0].get("name") if dinner else None,
            overnight[0].get("name") if overnight else None,
        )
    except Exception:  # noqa: BLE001
        pass

    # Corridor-first: walk sights in drive order, give each full dwell, slide meals in
    for item in corridor_sights[:8]:
        kind = str(item.get("_sched_kind") or "attraction")
        if lunch and lunch_meta is None and _should_break_for_meal(
            LUNCH_PREF_START, item, kind
        ):
            lunch_meta = _place_meal(
                lunch[0],
                "lunch",
                LUNCH_PREF_START,
                lunch_dur,
                "午餐 · " if lang == "zh" else "Lunch · ",
            )
        if dinner and dinner_meta is None and (
            lunch_meta is not None or not lunch
        ) and _should_break_for_meal(DINNER_PREF_START, item, kind):
            dinner_meta = _place_meal(
                dinner[0],
                "dinner",
                DINNER_PREF_START,
                dinner_dur,
                "晚餐 · " if lang == "zh" else "Dinner · ",
            )
        # Stop packing new sights if we'd blow past bedtime before overnight
        if cursor_h >= soft_end - 1.25:
            break
        prefix = (
            ("景点 · " if kind == "attraction" else "活动 · ")
            if lang == "zh"
            else ("Sight · " if kind == "attraction" else "Event · ")
        )
        # No hard_end: visit duration drives the timeline (meals slide around it)
        _place_sight(item, kind, prefix, hard_end=None)

    if lunch and lunch_meta is None:
        lunch_meta = _place_meal(
            lunch[0],
            "lunch",
            LUNCH_PREF_START,
            lunch_dur,
            "午餐 · " if lang == "zh" else "Lunch · ",
        )
    if dinner and dinner_meta is None:
        dinner_meta = _place_meal(
            dinner[0],
            "dinner",
            DINNER_PREF_START,
            dinner_dur,
            "晚餐 · " if lang == "zh" else "Dinner · ",
        )
    if overnight:
        ov = apply_dwell_fields(dict(overnight[0]), kind="overnight", lang=lang)
        _place_sight(ov, "overnight", "过夜 · " if lang == "zh" else "Overnight · ")
        if sleep_h is not None and cursor_h < float(sleep_h) - 0.05:
            _add_wait(
                "营地休整 / 准备入睡" if lang == "zh" else "Camp settle / wind down",
                float(sleep_h),
            )
    def _meal_note(meta: dict[str, Any] | None, pref_s: float, dur: float, zh_name: str, en_name: str) -> str:
        if not meta:
            return ""
        pref_e = pref_s + dur
        slid = float(meta.get("slid_hours") or 0)
        if slid < 0.05:
            return (
                f"{zh_name} {meta['start']}–{meta['end']}（理想 {_fmt_time(pref_s)}–{_fmt_time(pref_e)}，约 {dur:.1f}h）"
                if lang == "zh"
                else f"{en_name} {meta['start']}–{meta['end']} (ideal {_fmt_time(pref_s)}–{_fmt_time(pref_e)}, ~{dur:.1f}h)"
            )
        return (
            f"{zh_name} {meta['start']}–{meta['end']}（理想 {_fmt_time(pref_s)}–{_fmt_time(pref_e)}，已浮动 {slid:.1f}h）"
            if lang == "zh"
            else f"{en_name} {meta['start']}–{meta['end']} (ideal {_fmt_time(pref_s)}–{_fmt_time(pref_e)}, slid {slid:.1f}h)"
        )

    notes = [
        n
        for n in (
            _meal_note(lunch_meta, LUNCH_PREF_START, lunch_dur, "午饭", "lunch"),
            _meal_note(dinner_meta, DINNER_PREF_START, dinner_dur, "晚饭", "dinner"),
        )
        if n
    ]
    meal_note = "；".join(notes) if notes else (
        "午饭/晚饭各约 1–1.5 小时（理想 12:00 与 18:30 开餐，必要时可浮动≤2h）"
        if lang == "zh"
        else "meals ~1–1.5 h each (ideal 12:00 / 18:30, may slide ≤2h)"
    )
    summary = (
        f"第{di}天：沿途按游玩时长排程 · 已选 {len(attrs)} 景点 / {len(events)} 活动；{meal_note}"
        if lang == "zh"
        else f"Day {di}: corridor packed by visit duration · {len(attrs)} sights / {len(events)} events; {meal_note}"
    )
    return (
        {
            "blocks": blocks,
            "summary": summary,
            "end_of_day": _fmt_time(cursor_h),
            "meal_windows": {
                "lunch": {
                    "preferred_start": "12:00",
                    "preferred_end": _fmt_time(LUNCH_PREF_START + lunch_dur),
                    "duration_hours": lunch_dur,
                    "max_slide_hours": MAX_SLIDE_H,
                    "actual_start": lunch_meta["start"] if lunch_meta else None,
                    "actual_end": lunch_meta["end"] if lunch_meta else None,
                    "slid_hours": lunch_meta.get("slid_hours") if lunch_meta else None,
                },
                "dinner": {
                    "preferred_start": "18:30",
                    "preferred_end": _fmt_time(DINNER_PREF_START + dinner_dur),
                    "duration_hours": dinner_dur,
                    "max_slide_hours": MAX_SLIDE_H,
                    "actual_start": dinner_meta["start"] if dinner_meta else None,
                    "actual_end": dinner_meta["end"] if dinner_meta else None,
                    "slid_hours": dinner_meta.get("slid_hours") if dinner_meta else None,
                },
            },
            "routing_policy": "along_corridor_minimize_backtrack",
        },
        stops,
    )


def _parse_hhmm(text: str) -> float:
    """Parse 'HH:MM' to fractional hours."""
    try:
        hh, mm = str(text).split(":")
        return int(hh) + int(mm) / 60.0
    except (TypeError, ValueError):
        return 0.0


def _fmt_time(hours: float) -> str:
    h = int(hours) % 24
    m = int(round((hours - int(hours)) * 60)) % 60
    return f"{h:02d}:{m:02d}"
