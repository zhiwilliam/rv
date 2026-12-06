"""Hobby / interest overwrite from chat + labels."""

from __future__ import annotations

from rv_tools.interests import interest_intent, interest_labels, parse_interests
from rv_tools.traveler_profile import parse_profile_from_text, preference_update_summary


def test_interest_intent_vs_trip_phrase():
    assert interest_intent("我改一下爱好，只要博物馆和摄影")
    assert interest_intent("喜欢自然徒步和沙滩")
    assert interest_intent("我喜欢公园")
    assert not interest_intent("安排从多伦多到千岛湖两天的旅游行程，探索沿途周边的景点")


def test_like_parks_maps_to_park_id():
    assert parse_interests("我喜欢公园") == ["park"]
    assert interest_labels(["park"], lang="zh") == ["公园"]
    after = parse_profile_from_text("我喜欢公园")
    assert after.get("interests") == ["park"]


def test_chat_overwrites_interests():
    before = parse_profile_from_text("爱好：博物馆、自然")
    assert "museum" in (before.get("interests") or [])
    assert "nature" in (before.get("interests") or [])
    after = parse_profile_from_text("改成爱好只要摄影和古建", current=before)
    assert after.get("interests") == ["photo", "architecture"]
    note = preference_update_summary(before, after, lang="zh")
    assert "爱好" in note
    assert "摄影" in note or "photo" in note


def test_trip_message_does_not_clobber_hobbies():
    before = parse_profile_from_text("爱好博物馆和自然徒步")
    after = parse_profile_from_text(
        "安排从多伦多到千岛湖两天的旅游行程，探索沿途周边的景点",
        current=before,
    )
    assert after.get("interests") == before.get("interests")


def test_interest_labels_zh():
    assert interest_labels(["museum", "nature"], lang="zh") == ["博物馆", "自然"]
    assert parse_interests("清空爱好") == []
