"""Specialist agents dispatched by the orchestrator (weather / visa / roads).

Each specialist owns a small TaskGraph, may call tools, and can hand a goal to
the browse/web agent via SearchAgent when allow_web is set.
"""

from __future__ import annotations

from typing import Any, Callable

from rv_contracts.graph import ReplanOp, TaskGraph, TaskNode, TaskStatus
from rv_contracts.search import SearchTask
from rv_runtime import AgentRuntime
from rv_tools.task_board import SPECIALIST_MAP, PublishFn, graph_to_board

ToolRunner = Callable[[str, dict[str, Any]], dict[str, Any]]
SearchRunner = Callable[[SearchTask], Any]


def _spec_meta(capability: str, lang: str = "zh") -> dict[str, str]:
    meta = SPECIALIST_MAP.get(capability) or {
        "agent": f"{capability}_agent",
        "title_zh": capability,
        "title_en": capability,
    }
    return {
        "agent": meta["agent"],
        "title": meta["title_zh"] if lang == "zh" else meta["title_en"],
    }


def run_specialist(
    capability: str,
    *,
    objective: str,
    context: dict[str, Any],
    tools: dict[str, ToolRunner],
    search: SearchRunner | None = None,
    allow_web: bool = False,
    required_fields: list[str] | None = None,
    lang: str = "zh",
    task_id: str | None = None,
    on_publish: PublishFn | None = None,
) -> dict[str, Any]:
    """Run one specialist TaskGraph: tool (+ optional search→browse)."""
    meta = _spec_meta(capability, lang)
    tid = task_id or f"spec_{capability}"
    graph = TaskGraph(
        graph_id=f"g_{meta['agent']}_{tid}",
        agent=meta["agent"],
        goal_ref=tid,
        nodes=[],
        max_replan_count=6,
        max_nodes=16,
    )

    # 1) local / API tool
    if capability in tools:
        graph.apply_replan(
            "specialist_tool",
            [
                ReplanOp(
                    op="add",
                    task_id="tool_1",
                    kind="tool_call",
                    payload={
                        "title": "调用工具" if lang == "zh" else "Call tool",
                        "tool": capability,
                        "args": context,
                        "objective": objective,
                    },
                    idempotency_key=f"{tid}:tool",
                    priority=90,
                )
            ],
        )

    # 2) optional web research via Search → Browse
    if allow_web and search is not None:
        graph.apply_replan(
            "specialist_web",
            [
                ReplanOp(
                    op="add",
                    task_id="web_1",
                    kind="search",
                    payload={
                        "title": "派发网络浏览代理" if lang == "zh" else "Dispatch web browse agent",
                        "capability": capability,
                        "objective": objective,
                        "args": context,
                        "required_fields": required_fields or [],
                        "budget": {"allow_web": True, "max_browse_tasks": 4},
                    },
                    depends_on=["tool_1"] if capability in tools else [],
                    idempotency_key=f"{tid}:web",
                    priority=70,
                )
            ],
        )

    graph.apply_replan(
        "specialist_merge",
        [
            ReplanOp(
                op="add",
                task_id="merge_1",
                kind="merge",
                payload={
                    "title": "汇总结论" if lang == "zh" else "Merge findings",
                    "objective": objective,
                },
                depends_on=[n.task_id for n in graph.nodes if n.task_id != "merge_1"],
                idempotency_key=f"{tid}:merge",
                priority=20,
            )
        ],
    )

    answers: dict[str, Any] = {}
    field_status: dict[str, str] = {f: "unknown" for f in (required_fields or [])}
    nested_boards: dict[str, dict[str, Any]] = {}

    def _publish(_node: TaskNode | None = None) -> None:
        if on_publish:
            board = graph_to_board(
                graph,
                label=meta["title"],
                children_by_id=nested_boards,
            )
            on_publish(board)

    def dispatch(node: TaskNode) -> Any:
        if node.kind == "tool_call":
            tool = node.payload.get("tool") or capability
            fn = tools.get(tool) if tool else None
            if not fn or not tool:
                return {"status": "failed", "error": f"no tool:{tool}"}
            out = fn(tool, {**(node.payload.get("args") or {}), **context})
            answers.update(out.get("answers") or {})
            for k, v in (out.get("field_status") or {}).items():
                field_status[k] = v
            # Prefer official browse hints from compliance tools
            hints = (out.get("answers") or {}).get("browse_hints") or {}
            if hints.get("seed_url"):
                context["seed_url"] = hints["seed_url"]
                if hints.get("allowed_domains"):
                    context["allowed_domains"] = hints["allowed_domains"]
            _publish(node)
            return {"status": "ok", "out": out}

        if node.kind == "search":
            if not search:
                return {"status": "failed", "error": "no search runner"}
            st = SearchTask(
                task_id=f"{tid}_search",
                capability=str(node.payload.get("capability") or capability),
                objective=str(node.payload.get("objective") or objective),
                context=dict(context),
                required_fields=list(node.payload.get("required_fields") or []),
                budget=node.payload.get("budget")
                or {"allow_web": True, "max_browse_tasks": 4},
            )
            sr = search(st)
            dump = sr.model_dump() if hasattr(sr, "model_dump") else dict(sr)
            answers.update(dump.get("answers") or {})
            for k, v in (dump.get("field_status") or {}).items():
                field_status[k] = v
            # Nest search / browse board under this node
            tb = (dump.get("metrics") or {}).get("task_board")
            if tb:
                nested_boards[node.task_id] = tb
            _publish(node)
            return {"status": dump.get("status") or "ok", "result": dump}

        if node.kind == "merge":
            _publish(node)
            return {"status": "ok", "answers": answers, "field_status": field_status}

        return {"status": "failed", "error": f"unknown kind {node.kind}"}

    def on_update(g: TaskGraph, node: TaskNode | None) -> None:
        _publish(node)

    AgentRuntime(graph, dispatch=dispatch, on_update=on_update).run()

    unknown = [k for k, v in field_status.items() if v == "unknown"]
    status = "ok"
    if any(n.status == TaskStatus.FAILED for n in graph.nodes):
        status = "failed"
    elif unknown:
        status = "partial"

    board = graph_to_board(graph, label=meta["title"], children_by_id=nested_boards)
    if on_publish:
        on_publish(board)

    return {
        "task_id": tid,
        "status": status,
        "capability": capability,
        "specialist": meta["agent"],
        "title": meta["title"],
        "answers": answers,
        "field_status": field_status,
        "task_board": board,
        "followups_suggested": [f"仍缺字段: {', '.join(unknown)}"] if unknown else [],
    }


def run_corridor_specialists(
    *,
    origin: str,
    destination: str,
    lang: str,
    tools: dict[str, ToolRunner],
    search: SearchRunner | None,
    use_demo: bool,
    on_publish: PublishFn | None,
    board_attach: Callable[[str, dict[str, Any]], None] | None = None,
    traveler_profile: dict[str, Any] | None = None,
    trip_end_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Dispatch roads / weather / visa specialists for a corridor trip."""
    from rv_tools.traveler_profile import immigration_args_from_profile, normalize_profile

    out: dict[str, dict[str, Any]] = {}
    profile = normalize_profile(traveler_profile)

    def _run(cap: str, objective: str, ctx: dict[str, Any], allow_web: bool) -> dict[str, Any]:
        def publish_child(child_board: dict[str, Any]) -> None:
            if board_attach:
                board_attach(cap, child_board)
            if on_publish:
                on_publish(child_board)

        return run_specialist(
            cap,
            objective=objective,
            context=ctx,
            tools=tools,
            search=search,
            allow_web=allow_web and not use_demo and search is not None,
            lang=lang,
            on_publish=publish_child,
        )

    roads_obj = (
        f"规划 {origin} → {destination} 的 RV 可行道路走廊与里程/时长"
        if lang == "zh"
        else f"Plan RV-feasible road corridor {origin} → {destination}"
    )
    out["route_maps"] = _run(
        "route_maps",
        roads_obj,
        {"origin": {"place": origin}, "destination": {"place": destination}},
        allow_web=False,
    )

    weather_obj = (
        f"核查走廊沿线天气风险（{origin} → {destination}）"
        if lang == "zh"
        else f"Check weather risks along {origin} → {destination}"
    )
    out["weather"] = _run(
        "weather",
        weather_obj,
        {"origin": {"place": origin}, "destination": {"place": destination}, "demo": use_demo},
        allow_web=False,
    )

    imm = immigration_args_from_profile(
        profile, destination=destination, trip_end_date=trip_end_date
    )
    who = profile.get("passport_identity") or imm.get("traveler_status") or "?"
    visa_obj = (
        f"核查入境/停留注意事项（身份：{who}；{imm.get('from_country')}→{imm.get('to_country')}）"
        if lang == "zh"
        else f"Check entry/stay notes (identity: {who}; {imm.get('from_country')}→{imm.get('to_country')})"
    )
    ctx = {
        **imm,
        "demo": True if use_demo else None,
        "border": {"from": imm.get("from_country"), "to": imm.get("to_country"), "mode": "land"},
    }
    # Domestic CA leisure still note ON→QC when both ends are Canada
    if imm.get("from_country") == "CA" and imm.get("to_country") == "CA":
        ctx["border"] = {"from": "ON", "to": "QC", "mode": "land"}
    out["immigration_stay"] = _run(
        "immigration_stay",
        visa_obj,
        ctx,
        allow_web=not use_demo,
    )
    return out
