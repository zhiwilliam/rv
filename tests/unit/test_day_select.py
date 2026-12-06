"""Daily selection policy: one lunch/dinner/overnight; attractions if time fits."""

from __future__ import annotations

from rv_tools.day_select import (
    apply_day_selection_policy,
    day_attraction_time_budget_h,
    first_selected,
)


def test_one_meal_and_overnight():
    out = apply_day_selection_policy(
        attractions=[
            {"name": "Museum A", "category": "museum", "dwell_min": 150, "rating": 4.7},
            {"name": "Park B", "category": "park", "dwell_min": 90, "rating": 4.4},
            {"name": "Shop C", "category": "shopping", "dwell_min": 60, "rating": 4.0},
        ],
        events=[{"name": "Parade", "dwell_hours": 1.5}],
        meals={
            "lunch": [
                {"name": "Lunch A", "rating": 4.2},
                {"name": "Lunch B", "rating": 4.8},
            ],
            "dinner": [
                {"name": "Dinner A", "rating": 4.1},
                {"name": "Dinner B", "rating": 4.6},
            ],
        },
        overnight=[
            {"name": "Camp A", "score": 40},
            {"name": "Camp B", "score": 80},
        ],
        profile={"wake_time": "07:00", "sleep_time": "22:30", "interests": ["museum"]},
        interests=["museum"],
        drive_hours=3.0,
    )
    lunch_sel = [x for x in out["meals"]["lunch"] if x.get("selected")]
    dinner_sel = [x for x in out["meals"]["dinner"] if x.get("selected")]
    ov_sel = [x for x in out["overnight"] if x.get("selected")]
    assert len(lunch_sel) == 1 and lunch_sel[0]["name"] == "Lunch B"
    assert len(dinner_sel) == 1 and dinner_sel[0]["name"] == "Dinner B"
    assert len(ov_sel) == 1 and ov_sel[0]["name"] == "Camp B"
    attr_sel = [x for x in out["attractions"] if x.get("selected")]
    assert 1 <= len(attr_sel) <= 3
    assert out["attractions"][0]["name"] == "Museum A" or any(
        a["name"] == "Museum A" and a.get("selected") for a in out["attractions"]
    )


def test_first_selected_helper():
    assert first_selected([]) == []
    assert first_selected([{"name": "a"}, {"name": "b", "selected": True}])[0]["name"] == "b"


def test_budget_positive():
    assert day_attraction_time_budget_h({"wake_time": "07:00", "sleep_time": "22:00"}, drive_hours=2) >= 1.0
