"""Unit tests for fee research / price normalization."""

from __future__ import annotations

from rv_tools.fee_research import (
    enrich_items_with_fees,
    format_fee_fields,
    format_price_level,
    price_level_to_int,
    research_item_fee,
)


def test_price_level_enum_mapping():
    assert price_level_to_int("PRICE_LEVEL_INEXPENSIVE") == 1
    assert price_level_to_int("PRICE_LEVEL_EXPENSIVE") == 3
    assert price_level_to_int(2) == 2
    assert format_price_level("PRICE_LEVEL_MODERATE", lang="zh", kind="lunch")
    assert "中等" in format_price_level("PRICE_LEVEL_MODERATE", lang="zh", kind="lunch")
    assert "$" in (format_price_level(2, lang="en", kind="dinner") or "")


def test_format_fee_prefers_concrete_money():
    assert "26" in (format_fee_fields({"fee": "成人约 CA$26"}, lang="zh") or "")
    # Vague placeholder without money is skipped in favor of price level
    out = format_fee_fields(
        {"fee": "营地费视档位", "price_level": "PRICE_LEVEL_MODERATE"},
        lang="zh",
        kind="overnight",
    )
    assert out
    assert "视档位" not in out


def test_research_uses_known_catalog_without_web():
    item = research_item_fee(
        {"name": "Kingston 1000 Islands Cruises", "category": "cruise"},
        kind="attraction",
        lang="zh",
        allow_web=False,
    )
    assert item.get("fee")
    assert "CA$" in item["fee"] or "票" in item["fee"]
    assert item.get("fee_source") in ("catalog", "placeholder", "provided")


def test_research_museum_and_camp():
    museum = research_item_fee(
        {"name": "Royal Ontario Museum", "category": "museum"},
        kind="attraction",
        lang="zh",
        allow_web=False,
    )
    assert "26" in museum["fee"] or "门票" in museum["fee"]

    camp = research_item_fee(
        {"name": "Rideau Acres Campground", "category": "campground"},
        kind="overnight",
        lang="zh",
        allow_web=False,
    )
    assert camp.get("fee")
    assert "CA$" in camp["fee"] or "营地" in camp["fee"]


def test_meal_price_level_becomes_fee():
    lunch = research_item_fee(
        {"name": "Some Cafe", "price_level": "PRICE_LEVEL_INEXPENSIVE"},
        kind="lunch",
        lang="zh",
        allow_web=False,
    )
    assert lunch.get("fee")
    assert "偏低" in lunch["fee"] or "$" in lunch["fee"]


def test_enrich_items_batch():
    rows = enrich_items_with_fees(
        [
            {"name": "Fort Henry", "category": "historic"},
            {"name": "Unknown Spot", "category": "scenic"},
        ],
        kind="attraction",
        lang="zh",
        allow_web=False,
    )
    assert len(rows) == 2
    assert all(r.get("fee") for r in rows)
