"""L3 subgoal TaskGraph planning / replan helpers."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from rv_contracts.browse import BrowseTask
from rv_contracts.graph import ReplanOp, TaskGraph, TaskNode, TaskStatus


def build_initial_subgoal_graph(task: BrowseTask) -> TaskGraph:
    """Deterministic initial subgoals — runtime may replan later via ops."""
    nodes: list[TaskNode] = [
        TaskNode(
            task_id="sg_clear_obstacles",
            kind="subgoal",
            priority=100,
            idempotency_key=f"{task.browse_id}:clear_obstacles",
            payload={
                "title": "Clear obstacles",
                "objective": "Dismiss cookie/consent/modal overlays if present; otherwise no-op",
                "success_when": "page content interactable; no blocking overlay",
                "hints": ["cookie_banner"],
            },
        ),
        TaskNode(
            task_id="sg_pursue_goal",
            kind="subgoal",
            priority=80,
            depends_on=["sg_clear_obstacles"],
            idempotency_key=f"{task.browse_id}:pursue_goal",
            payload={
                "title": "Pursue browse goal",
                "objective": task.goal,
                "success_when": "goal satisfied or ready to extract",
                "hints": [],
            },
        ),
    ]
    if task.extract_schema:
        nodes.append(
            TaskNode(
                task_id="sg_extract",
                kind="subgoal",
                priority=60,
                depends_on=["sg_pursue_goal"],
                idempotency_key=f"{task.browse_id}:extract",
                payload={
                    "title": "Extract fields",
                    "objective": f"Extract schema keys: {list(task.extract_schema.keys())}",
                    "success_when": "all extract_schema keys present",
                    "hints": ["extract"],
                },
            )
        )
        finish_deps = ["sg_extract"]
    else:
        finish_deps = ["sg_pursue_goal"]
    nodes.append(
        TaskNode(
            task_id="sg_finish",
            kind="subgoal",
            priority=40,
            depends_on=finish_deps,
            idempotency_key=f"{task.browse_id}:finish",
            payload={
                "title": "Finish",
                "objective": "Confirm success and finish",
                "success_when": "action finish",
                "hints": ["finish"],
            },
        )
    )
    return TaskGraph(
        graph_id=f"g_web_{task.browse_id}",
        agent="web",
        goal_ref=task.browse_id,
        nodes=nodes,
        max_replan_count=10,
        max_nodes=24,
    )


def detect_cookie_banner(page_text: str) -> bool:
    blob = (page_text or "").lower()
    keys = (
        "accept cookies",
        "accept all cookies",
        "we use cookies",
        "cookie consent",
        "同意使用 cookie",
        "隐私设置",
    )
    return any(k in blob for k in keys)


def detect_date_widget(page: Any) -> bool:
    try:
        return page.locator("input[type=date]").count() > 0
    except Exception:  # noqa: BLE001
        return False


def replan_ops_for_observation(
    graph: TaskGraph,
    *,
    page_text: str,
    page: Any | None,
    current_subgoal_id: str | None,
    browse_id: str,
) -> list[tuple[str, list[ReplanOp]]]:
    """Return list of (reason, ops) based on page observation."""
    plans: list[tuple[str, list[ReplanOp]]] = []
    if detect_cookie_banner(page_text) and not graph.get("sg_close_cookie"):
        plans.append(
            (
                "detected_cookie_banner",
                [
                    ReplanOp(
                        op="add",
                        task_id="sg_close_cookie",
                        kind="subgoal",
                        priority=120,
                        depends_on=[],
                        idempotency_key=f"{browse_id}:close_cookie",
                        payload={
                            "title": "Close cookie banner",
                            "objective": "Accept/dismiss cookie or consent banner",
                            "success_when": "banner gone",
                            "hints": ["cookie_banner"],
                            "widget_guess": "cookie_banner",
                        },
                    )
                ],
            )
        )
        pursue = graph.get("sg_pursue_goal")
        if pursue and pursue.status == TaskStatus.PENDING:
            plans.append(
                (
                    "cookie_blocks_goal",
                    [
                        ReplanOp(
                            op="add_dependency",
                            task_id="sg_pursue_goal",
                            depends_on=["sg_close_cookie"],
                        )
                    ],
                )
            )

    if page is not None and detect_date_widget(page):
        node = graph.get(current_subgoal_id or "")
        if node and "date_picker" not in (node.payload.get("hints") or []):
            plans.append(
                (
                    "detected_date_widget",
                    [
                        ReplanOp(
                            op="patch_payload",
                            task_id=current_subgoal_id,
                            payload={
                                "hints": list(
                                    dict.fromkeys(
                                        [*(node.payload.get("hints") or []), "date_picker"]
                                    )
                                ),
                                "widget_guess": "date_picker",
                            },
                        )
                    ],
                )
            )
    return plans


def replan_after_subgoal_failure(
    graph: TaskGraph,
    node: TaskNode,
    *,
    browse_id: str,
    reason: str,
) -> list[tuple[str, list[ReplanOp]]]:
    widget = (node.payload or {}).get("widget_guess") or ""
    if widget == "date_picker" and not graph.get("sg_date_dom_shortcut"):
        return [
            (
                reason,
                [
                    ReplanOp(
                        op="add",
                        task_id="sg_date_dom_shortcut",
                        kind="subgoal",
                        priority=110,
                        depends_on=[],
                        idempotency_key=f"{browse_id}:date_dom",
                        payload={
                            "title": "Date DOM shortcut",
                            "objective": "Fill input[type=date] with ISO date via DOM, then verify",
                            "success_when": "date input shows target value",
                            "hints": ["date_picker", "dom_shortcut"],
                            "widget_guess": "date_picker",
                            "prefer_dom": True,
                        },
                    )
                ],
            )
        ]
    return []


def graph_snapshot(graph: TaskGraph) -> dict[str, Any]:
    return {
        "graph_id": graph.graph_id,
        "revision": graph.revision,
        "replan_log": [e.model_dump() for e in graph.replan_log],
        "nodes": [
            {
                "task_id": n.task_id,
                "kind": n.kind,
                "status": n.status.value,
                "title": (n.payload or {}).get("title"),
                "depends_on": n.depends_on,
            }
            for n in graph.nodes
        ],
    }


def host_allowed(url: str, allowed_domains: list[str]) -> bool:
    if not allowed_domains:
        return True
    host = urlparse(url).hostname or ""
    return bool(host) and any(host.endswith(d) for d in allowed_domains)
