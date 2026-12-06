"""Food cuisine preferences from chat + meal ranking."""

from __future__ import annotations

from rv_tools.day_select import apply_day_selection_policy
from rv_tools.food_prefs import parse_food_preferences, score_meal_for_food
from rv_tools.traveler_profile import (
    parse_profile_from_text,
    preference_update_summary,
    profile_summary,
)


def test_parse_japanese_chinese():
    ids = parse_food_preferences("这两天想吃日料，中餐")
    assert ids == ["japanese", "chinese"]


def test_chat_overwrites_food_memory():
    before = parse_profile_from_text("想吃韩料和意餐")
    assert before.get("food_preferences") == ["korean", "italian"]
    after = parse_profile_from_text("我这两天想吃日料，中餐", current=before)
    assert after.get("food_preferences") == ["japanese", "chinese"]
    assert "food" in (after.get("interests") or [])
    note = preference_update_summary(before, after, lang="zh")
    assert "餐饮" in note
    assert "日料" in note or "japanese" in note
    summary = profile_summary(after, lang="zh")
    assert "想吃" in summary


def test_meal_rank_prefers_matching_cuisine():
    out = apply_day_selection_policy(
        attractions=[],
        events=[],
        meals={
            "lunch": [
                {"name": "Steakhouse Grill", "rating": 4.9},
                {"name": "Sakura Sushi", "rating": 4.2, "cuisine": "japanese"},
                {"name": "Dragon Chinese Kitchen", "rating": 4.0},
            ],
            "dinner": [
                {"name": "Fancy Bistro", "rating": 4.8},
                {"name": "Tokyo Ramen House", "rating": 4.3},
            ],
        },
        overnight=[{"name": "Camp", "score": 50}],
        profile={"food_preferences": ["japanese", "chinese"], "wake_time": "07:00", "sleep_time": "22:30"},
        interests=["food"],
        drive_hours=2.0,
    )
    lunch_sel = [x for x in out["meals"]["lunch"] if x.get("selected")]
    dinner_sel = [x for x in out["meals"]["dinner"] if x.get("selected")]
    assert lunch_sel[0]["name"] == "Sakura Sushi"
    assert "Ramen" in dinner_sel[0]["name"] or "Tokyo" in dinner_sel[0]["name"]
    assert score_meal_for_food({"name": "Sakura Sushi"}, ["japanese"]) > score_meal_for_food(
        {"name": "Steakhouse"}, ["japanese"]
    )
