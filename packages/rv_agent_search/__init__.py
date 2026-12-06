from __future__ import annotations

import time
from typing import Any, Callable

from rv_contracts.browse import BrowseResult, BrowseTask
from rv_contracts.graph import ReplanOp, TaskGraph, TaskNode
from rv_contracts.search import SearchResult, SearchTask
from rv_runtime import AgentRuntime


BrowseRunner = Callable[[BrowseTask], BrowseResult]
ToolRunner = Callable[[str, dict[str, Any]], dict[str, Any]]

_LEGAL_CAPS = frozenset({"immigration_stay", "health_insurance", "official_web_lookup"})


def _legal_seed_and_domains(task: SearchTask) -> tuple[str | None, list[str]]:
    """For legal-sensitive caps, prefer curated official seeds + whitelist domains."""
    ctx = task.context or {}
    seed = ctx.get("seed_url")
    domains: list[str] = list(ctx.get("allowed_domains") or [])
    if task.capability not in _LEGAL_CAPS:
        return seed, domains
    try:
        from rv_tools.official_web import official_domains, pick_seed_urls
    except Exception:  # noqa: BLE001
        return seed, domains

    if not domains:
        domains = list(official_domains())
    if not seed:
        cap = task.capability
        if cap == "official_web_lookup":
            cap = str(ctx.get("capability") or "immigration_stay")
        border = ctx.get("border") or {}
        seeds = pick_seed_urls(
            capability=cap,
            from_country=ctx.get("from_country") or ctx.get("from") or border.get("from"),
            to_country=ctx.get("to_country")
            or ctx.get("to")
            or ctx.get("country")
            or border.get("to"),
            mode=ctx.get("mode") or border.get("mode"),
            max_urls=1,
        )
        if seeds:
            seed = seeds[0]["url"]
    return seed, domains


class SearchAgent:
    """L2 reusable search agent with TaskGraph replan."""

    def __init__(
        self,
        *,
        browse: BrowseRunner | None = None,
        tools: dict[str, ToolRunner] | None = None,
    ) -> None:
        self.browse = browse
        self.tools = tools or {}

    def run(self, task: SearchTask) -> SearchResult:
        t0 = time.time()
        graph = TaskGraph(
            graph_id=f"g_search_{task.task_id}",
            agent="search",
            goal_ref=task.task_id,
            nodes=[
                TaskNode(
                    task_id="plan_merge",
                    kind="merge",
                    payload={
                        "title": "汇总检索结果",
                        "objective": task.objective,
                    },
                    priority=10,
                )
            ],
        )

        legal_seed, legal_domains = _legal_seed_and_domains(task)

        # Initial fan-out: optional tool then maybe browse
        if task.capability in self.tools:
            graph.apply_replan(
                "initial_tool",
                [
                    ReplanOp(
                        op="add",
                        task_id="tool_1",
                        kind="tool_call",
                        payload={
                            "title": f"工具 · {task.capability}",
                            "tool": task.capability,
                            "args": task.context,
                        },
                        idempotency_key=f"{task.task_id}:tool:{task.capability}",
                        priority=80,
                    )
                ],
            )
        if task.budget.get("allow_web", True) and self.browse is not None:
            seed = (task.context or {}).get("seed_url") or legal_seed
            if seed:
                graph.apply_replan(
                    "initial_browse",
                    [
                        ReplanOp(
                            op="add",
                            task_id="browse_1",
                            kind="browse",
                            payload={
                                "title": "网络浏览代理",
                                "seed_url": seed,
                                "goal": task.objective,
                                "allowed_domains": legal_domains,
                            },
                            depends_on=["tool_1"] if task.capability in self.tools else [],
                            idempotency_key=f"{task.task_id}:browse:1",
                            priority=70,
                        )
                    ],
                )

        answers: dict[str, Any] = {}
        field_status = {f: "unknown" for f in task.required_fields}
        browse_used = 0

        def dispatch(node: TaskNode) -> Any:
            nonlocal browse_used, answers, field_status
            if node.kind == "tool_call":
                tool_name = node.payload.get("tool")
                fn = self.tools.get(tool_name) if tool_name else None
                if not fn:
                    return {"status": "failed", "error": "no tool"}
                out = fn(tool_name, node.payload.get("args") or {})
                answers.update(out.get("answers") or {})
                for k, v in (out.get("field_status") or {}).items():
                    field_status[k] = v
                hints = (out.get("answers") or {}).get("browse_hints") or {}
                if hints.get("seed_url") and not (task.context or {}).get("seed_url"):
                    task.context = dict(task.context or {})
                    task.context["seed_url"] = hints["seed_url"]
                    if hints.get("allowed_domains"):
                        task.context["allowed_domains"] = hints["allowed_domains"]
                return {"status": "ok", "out": out}
            if node.kind == "browse":
                if not self.browse:
                    return {"status": "failed", "error": "no browse runner"}
                browse_used += 1
                domains = list(node.payload.get("allowed_domains") or legal_domains or [])
                bt = BrowseTask(
                    browse_id=f"{task.task_id}_{node.task_id}",
                    start_url=node.payload["seed_url"],
                    goal=node.payload.get("goal") or task.objective,
                    allowed_domains=domains,
                )
                br = self.browse(bt)
                if br.status == "ok" and br.extracted:
                    answers.update(br.extracted)
                    for k in task.required_fields:
                        if k in br.extracted:
                            field_status[k] = "found"
                dump = br.model_dump()
                # Keep web subgoal graph on the node result for task_board nesting
                return {"status": br.status, "browse": dump}
            if node.kind == "merge":
                return {"status": "ok", "answers": answers, "field_status": field_status}
            return {"status": "ok"}

        def replan(graph: TaskGraph, node: TaskNode, result: Any) -> list[tuple[str, list[ReplanOp]]] | None:
            if not isinstance(result, dict):
                return None
            if node.kind == "tool_call" and any(v == "unknown" for v in field_status.values()):
                if self.browse and task.budget.get("allow_web", True):
                    seed = (task.context or {}).get("seed_url") or legal_seed
                    domains = list((task.context or {}).get("allowed_domains") or legal_domains or [])
                    if seed and not graph.get("browse_1"):
                        return [
                            (
                                "fields_unknown_after_tool",
                                [
                                    ReplanOp(
                                        op="add",
                                        task_id="browse_1",
                                        kind="browse",
                                        payload={
                                            "title": "网络浏览代理",
                                            "seed_url": seed,
                                            "goal": task.objective,
                                            "allowed_domains": domains,
                                        },
                                        idempotency_key=f"{task.task_id}:browse:1",
                                        priority=70,
                                    )
                                ],
                            )
                        ]
            return None

        AgentRuntime(graph, dispatch=dispatch, replan=replan).run()

        unknown = [k for k, v in field_status.items() if v == "unknown"]
        status = "ok" if not unknown else ("partial" if answers else "failed")
        if not task.required_fields and answers:
            status = "ok"

        from rv_tools.task_board import graph_to_board

        task_board = graph_to_board(graph, label=f"检索 · {task.capability}")

        return SearchResult(
            task_id=task.task_id,
            status=status,
            capability=task.capability,
            answers=answers,
            field_status=field_status,
            followups_suggested=[f"仍缺字段: {', '.join(unknown)}"] if unknown else [],
            metrics={
                "browse_tasks_used": browse_used,
                "latency_ms": int((time.time() - t0) * 1000),
                "graph_revision": graph.revision,
                "replan_count": len(graph.replan_log),
                "task_board": task_board,
            },
        )
