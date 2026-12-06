"""Parse free-text corridor trip requests."""

from __future__ import annotations

from rv_tools.corridor_trip import _build_day_anchors
from rv_tools.trip_request import normalize_place, parse_days, parse_trip_request


def test_parse_toronto_montreal_three_days():
    p = parse_trip_request("我需要安排从多伦多到蒙特利尔三天的行程")
    assert p["origin"] == "Toronto, ON"
    assert p["destination"] == "Montreal, QC"
    assert p["days"] == 3
    assert p["parsed_origin"] == "Toronto, ON"
    assert p["parsed_destination"] == "Montreal, QC"


def test_parse_arrow_and_english():
    assert parse_trip_request("多伦多→千岛湖")["destination"] == "Thousand Islands, ON"
    en = parse_trip_request("Toronto to Montreal for 4 days")
    assert en["origin"] == "Toronto, ON"
    assert en["destination"] == "Montreal, QC"
    assert en["days"] == 4


def test_normalize_and_days():
    assert normalize_place("甘纳诺克") == "Thousand Islands, ON"
    assert parse_days("玩五天") == 5
    assert parse_days("no duration mentioned", default=2) == 2


def test_destination_only_marks_origin_missing():
    p = parse_trip_request("去蒙特利尔三天")
    assert p["parsed_destination"] == "Montreal, QC"
    assert p["parsed_origin"] is None
    assert p["origin_missing"] is True
    assert p["days"] == 3


def test_resolve_prefers_chat_origin():
    from rv_tools.trip_request import resolve_trip_origin

    r = resolve_trip_origin(parsed_origin="Ottawa, ON", client_lat=43.65, client_lng=-79.38)
    assert r["origin"] == "Ottawa, ON"
    assert r["source"] == "chat"


def test_normalize_im_at_place():
    assert normalize_place("我在渥太华") == "Ottawa, ON"


def test_montreal_three_day_anchors():
    anchors = _build_day_anchors("Toronto, ON", "Montreal, QC", 3)
    assert len(anchors) == 3
    assert anchors[0]["place"] == "Toronto, ON"
    assert anchors[1]["place"] == "Kingston, ON"
    assert anchors[2]["place"] == "Montreal, QC"
    assert anchors[0]["lat"] == 43.6532
    assert anchors[2]["lat"] == 45.5017
    # Not truncated Ottawa-as-Montreal with wrong coords
    assert abs(anchors[2]["lng"] - (-73.5673)) < 0.01
