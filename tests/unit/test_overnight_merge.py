from __future__ import annotations

from pathlib import Path

from rv_contracts.preferences import OvernightPreferences
from rv_tools.overnight import overnight_candidates_tool, overnight_eligible, score_candidate


def test_score_prefers_full_hookup_over_boondock():
    prefs = OvernightPreferences.model_validate(
        {"hookup": {"level": "full_hookup", "must_have": ["electric", "water"]}}
    )
    park = score_candidate(
        {
            "name": "Valley RV Park full hookup 30A sewer",
            "lat": 37.75,
            "lng": -119.59,
            "category": "Established Campground",
            "description": "full hookup electric water sewer",
            "distance_km": 5,
            "provider": "google_places",
            "rating": 4.5,
        },
        prefs,
        30000,
    )
    wild = score_candidate(
        {
            "name": "Wild Camping pullout",
            "lat": 37.76,
            "lng": -119.55,
            "category": "Wild Camping",
            "description": "boondock no services",
            "distance_km": 3,
            "provider": "ioverlander",
        },
        prefs,
        30000,
    )
    assert park["score"] > wild["score"]


def test_dump_station_not_overnight_eligible():
    prefs = OvernightPreferences.model_validate(
        {
            "hookup": {"level": "full_hookup"},
            "site_style": {"allow_boondock": False, "allow_private_campground": True},
        }
    )
    dump = score_candidate(
        {
            "name": "Fixture Dump Station",
            "lat": 37.745,
            "lng": -119.598,
            "category": "Dump Station",
            "description": (
                "electricity: no | water: non-potable rinse | sewer_dump: yes | "
                "bears_wildlife: none noted | wifi: no"
            ),
            "electricity": "no",
            "water": "non-potable rinse",
            "sewer_dump": "yes",
            "bears_wildlife": "none noted",
            "reviews_summary": "Working dump with rinse water.",
            "distance_km": 0.9,
            "provider": "ioverlander_live",
        },
        prefs,
        30000,
    )
    assert dump["overnight_eligible"] is False
    assert "service_only_not_overnight" in dump["score_reasons"]
    assert dump["score"] == 0.0


def test_hike_in_camp_not_overnight_eligible():
    prefs = OvernightPreferences()
    hike = score_candidate(
        {
            "name": "Backcountry Meadow",
            "category": "Wild Camping",
            "description": "Beautiful hike-in site; no vehicle access, pack in 2 miles.",
            "access": "hike-in",
            "distance_km": 4,
            "provider": "ioverlander",
        },
        prefs,
        30000,
    )
    assert hike["overnight_eligible"] is False
    assert "not_road_accessible" in hike["score_reasons"]


def test_established_campground_still_eligible():
    prefs = OvernightPreferences.model_validate({"hookup": {"level": "full_hookup"}})
    park = score_candidate(
        {
            "name": "Fixture Upper Pines Area",
            "category": "Established Campground",
            "electricity": "30A",
            "water": "potable",
            "sewer_dump": "yes",
            "distance_km": 2,
            "provider": "ioverlander_live",
        },
        prefs,
        30000,
    )
    assert park["overnight_eligible"] is True
    assert park["score"] > 50


def test_wild_camping_still_filtered_when_boondock_disallowed():
    prefs = OvernightPreferences.model_validate(
        {"site_style": {"allow_boondock": False}}
    )
    wild = score_candidate(
        {
            "name": "Fixture Forest Pullout",
            "category": "Wild Camping",
            "description": "Demo wild camping spot.",
            "electricity": "no",
            "water": "no",
            "sewer_dump": "no",
            "distance_km": 2,
            "provider": "ioverlander_live",
        },
        prefs,
        30000,
    )
    assert "style_filtered" in wild["score_reasons"]


def test_live_export_ranks_above_places_when_full_hookup():
    prefs = OvernightPreferences.model_validate(
        {"hookup": {"level": "full_hookup", "must_have": ["electric", "water", "sewer"]}}
    )
    live = score_candidate(
        {
            "name": "Fixture Upper Pines Area",
            "lat": 37.76,
            "lng": -119.61,
            "category": "Established Campground",
            "electricity": "30A",
            "water": "potable",
            "sewer_dump": "yes",
            "price": "36 USD",
            "bears_wildlife": "bears",
            "reviews_summary": "good",
            "distance_km": 5,
            "provider": "ioverlander_live",
        },
        prefs,
        30000,
    )
    places = score_candidate(
        {
            "name": "Some RV Park",
            "lat": 37.76,
            "lng": -119.61,
            "category": "rv_park",
            "description": "address only",
            "distance_km": 5,
            "provider": "google_places",
            "rating": 4.0,
        },
        prefs,
        30000,
    )
    assert live["score"] > places["score"]
    assert "ioverlander_live_rich" in live["score_reasons"]


def test_overnight_tool_ioverlander_only(tmp_path: Path, monkeypatch):
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "ioverlander"
    monkeypatch.setenv("IOVERLANDER_DATA_DIR", str(fixture))
    from rv_tools.ioverlander import clear_ioverlander_cache

    clear_ioverlander_cache()
    out = overnight_candidates_tool(
        "overnight_candidates",
        {
            "lat": 37.75,
            "lng": -119.59,
            "radius_m": 30000,
            "max_results": 5,
            "sources": ["ioverlander"],
            "overnight": {
                "hookup": {"level": "any"},
                "site_style": {"allow_boondock": True},
            },
        },
    )
    assert out["field_status"]["overnight_candidates"] in ("found", "uncertain")
    answers = out["answers"]
    assert "candidates" in answers
    assert answers["count"] >= 1
    names = [str(c.get("name") or "").lower() for c in answers.get("candidates") or []]
    assert all("dump" not in n for n in names)


def test_dump_and_hike_in_rejected_by_eligibility():
    assert overnight_eligible(
        {"name": "Fixture Dump Station", "category": "Dump Station"}
    ) == (False, "service_only_not_overnight")
    assert overnight_eligible(
        {
            "name": "Meadow",
            "category": "Wild Camping",
            "description": "hike-in only, no vehicle access",
        }
    ) == (False, "not_road_accessible")
