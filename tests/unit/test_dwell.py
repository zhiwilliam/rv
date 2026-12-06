from __future__ import annotations

from rv_tools.dwell import (
    apply_dwell_fields,
    default_dwell_minutes,
    dwell_from_reviews,
    event_clock_window,
    meal_duration_hours,
)


def test_museum_gets_long_dwell():
    mins = default_dwell_minutes({"category": "museum", "name": "ROM"}, kind="attraction")
    assert mins >= 120
    item = apply_dwell_fields(
        {"name": "ROM", "category": "museum", "review_snippets": ["We spent about 2.5 hours here."]},
        kind="attraction",
        lang="zh",
    )
    assert item["dwell_min"] >= 120
    assert "逗留" in item["dwell_note"]


def test_event_not_all_day():
    item = apply_dwell_fields(
        {"name": "Harbour fest", "category": "festival", "start_time": "14:00", "end_time": "16:30"},
        kind="event",
        lang="zh",
    )
    assert item["start_time"] == "14:00"
    assert item["end_time"] == "16:30"
    assert item["dwell_hours"] <= 3.5
    assert "非整日" in item["dwell_note"]
    win = event_clock_window({"category": "parade"})
    assert win is not None
    assert win[1] - win[0] <= 3.5


def test_dwell_from_search_style_text():
    from rv_tools.dwell_research import dwell_from_text_blob, research_item_dwell

    assert dwell_from_text_blob("Most visitors spend about 2 hours at Casa Loma.") == 120
    assert dwell_from_text_blob("卡萨罗马游览大概需要 1.5 到 2 小时") in (90, 105, 120)
    # Thorough-visit signals take the high end / floor, not highlight rush
    assert dwell_from_text_blob("Allow 3-4 hours: the collection is enormous.") == 240
    assert dwell_from_text_blob("Plan for at least 4 hours or more.") >= 240
    assert dwell_from_text_blob("Visitors say 4+ hours for a full visit.") >= 240
    mixed = dwell_from_text_blob(
        "Highlights take 2 hours. | Average visit 2-3 hours. | Allow 3-4 hours for thorough visit."
    )
    assert mixed is not None and mixed >= 210

    item = research_item_dwell(
        {"name": "Casa Loma", "category": "historic"},
        kind="attraction",
        lang="zh",
        allow_web=False,
    )
    assert item["dwell_min"] >= 90
    assert item.get("dwell_source") in ("catalog", "provided", "web_search")
    assert "逗留" in (item.get("dwell_note") or "")

    rom = research_item_dwell(
        {
            "name": "皇家安大略博物馆",
            "category": "museum",
            "dwell_min": 150,
            "review_snippets": ["We spent about 2.5 hours."],
        },
        kind="attraction",
        lang="zh",
        allow_web=False,
    )
    assert rom["dwell_min"] >= 210
    assert rom.get("dwell_source") == "catalog"


def test_web_source_not_forced_to_museum_floor():
    from rv_tools.dwell import apply_dwell_fields

    item = apply_dwell_fields(
        {"name": "Small Gallery", "category": "museum", "dwell_min": 75, "dwell_source": "web_search"},
        kind="attraction",
        lang="en",
    )
    assert item["dwell_min"] == 75


def test_meal_duration_band():
    h = meal_duration_hours({"kind": "lunch"})
    assert 1.0 <= h <= 1.5
    assert dwell_from_reviews(["Plan for at least 2–3 hours with kids."]) is not None
