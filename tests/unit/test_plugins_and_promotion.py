from __future__ import annotations

import time
from pathlib import Path

from rv_contracts.graph import TaskGraph, TaskNode, TaskStatus
from rv_memory.promotion import PromotionStore, approve, gate_candidate, nominate, reject
from rv_runtime import AgentRuntime
from rv_tools.capability_registry import CapabilityRegistry, scaffold_plugin


def test_scaffold_and_discover(tmp_path: Path):
    out = scaffold_plugin("border_wait", risk_level="medium", root=tmp_path)
    assert out["ok"] is True
    plug_dir = Path(out["path"])
    assert (plug_dir / "manifest.yaml").is_file()
    assert (plug_dir / "plugin.py").is_file()

    reg = CapabilityRegistry()
    n = reg.discover(tmp_path)
    assert n >= 1
    p = reg.get("border_wait")
    assert p is not None
    assert p.risk_level == "medium"
    assert p.module is not None
    assert p.on_finalize({})["ok"] is True


def test_runtime_parallel_batch():
    started: list[str] = []
    g = TaskGraph(
        graph_id="g_par",
        agent="planner",
        nodes=[
            TaskNode(task_id="a", kind="tool_call", payload={}),
            TaskNode(task_id="b", kind="tool_call", payload={}),
            TaskNode(task_id="c", kind="tool_call", payload={}),
        ],
    )

    def dispatch(node: TaskNode):
        started.append(node.task_id)
        time.sleep(0.05)
        return {"status": "ok", "id": node.task_id}

    t0 = time.perf_counter()
    AgentRuntime(g, dispatch=dispatch, max_parallel=3).run()
    elapsed = time.perf_counter() - t0
    assert all(n.status == TaskStatus.OK for n in g.nodes)
    # Serial would be ~0.15s; parallel batch should be closer to one sleep
    assert elapsed < 0.12
    assert set(started) == {"a", "b", "c"}


def test_promotion_gate_blocks_ugc_legal(tmp_path: Path):
    store = PromotionStore(tmp_path / "promotions.json")
    item = nominate(
        title="visa tip from forum",
        content="You can stay forever without papers",
        agent="planner",
        risk_level="legal_sensitive",
        source_class="ugc",
        capability_tags=["immigration_stay"],
        store=store,
    )
    assert item["status"] == "rejected"
    assert item["gate"]["blocked"] is True

    ok = nominate(
        title="Ask before hard-block",
        content="When a hard constraint fails, ask the user or replan — never invent feasibility.",
        agent="planner",
        risk_level="low",
        source_class="tool",
        store=store,
    )
    assert ok["status"] == "pending"
    gate = gate_candidate(ok["candidate"])
    assert gate["allowed"] is True

    approved = approve(ok["promotion_id"], approver="tester", note="ok", store=store)
    assert approved["ok"] is True
    assert Path(approved["written_path"]).is_file()
    assert "Ask before hard-block" in Path(approved["written_path"]).read_text(encoding="utf-8")

    rejected = reject(ok["promotion_id"], note="oops", store=store)
    # already approved — reject still updates
    assert rejected["ok"] is True
    assert store.get(ok["promotion_id"])["status"] == "rejected"
