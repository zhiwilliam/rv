from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from rv_host.server import app
from rv_tools.corridor_trip import plan_corridor_trip
from rv_tools.specialists import run_specialist
from rv_tools.task_board import TaskBoardBuilder, board_from_planner, graph_to_board
from rv_contracts.graph import TaskGraph, TaskNode, TaskStatus


def test_task_board_builder_publish():
    published = []
    b = TaskBoardBuilder(graph_id="g1", label="编排", on_publish=published.append)
    b.add("a", title="道路专家", kind="specialist", status="pending")
    b.set_running("a")
    b.set_ok("a", detail="done", children={"agent": "roads", "nodes": []})
    snap = b.snapshot()
    assert snap["summary"]["ok"] >= 1
    assert published
    assert published[-1]["nodes"][0]["status"] == "ok"


def test_graph_to_board_nests_children():
    g = TaskGraph(
        graph_id="g_p",
        agent="planner",
        nodes=[
            TaskNode(task_id="w1", kind="specialist", payload={"tool": "weather", "title": "天气专家"}),
        ],
    )
    g.nodes[0].status = TaskStatus.OK
    board = graph_to_board(
        g,
        label="编排",
        children_by_id={
            "w1": {"agent": "weather_agent", "nodes": [{"task_id": "t", "status": "ok", "title": "tool"}]}
        },
    )
    assert board["nodes"][0]["children"]["agent"] == "weather_agent"
    assert board["summary"]["total"] >= 2


def test_specialist_weather_demo():
    def weather_tool(_n, args):
        return {"answers": {"summary": "mild"}, "field_status": {"summary": "found"}}

    out = run_specialist(
        "weather",
        objective="check weather",
        context={"demo": True},
        tools={"weather": weather_tool},
        allow_web=False,
        lang="zh",
    )
    assert out["status"] == "ok"
    assert out["task_board"]["agent"] == "weather_agent"
    assert any(n["status"] == "ok" for n in out["task_board"]["nodes"])


def test_corridor_returns_task_board(tmp_path: Path):
    plan = plan_corridor_trip(
        origin="Toronto, ON",
        destination="Thousand Islands, ON",
        days=2,
        language="zh",
        demo=True,
        export_dir=str(tmp_path),
        trip_id="tb_test",
    )
    tb = plan["task_board"]
    assert tb["nodes"]
    ids = {n["task_id"] for n in tb["nodes"]}
    assert "intent" in ids
    assert "specialists" in ids
    assert "days" in ids
    assert "synthesize" in ids
    specs = next(n for n in tb["nodes"] if n["task_id"] == "specialists")
    assert specs["status"] == "ok"
    assert specs.get("children") and specs["children"]["nodes"]
    titles = " ".join(c["title"] for c in specs["children"]["nodes"])
    assert "天气" in titles or "道路" in titles or "签证" in titles or "weather" in titles.lower()


def test_api_chat_includes_task_board():
    client = TestClient(app)
    r = client.get("/api/task-board")
    assert r.status_code == 200
    assert "nodes" in r.json()

    r2 = client.post(
        "/api/chat",
        json={"lang": "zh", "message": "多伦多→千岛湖"},
    )
    assert r2.status_code == 200
    body = r2.json()
    tb = body.get("task_board") or {}
    assert tb.get("nodes")
    assert any(n.get("task_id") == "specialists" for n in tb["nodes"])
    assert len((body.get("trip_plan") or {}).get("day_plans") or []) == 2


def test_board_from_planner_fallback():
    plan = {
        "trip_id": "t1",
        "orchestration_revisions": [
            {
                "tasks": [
                    {"task_id": "route_1", "kind": "tool_call", "tool": "route_maps", "reason": "corridor"},
                    {"task_id": "wx_1", "kind": "tool_call", "tool": "weather", "reason": "wx"},
                ]
            }
        ],
        "capability_results": {
            "route_1": {"status": "ok", "tool": "route_maps"},
            "wx_1": {
                "status": "ok",
                "tool": "weather",
                "task_board": {"agent": "weather_agent", "nodes": [{"task_id": "t", "status": "ok"}]},
            },
        },
    }
    board = board_from_planner(plan, lang="zh")
    assert board["nodes"]
    wx = next(n for n in board["nodes"] if n["task_id"] == "wx_1")
    assert wx.get("children")
