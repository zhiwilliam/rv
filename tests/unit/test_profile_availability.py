"""Traveler profile + availability filtering tests."""

from __future__ import annotations

from rv_tools.availability import (
    annotate_and_filter,
    booking_required,
    check_availability,
    filter_day_plan_availability,
)
from rv_tools.traveler_profile import (
    ask_prompt,
    is_complete,
    missing_fields,
    parse_profile_from_text,
    merge_profile,
    normalize_profile,
)


def test_local_resident_skips_entry_date():
    p = merge_profile(
        None,
        {
            "passport_identity": "加拿大公民",
            "trip_start_date": "2026-10-01",
            "is_local_resident": True,
            "wake_time": "07:00",
            "sleep_time": "22:30",
            "transport_modes": ["rv"],
            "primary_transport": "rv",
            "interests": ["museum", "nature"],
        },
    )
    assert is_complete(p)
    assert "entry_date" not in missing_fields(p)


def test_foreign_needs_entry_and_start():
    p = normalize_profile({"passport_identity": "中国护照"})
    assert "entry_date" in missing_fields(p)
    assert "trip_start_date" in missing_fields(p)
    assert "wake_time" in missing_fields(p)
    assert "transport_modes" in missing_fields(p)
    assert "interests" in missing_fields(p)
    assert ask_prompt(p, lang="zh")


def test_parse_profile_from_chat():
    p = parse_profile_from_text(
        "护照：美国公民；入境 2026-09-20；行程开始 2026-09-25；交通 RV和自行车；爱好 博物馆和游船；起床 7:00；睡觉 22:30"
    )
    assert p["traveler_status"] == "us_citizen"
    assert p["entry_date"] == "2026-09-20"
    assert p["trip_start_date"] == "2026-09-25"
    assert p["wake_time"] == "07:00"
    assert p["sleep_time"] == "22:30"
    assert "rv" in (p.get("transport_modes") or [])
    assert "bicycle" in (p.get("transport_modes") or [])
    assert p.get("primary_transport") == "rv"
    assert "museum" in (p.get("interests") or [])
    assert "water" in (p.get("interests") or [])
    assert is_complete(p)


def test_booking_required_policy():
    assert booking_required({"name": "Fort Henry", "category": "historic"}, kind="attraction")
    assert booking_required({"name": "Kingston Cruises", "category": "cruise"}, kind="attraction")
    assert booking_required({"name": "Rideau Camp", "category": "campground"}, kind="overnight")
    assert not booking_required(
        {"name": "River overlook", "category": "scenic", "description": "free viewpoint"},
        kind="attraction",
    )
    assert not booking_required({"name": "Cafe", "category": "restaurant"}, kind="lunch")


def test_filter_keeps_no_booking_and_available_bookable():
    day = "2026-10-01"
    items = [
        {"name": "Free Lookout", "category": "scenic", "description": "overlook free"},
        {"name": "Fort Henry", "category": "historic"},  # demo always available
        {
            "name": "Obscure Ticketed Museum XYZ",
            "category": "museum",
            "available": False,
        },
    ]
    kept, excluded = annotate_and_filter(items, kind="attraction", visit_date=day, lang="zh")
    names = [x["name"] for x in kept]
    assert "Free Lookout" in names
    assert "Fort Henry" in names
    assert "Obscure Ticketed Museum XYZ" not in names
    assert any(x["name"] == "Obscure Ticketed Museum XYZ" for x in excluded)


def test_day_plan_availability_filter():
    out = filter_day_plan_availability(
        {
            "date": "2026-10-01",
            "attractions": [
                {"name": "Ivy Lea lookouts", "category": "scenic", "description": "overlook"},
                {"name": "Sold Out Cruise", "category": "cruise", "available": False},
            ],
            "events": [],
            "meals": {"lunch": [{"name": "Dock Lunch"}], "dinner": []},
            "overnight": [{"name": "Rideau Acres Campground", "category": "campground"}],
        },
        lang="zh",
        allow_web=False,
    )
    assert len(out["attractions"]) == 1
    assert out["attractions"][0]["booking_required"] is False
    assert out["overnight"]
    assert out["overnight"][0].get("available") is True
    assert any("Sold Out" in (x.get("name") or "") for x in out["availability_excluded"])


def test_immigration_args_from_profile():
    from rv_tools.traveler_profile import immigration_args_from_profile

    us = immigration_args_from_profile(
        {
            "passport_identity": "美国公民",
            "entry_date": "2026-09-20",
            "trip_start_date": "2026-09-25",
        },
        trip_end_date="2026-09-26",
    )
    assert us["from_country"] == "US"
    assert us["traveler_status"] == "us_citizen"
    assert us["entry_date"] == "2026-09-20"
    assert us["trip_end_date"] == "2026-09-26"

    ca = immigration_args_from_profile(
        {"passport_identity": "加拿大公民", "trip_start_date": "2026-10-01", "is_local_resident": True}
    )
    assert ca["from_country"] == "CA"
    assert ca["traveler_status"] == "ca_citizen_or_pr"
