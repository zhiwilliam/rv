"""Per-day selection policy: 1 lunch, 1 dinner, 1 overnight; attractions if time fits."""

from __future__ import annotations

from typing import Any

from rv_tools.traveler_profile import clock_to_hours, normalize_profile


def _clear_selected(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in items or []:
        it = dict(raw)
        it["selected"] = False
        out.append(it)
    return out


def _pick_one(
    items: list[dict[str, Any]] | None,
    *,
    reason: str,
) -> list[dict[str, Any]]:
    """Keep list order; select exactly the first item (caller should sort first)."""
    out = _clear_selected(items)
    if out:
        out[0]["selected"] = True
        out[0]["recommended"] = True
        out[0]["recommend_reason"] = reason
    return out


def day_attraction_time_budget_h(
    profile: dict[str, Any] | None,
    *,
    drive_hours: float | None = None,
) -> float:
    """Hours available for attractions/events after meals, overnight settle, and driving."""
    p = normalize_profile(profile)
    wake = clock_to_hours(p.get("wake_time"), 9.0) or 9.0
    sleep = clock_to_hours(p.get("sleep_time"), 22.5) or 22.5
    if sleep <= wake + 0.5:
        sleep = wake + 13.0
    usable = sleep - wake
    usable -= 1.25  # lunch
    usable -= 1.25  # dinner
    usable -= 0.5  # arrive overnight / settle
    drive = float(drive_hours) if drive_hours is not None else 2.0
    usable -= max(0.5, min(drive, 6.0))
    return max(1.0, round(usable, 2))


def auto_select_attractions_within_budget(
    items: list[dict[str, Any]] | None,
    interests: list[str] | None,
    *,
    budget_h: float,
    min_score: float = 1.0,
) -> list[dict[str, Any]]:
    """Pick sights in corridor list order while total dwell fits the day's budget.

    Caller should already order ``items`` along the day's drive corridor.
    Interest scores gate weak matches; they do not reshuffle route order.
    """
    from rv_tools.interests import score_attraction_for_interests

    ranked: list[dict[str, Any]] = []
    for raw in items or []:
        it = dict(raw)
        it["interest_score"] = float(score_attraction_for_interests(it, interests))
        it["selected"] = False
        it["recommended"] = False
        ranked.append(it)

    used = 0.0
    picked = 0
    for r in ranked:
        dwell_h = float(r.get("dwell_hours") or 0)
        if dwell_h <= 0:
            dwell_h = float(r.get("dwell_min") or 90) / 60.0
        dwell_h = max(0.75, min(dwell_h, 5.0))
        score = float(r.get("interest_score") or 0)
        # Always allow at least one stop if budget allows; later ones need interest match
        if picked == 0:
            ok = used + dwell_h <= budget_h + 0.35
        else:
            ok = score >= min_score and used + dwell_h <= budget_h
        if ok:
            r["selected"] = True
            r["recommended"] = True
            r["recommend_reason"] = "corridor_dwell_budget"
            used += dwell_h
            picked += 1
        else:
            r["selected"] = False
    return ranked


def apply_day_selection_policy(
    *,
    attractions: list[dict[str, Any]] | None,
    events: list[dict[str, Any]] | None,
    meals: dict[str, Any] | None,
    overnight: list[dict[str, Any]] | None,
    profile: dict[str, Any] | None,
    interests: list[str] | None = None,
    drive_hours: float | None = None,
) -> dict[str, Any]:
    """Enforce: ≤1 lunch, ≤1 dinner, ≤1 overnight; attractions only if time remains."""
    from rv_tools.food_prefs import score_meal_for_food

    p = normalize_profile(profile)
    food_prefs = list(p.get("food_preferences") or [])
    meals = dict(meals or {})
    lunch = list(meals.get("lunch") or [])
    dinner = list(meals.get("dinner") or [])

    def _meal_key(m: dict[str, Any]) -> tuple:
        food_score = score_meal_for_food(m, food_prefs)
        return (
            -food_score,
            -float(m.get("rating") or 0),
            float(m.get("distance_km") or 999),
            str(m.get("name") or ""),
        )

    lunch_sorted = sorted(lunch, key=_meal_key)
    dinner_sorted = sorted(dinner, key=_meal_key)
    reason = "daily_lunch_food_pref" if food_prefs else "daily_lunch"
    dinner_reason = "daily_dinner_food_pref" if food_prefs else "daily_dinner"
    lunch_out = _pick_one(lunch_sorted, reason=reason)
    dinner_out = _pick_one(dinner_sorted, reason=dinner_reason)

    ov = list(overnight or [])
    ov_sorted = sorted(
        ov,
        key=lambda c: (
            -float(c.get("score") or 0),
            float(c.get("distance_km") or 999),
            str(c.get("name") or ""),
        ),
    )
    overnight_out = _pick_one(ov_sorted, reason="daily_overnight")

    budget = day_attraction_time_budget_h(profile, drive_hours=drive_hours)
    # Events compete for the same sightseeing budget; prefer timed events lightly
    ev_list = _clear_selected(events)
    for e in ev_list:
        e["selected"] = False
        e["recommended"] = False
    # Pick at most one high-relevance event if it fits a short slot
    if ev_list:
        ev_list[0]["selected"] = True
        ev_list[0]["recommended"] = True
        ev_list[0]["recommend_reason"] = "daily_event_slot"
        budget = max(1.0, budget - float(ev_list[0].get("dwell_hours") or 1.5))

    attrs = auto_select_attractions_within_budget(
        attractions,
        interests,
        budget_h=budget,
        min_score=1.0 if interests else 0.4,
    )

    return {
        "attractions": attrs,
        "events": ev_list,
        "meals": {"lunch": lunch_out, "dinner": dinner_out},
        "overnight": overnight_out,
        "selection_policy": {
            "lunch": 1,
            "dinner": 1,
            "overnight": 1,
            "food_preferences": food_prefs,
            "attraction_budget_h": budget,
            "attractions_selected": sum(1 for a in attrs if a.get("selected")),
        },
    }


def first_selected(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Schedule helper: keep only the first selected item (or empty)."""
    picked = [dict(x) for x in (items or []) if x.get("selected")]
    if not picked:
        return []
    only = dict(picked[0])
    only["selected"] = True
    return [only]
