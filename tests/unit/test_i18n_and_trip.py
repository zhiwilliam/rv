from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rv_host.server import _looks_like_trip_request, app
from rv_tools.corridor_trip import plan_corridor_trip
from rv_tools.i18n import normalize_lang, t, ui_bundle


def test_i18n_switch():
    assert normalize_lang("zh-CN") == "zh"
    assert normalize_lang("en_US") == "en"
    assert "行程" in t("trip_title", "zh", days=5, origin="A", destination="B")
    assert "5-day" in t("trip_title", "en", days=5, origin="A", destination="B")
    assert ui_bundle("en")["send"] == "Send"
    assert ui_bundle("zh")["send"] == "发送"
    assert "旧版" in ui_bundle("zh")["btn_plan"] or "/plan" in ui_bundle("zh")["btn_plan"]


def test_short_phrase_hits_corridor():
    assert _looks_like_trip_request("多伦多→千岛湖")
    assert _looks_like_trip_request("Toronto to Thousand Islands")
    assert _looks_like_trip_request("多伦多到千岛湖两天")
    assert _looks_like_trip_request("多伦多→蒙特利尔")
    assert _looks_like_trip_request("我需要安排从多伦多到蒙特利尔三天的行程")
    assert not _looks_like_trip_request("今天天气怎么样")


def test_toronto_thousand_islands_two_day_demo(tmp_path: Path):
    plan = plan_corridor_trip(
        origin="Toronto, ON",
        destination="Thousand Islands, ON",
        days=2,
        language="zh",
        demo=True,
        export_dir=str(tmp_path),
        trip_id="test_yyz_ti",
    )
    assert plan["status"] == "feasible"
    assert len(plan["day_plans"]) == 2
    labels = " ".join(d["label"] for d in plan["day_plans"])
    assert "多伦多" in labels or "Toronto" in labels
    assert "千岛" in labels or "Thousand" in labels
    # attractions + events present
    assert any(d.get("attractions") for d in plan["day_plans"])
    assert any(d.get("events") for d in plan["day_plans"])
    assert any(d.get("overnight") for d in plan["day_plans"])
    assert "第 1 天" in plan["narrative"]
    assert Path(plan["exports"]["gpx"]).is_file()
    assert Path(plan["exports"]["pdf"]).is_file()
    mp = plan["map"]
    assert mp.get("route") and len(mp["route"]) >= 2
    assert mp.get("pois")
    assert "route_meta" in mp

    en = plan_corridor_trip(
        origin="Toronto, ON",
        destination="Thousand Islands, ON",
        days=2,
        language="en",
        demo=True,
        trip_id="test_en",
    )
    assert "Day 1" in en["narrative"]


def test_api_lang_and_trip_chat():
    client = TestClient(app)
    r = client.post("/api/lang", json={"lang": "en"})
    assert r.status_code == 200
    assert r.json()["lang"] == "en"
    assert r.json()["ui"]["send"] == "Send"

    r2 = client.post(
        "/api/chat",
        json={
            "lang": "zh",
            "message": "安排从多伦多到千岛湖两天的旅游行程，探索沿途周边的景点，游行，活动等。",
        },
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body.get("lang") == "zh"
    # May ask profile first if incomplete; otherwise trip plan
    if body.get("needs_profile"):
        assert body.get("reply")
        return
    assert "第 1 天" in (body.get("reply") or "")
    assert "{" not in (body.get("reply") or "")[:80]  # friendly, not raw JSON dump
    assert body.get("trip_plan", {}).get("day_plans")
    assert len(body["trip_plan"]["day_plans"]) == 2
    # Initial plan searches only — no clock blocks until user applies selections
    d0 = body["trip_plan"]["day_plans"][0]
    assert (d0.get("schedule") or {}).get("blocks") == []
    mp = body.get("map") or {}
    assert mp.get("route") and len(mp["route"]) >= 2
    downloads = body.get("downloads") or {}
    assert downloads.get("pdf", "").startswith("/artifacts/")
    assert downloads.get("gpx", "").startswith("/artifacts/")
    tb = body.get("task_board") or {}
    assert tb.get("nodes")
    assert any(n.get("task_id") == "specialists" for n in tb["nodes"])
    thinking = body.get("thinking") or {}
    assert thinking.get("steps")
    assert any(s.get("kind") == "intent" for s in thinking["steps"])
    assert any(s.get("kind") == "day" for s in thinking["steps"])

    # Short corridor phrase without days → ask how many days
    r3 = client.post(
        "/api/chat",
        json={"lang": "zh", "message": "多伦多→千岛湖"},
    )
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3.get("needs_days") or "几天" in (b3.get("reply") or "")
