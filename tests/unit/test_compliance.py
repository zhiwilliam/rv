from __future__ import annotations

from rv_tools.compliance import health_insurance_tool, immigration_stay_tool


def test_immigration_us_to_ca_land():
    out = immigration_stay_tool(
        "immigration_stay",
        {
            "from_country": "US",
            "to_country": "CA",
            "traveler_status": "us_citizen",
            "mode": "land",
            "passport_expiry": "2030-01-01",
            "trip_end_date": "2026-10-01",
            "confirm_human": True,
        },
    )
    assert out["status"] == "ok"
    a = out["answers"]
    assert a["risk_level"] == "legal_sensitive"
    assert "disclaimer" in a and len(a["disclaimer"]) > 20
    assert a["human_confirmation_required"] is True
    assert a["promotion_policy"] == "never_auto_fixed"
    assert "passport" in " ".join(a["entry_documents"]).lower() or a["entry_documents"]
    assert a["sources"]
    assert all(s.get("source_class") == "official" for s in a["sources"])


def test_immigration_passport_expired_blocked():
    out = immigration_stay_tool(
        "immigration_stay",
        {
            "from_country": "US",
            "to_country": "CA",
            "traveler_status": "us_citizen",
            "passport_expiry": "2026-01-01",
            "trip_end_date": "2026-09-01",
        },
    )
    assert out["status"] == "blocked"
    assert out["answers"]["hard_blocks"]


def test_immigration_needs_visa_input():
    out = immigration_stay_tool(
        "immigration_stay",
        {
            "from_country": "CN",
            "to_country": "CA",
            "traveler_status": "foreign_visitor",
            "mode": "air",
            "has_visa_or_eta": None,
        },
    )
    assert out["status"] == "needs_human"
    assert out["field_status"]["entry_documents"] == "needs_user_input"


def test_health_insurance_ca_gaps():
    out = health_insurance_tool(
        "health_insurance",
        {
            "countries": ["CA"],
            "has_auto_liability": False,
            "has_travel_medical": None,
        },
    )
    assert out["answers"]["disclaimer"]
    assert out["answers"]["human_confirmation_required"] is True
    assert out["status"] in ("blocked", "needs_human", "partial")
    kinds = {c["kind"] for c in out["answers"]["checks"]}
    assert "auto_liability" in kinds
    assert "health_travel" in kinds


def test_health_insurance_ok_when_covered():
    out = health_insurance_tool(
        "health_insurance",
        {
            "countries": ["US"],
            "policy_countries": ["US"],
            "has_auto_liability": True,
            "has_travel_medical": True,
            "trip_start": "2026-07-01",
            "trip_end": "2026-07-20",
            "policy_start": "2026-01-01",
            "policy_end": "2026-12-31",
            "confirm_human": True,
        },
    )
    assert out["status"] == "ok"
    assert not out["answers"]["hard_blocks"]
