"""Hierarchical task board for multi-agent orchestration (UI + live poll)."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable

from rv_contracts.graph import TaskGraph, TaskNode, TaskStatus

PublishFn = Callable[[dict[str, Any]], None]

# Map raw tools/capabilities → specialist agent labels for the board.
SPECIALIST_MAP: dict[str, dict[str, str]] = {
    "weather": {
        "agent": "weather_agent",
        "title_zh": "天气专家",
        "title_en": "Weather specialist",
    },
    "route_maps": {
        "agent": "roads_agent",
        "title_zh": "道路专家",
        "title_en": "Roads specialist",
    },
    "immigration_stay": {
        "agent": "visa_agent",
        "title_zh": "签证/入境专家",
        "title_en": "Visa / immigration specialist",
    },
    "health_insurance": {
        "agent": "visa_agent",
        "title_zh": "保险合规专家",
        "title_en": "Insurance specialist",
    },
    "official_web_lookup": {
        "agent": "visa_agent",
        "title_zh": "官网查阅专家",
        "title_en": "Official-web specialist",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def status_value(status: Any) -> str:
    if isinstance(status, TaskStatus):
        return status.value
    return str(status or "pending")


def graph_to_board(
    graph: TaskGraph,
    *,
    label: str | None = None,
    children_by_id: dict[str, dict[str, Any]] | None = None,
    detail_by_id: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Serialize a TaskGraph into a UI task_board tree."""
    children_by_id = children_by_id or {}
    detail_by_id = detail_by_id or {}
    nodes_out: list[dict[str, Any]] = []
    for n in graph.nodes:
        title = _node_title(n)
        item: dict[str, Any] = {
            "task_id": n.task_id,
            "kind": n.kind,
            "status": status_value(n.status),
            "title": title,
            "depends_on": list(n.depends_on or []),
            "detail": detail_by_id.get(n.task_id)
            or (n.payload or {}).get("reason")
            or (n.payload or {}).get("objective")
            or "",
        }
        tool = (n.payload or {}).get("tool") or (n.payload or {}).get("capability")
        if tool:
            item["tool"] = tool
            spec = SPECIALIST_MAP.get(str(tool))
            if spec:
                item["specialist"] = spec["agent"]
        child = children_by_id.get(n.task_id)
        if child:
            item["children"] = child
        # Nest browse subgoal graph from node.result when present
        elif isinstance(n.result, dict):
            nested = _extract_nested_board(n.result)
            if nested:
                item["children"] = nested
        nodes_out.append(item)

    counts = _count_statuses(nodes_out)
    return {
        "graph_id": graph.graph_id,
        "agent": graph.agent,
        "label": label or graph.agent,
        "revision": graph.revision,
        "updated_at": _now(),
        "summary": counts,
        "nodes": nodes_out,
    }


def _node_title(n: TaskNode) -> str:
    p = n.payload or {}
    if p.get("title"):
        return str(p["title"])
    tool = p.get("tool") or p.get("capability")
    if tool and str(tool) in SPECIALIST_MAP:
        # Prefer Chinese title in board (UI can swap via lang later)
        return SPECIALIST_MAP[str(tool)]["title_zh"]
    if tool:
        return f"{n.task_id} · {tool}"
    return str(p.get("objective") or n.task_id)


def _extract_nested_board(result: dict[str, Any]) -> dict[str, Any] | None:
    """Pull nested boards from SearchResult / BrowseResult shaped dicts."""
    if result.get("task_board"):
        return result["task_board"]
    inner = result.get("result") if isinstance(result.get("result"), dict) else result
    if not isinstance(inner, dict):
        return None
    if inner.get("task_board"):
        return inner["task_board"]
    metrics = inner.get("metrics") or {}
    if metrics.get("task_board"):
        return metrics["task_board"]
    if metrics.get("task_graph"):
        return _snapshot_dict_to_board(metrics["task_graph"], agent="search")
    evidence = (inner.get("browse") or {}).get("evidence") or inner.get("evidence") or {}
    if evidence.get("subgoal_graph"):
        return _snapshot_dict_to_board(evidence["subgoal_graph"], agent="web")
    browse = result.get("browse")
    if isinstance(browse, dict):
        ev = browse.get("evidence") or {}
        if ev.get("subgoal_graph"):
            return _snapshot_dict_to_board(ev["subgoal_graph"], agent="web")
    return None


def _snapshot_dict_to_board(snap: dict[str, Any], *, agent: str) -> dict[str, Any]:
    nodes = []
    for n in snap.get("nodes") or []:
        nodes.append(
            {
                "task_id": n.get("task_id"),
                "kind": n.get("kind"),
                "status": n.get("status") or "pending",
                "title": n.get("title") or n.get("task_id"),
                "depends_on": n.get("depends_on") or [],
                "detail": n.get("detail") or n.get("objective") or "",
            }
        )
    return {
        "graph_id": snap.get("graph_id") or f"g_{agent}",
        "agent": agent,
        "label": snap.get("label") or agent,
        "revision": snap.get("revision") or 0,
        "updated_at": _now(),
        "summary": _count_statuses(nodes),
        "nodes": nodes,
    }


def _count_statuses(nodes: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"pending": 0, "running": 0, "ok": 0, "failed": 0, "cancelled": 0, "paused": 0, "total": 0}
    for n in nodes:
        st = status_value(n.get("status"))
        if st not in counts:
            counts[st] = 0
        counts[st] = counts.get(st, 0) + 1
        counts["total"] += 1
        child = n.get("children")
        if isinstance(child, dict) and child.get("nodes"):
            sub = _count_statuses(child["nodes"])
            for k, v in sub.items():
                if k == "total":
                    continue
                counts[k] = counts.get(k, 0) + v
            counts["total"] += sub.get("total", 0)
    return counts


def board_from_planner(plan: dict[str, Any], *, lang: str = "zh") -> dict[str, Any]:
    """Build nested board from PlannerAgent.plan output (+ capability_results)."""
    graph_nodes = plan.get("task_graph") or plan.get("graph_snapshot") or {}
    if graph_nodes.get("nodes"):
        base = _snapshot_dict_to_board(
            graph_nodes,
            agent=graph_nodes.get("agent") or "planner",
        )
        base["label"] = "编排 AI（规划器）" if lang == "zh" else "Orchestrator (planner)"
    else:
        # Fallback: synthesize from orchestration tasks + capability_results
        nodes = []
        for rev in plan.get("orchestration_revisions") or []:
            for t in rev.get("tasks") or []:
                tid = t.get("task_id")
                if not tid or any(n["task_id"] == tid for n in nodes):
                    continue
                tool = t.get("tool") or t.get("capability")
                cr = (plan.get("capability_results") or {}).get(tid) or {}
                nodes.append(
                    {
                        "task_id": tid,
                        "kind": t.get("kind") or "tool_call",
                        "status": cr.get("status") or "ok",
                        "title": SPECIALIST_MAP.get(str(tool or ""), {}).get(
                            "title_zh" if lang == "zh" else "title_en",
                            f"{tid} · {tool or t.get('kind')}",
                        ),
                        "tool": tool,
                        "depends_on": t.get("depends_on") or [],
                        "detail": t.get("reason") or t.get("objective") or "",
                    }
                )
        base = {
            "graph_id": f"g_plan_{plan.get('trip_id') or 'tmp'}",
            "agent": "planner",
            "label": "编排 AI（规划器）" if lang == "zh" else "Orchestrator (planner)",
            "revision": plan.get("graph_revision") or 0,
            "updated_at": _now(),
            "summary": _count_statuses(nodes),
            "nodes": nodes,
        }

    # Attach nested boards from capability_results (search → browse)
    results = plan.get("capability_results") or {}
    for node in base.get("nodes") or []:
        tid = node.get("task_id")
        payload = results.get(tid) or {}
        nested = _extract_nested_board(payload if isinstance(payload, dict) else {})
        if nested:
            node["children"] = nested
        elif isinstance(payload, dict) and payload.get("metrics", {}).get("task_board"):
            node["children"] = payload["metrics"]["task_board"]
    base["summary"] = _count_statuses(base.get("nodes") or [])
    base["updated_at"] = _now()
    return base


class TaskBoardBuilder:
    """Mutable orchestrator board with live publish for Web polling."""

    def __init__(
        self,
        *,
        graph_id: str,
        agent: str = "orchestrator",
        label: str = "编排 AI",
        on_publish: PublishFn | None = None,
    ) -> None:
        self.graph_id = graph_id
        self.agent = agent
        self.label = label
        self.on_publish = on_publish
        self.revision = 0
        self._nodes: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []

    def add(
        self,
        task_id: str,
        *,
        title: str,
        kind: str = "task",
        status: str = "pending",
        detail: str = "",
        depends_on: list[str] | None = None,
        tool: str | None = None,
        specialist: str | None = None,
        children: dict[str, Any] | None = None,
    ) -> None:
        if task_id not in self._nodes:
            self._order.append(task_id)
        item: dict[str, Any] = {
            "task_id": task_id,
            "kind": kind,
            "status": status,
            "title": title,
            "detail": detail,
            "depends_on": list(depends_on or []),
        }
        if tool:
            item["tool"] = tool
        if specialist:
            item["specialist"] = specialist
        elif tool and tool in SPECIALIST_MAP:
            item["specialist"] = SPECIALIST_MAP[tool]["agent"]
        if children:
            item["children"] = children
        self._nodes[task_id] = item
        self._bump_publish()

    def update(self, task_id: str, **fields: Any) -> None:
        if task_id not in self._nodes:
            self.add(task_id, title=fields.get("title") or task_id, **{k: v for k, v in fields.items() if k != "title"})
            return
        node = self._nodes[task_id]
        for k, v in fields.items():
            if v is not None:
                node[k] = v
        self._bump_publish()

    def set_running(self, task_id: str, detail: str | None = None) -> None:
        fields: dict[str, Any] = {"status": "running"}
        if detail is not None:
            fields["detail"] = detail
        self.update(task_id, **fields)

    def set_ok(self, task_id: str, detail: str | None = None, children: dict[str, Any] | None = None) -> None:
        fields: dict[str, Any] = {"status": "ok"}
        if detail is not None:
            fields["detail"] = detail
        if children is not None:
            fields["children"] = children
        self.update(task_id, **fields)

    def set_failed(self, task_id: str, detail: str | None = None) -> None:
        fields: dict[str, Any] = {"status": "failed"}
        if detail is not None:
            fields["detail"] = detail
        self.update(task_id, **fields)

    def snapshot(self) -> dict[str, Any]:
        nodes = [deepcopy(self._nodes[tid]) for tid in self._order if tid in self._nodes]
        return {
            "graph_id": self.graph_id,
            "agent": self.agent,
            "label": self.label,
            "revision": self.revision,
            "updated_at": _now(),
            "summary": _count_statuses(nodes),
            "nodes": nodes,
        }

    def _bump_publish(self) -> None:
        self.revision += 1
        snap = self.snapshot()
        if self.on_publish:
            self.on_publish(snap)
