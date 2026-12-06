from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from rv_contracts.graph import ReplanOp, TaskGraph, TaskNode
from rv_contracts.preferences import OvernightPreferences, PlannerOrchestration
from rv_contracts.search import SearchResult, SearchTask
from rv_llm import LLMClient, MockLLMClient
from rv_prompts import PromptRegistry
from rv_runtime import AgentRuntime
from rv_tools.specialists import run_specialist
from rv_tools.task_board import SPECIALIST_MAP, board_from_planner, graph_to_board


SearchRunner = Callable[[SearchTask], SearchResult]
ToolRunner = Callable[[str, dict[str, Any]], dict[str, Any]]


def _parse_json(text: str) -> dict[str, Any]:
    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            raise
        return json.loads(m.group(0))


class PlannerAgent:
    """
    L1 planner: LLM decides day splits & stop searches; tools only gather evidence.
    No hardcoded stop spacing / campsite lists.
    """

    def __init__(
        self,
        search: SearchRunner | None = None,
        tools: dict[str, ToolRunner] | None = None,
        llm: LLMClient | None = None,
        prompt_root: str | Path | None = None,
    ) -> None:
        self.search = search
        self.tools = tools or {}
        self.llm = llm
        root = Path(prompt_root) if prompt_root else Path(__file__).parent / "prompts"
        self.prompts = PromptRegistry(root)

    def plan(self, trip_brief: dict[str, Any]) -> dict[str, Any]:
        overnight = OvernightPreferences.model_validate(trip_brief.get("overnight") or {})
        results: dict[str, Any] = {}
        route_summary: dict[str, Any] | None = None
        day_legs: list[dict[str, Any]] = []
        open_questions: list[str] = []
        risk_notes: list[str] = []
        orchestration_revisions: list[dict[str, Any]] = []

        graph = TaskGraph(
            graph_id=f"g_plan_{trip_brief.get('trip_id', 'tmp')}",
            agent="planner",
            goal_ref=trip_brief.get("trip_id"),
            nodes=[],
            max_replan_count=12,
        )

        orch = self._orchestrate(
            trip_brief=trip_brief,
            overnight=overnight,
            route_summary=None,
            prior_results={},
        )
        orchestration_revisions.append(orch.model_dump())
        day_legs = [d.model_dump() for d in orch.day_legs]
        open_questions.extend(orch.open_questions)
        risk_notes.extend(orch.risk_notes)
        self._apply_orchestration_tasks(graph, orch, trip_brief)

        # If LLM returned nothing actionable, still ask rather than hardcode a plan
        if not graph.nodes and not open_questions:
            open_questions.append("规划器未能生成任务，请补充出行偏好或起终点细节")

        def dispatch(node: TaskNode) -> Any:
            nonlocal route_summary
            if node.kind == "ask_human":
                return {"status": "ok", "queued": True}
            if node.kind == "synthesize":
                return {"status": "ok", "day_legs": day_legs, "results_keys": list(results)}
            if node.kind == "specialist":
                # Dedicated specialist agent (weather / visa / roads / …)
                cap = str(node.payload.get("capability") or node.payload.get("tool") or "")
                allow_web = bool((node.payload.get("budget") or {}).get("allow_web"))
                if cap in ("immigration_stay", "health_insurance", "official_web_lookup"):
                    allow_web = True
                out = run_specialist(
                    cap,
                    objective=str(node.payload.get("objective") or node.payload.get("reason") or cap),
                    context={**trip_brief, **(node.payload.get("args") or {})},
                    tools=self.tools,
                    search=self.search,
                    allow_web=allow_web,
                    required_fields=list(node.payload.get("required_fields") or []),
                    lang=str(trip_brief.get("language") or trip_brief.get("lang") or "zh"),
                    task_id=node.task_id,
                )
                results[node.task_id] = out
                if cap == "route_maps" and out.get("status") == "ok":
                    route_summary = out.get("answers")
                return {"status": out.get("status"), "result": out}

            if node.kind == "tool_call":
                tool = node.payload.get("tool") or node.payload.get("capability")
                # Promote known specialist capabilities without mutating node.kind permanently
                if tool and str(tool) in SPECIALIST_MAP:
                    cap = str(tool)
                    allow_web = bool((node.payload.get("budget") or {}).get("allow_web"))
                    if cap in ("immigration_stay", "health_insurance", "official_web_lookup"):
                        allow_web = True
                    out = run_specialist(
                        cap,
                        objective=str(
                            node.payload.get("objective") or node.payload.get("reason") or cap
                        ),
                        context={**trip_brief, **(node.payload.get("args") or {})},
                        tools=self.tools,
                        search=self.search,
                        allow_web=allow_web,
                        required_fields=list(node.payload.get("required_fields") or []),
                        lang=str(trip_brief.get("language") or trip_brief.get("lang") or "zh"),
                        task_id=node.task_id,
                    )
                    results[node.task_id] = out
                    if cap == "route_maps" and out.get("status") == "ok":
                        route_summary = out.get("answers")
                    return {"status": out.get("status"), "result": out}
                fn = self.tools.get(tool) if tool else None
                if not fn or not tool:
                    return {"status": "failed", "error": f"no tool:{tool}"}
                args = dict(node.payload.get("args") or {})
                # Merge trip_brief for route_maps/weather that expect origin/destination
                merged = {**trip_brief, **args}
                out = fn(tool, merged)
                key = node.payload.get("result_key") or node.task_id
                status = self._status_from_tool(out)
                results[key] = {
                    "task_id": node.task_id,
                    "status": status,
                    "tool": tool,
                    "capability": tool,
                    "answers": out.get("answers") or {},
                    "field_status": out.get("field_status") or {},
                    "reason": node.payload.get("reason"),
                }
                if tool == "route_maps" and status == "ok":
                    route_summary = out.get("answers")
                return {"status": status, "result": results[key]}

            if node.kind == "search":
                if not self.search:
                    return {"status": "failed", "error": "no search"}
                cap = node.payload.get("capability") or "generic"
                budget = node.payload.get("budget") or {
                    "allow_web": True,
                    "max_browse_tasks": 2,
                }
                # Legal / official lookups should be allowed to browse by default
                if cap in ("immigration_stay", "health_insurance", "official_web_lookup"):
                    budget = {**budget, "allow_web": True, "max_browse_tasks": max(2, int(budget.get("max_browse_tasks") or 0))}
                st = SearchTask(
                    task_id=node.task_id,
                    capability=cap,
                    objective=node.payload.get("objective") or f"Gather {cap}",
                    context={**trip_brief, **(node.payload.get("args") or {})},
                    required_fields=list(node.payload.get("required_fields") or []),
                    budget=budget,
                )
                sr = self.search(st)
                results[node.task_id] = sr.model_dump()
                return {"status": sr.status, "result": results[node.task_id]}

            return {"status": "failed", "error": f"unknown kind {node.kind}"}

        def replan(graph: TaskGraph, node: TaskNode, result: Any):
            nonlocal day_legs, open_questions, risk_notes, route_summary
            if not isinstance(result, dict):
                return None
            # After route becomes available, ask LLM to refine day legs + stop searches once
            if (
                node.payload.get("tool") == "route_maps"
                and result.get("status") == "ok"
                and route_summary
                and not any(n.task_id.startswith("rv_") for n in graph.nodes)
                and not any(n.task_id.startswith("day_") for n in graph.nodes)
            ):
                orch2 = self._orchestrate(
                    trip_brief=trip_brief,
                    overnight=overnight,
                    route_summary=route_summary,
                    prior_results=results,
                )
                orchestration_revisions.append(orch2.model_dump())
                if orch2.day_legs:
                    day_legs = [d.model_dump() for d in orch2.day_legs]
                open_questions.extend(orch2.open_questions)
                risk_notes.extend(orch2.risk_notes)
                ops = self._orchestration_to_ops(orch2, trip_brief, skip_existing=graph)
                if ops:
                    return [("llm_replan_after_route", ops)]
            # Tool failure → let LLM suggest recovery once per task
            if result.get("status") not in ("ok",) and node.kind == "tool_call":
                fail_key = f"recover_{node.task_id}"
                if graph.get(fail_key) or graph.get(f"ask_{node.task_id}"):
                    return None
                orch3 = self._orchestrate(
                    trip_brief={
                        **trip_brief,
                        "_last_failure": {
                            "task_id": node.task_id,
                            "tool": node.payload.get("tool"),
                            "result": result,
                        },
                    },
                    overnight=overnight,
                    route_summary=route_summary,
                    prior_results=results,
                )
                orchestration_revisions.append(orch3.model_dump())
                open_questions.extend(orch3.open_questions)
                ops = self._orchestration_to_ops(orch3, trip_brief, skip_existing=graph)
                # Limit recovery adds
                ops = [o for o in ops if o.op == "add"][:3]
                if ops:
                    return [("llm_recover_after_failure", ops)]
                if orch3.open_questions:
                    return [
                        (
                            "ask_after_failure",
                            [
                                ReplanOp(
                                    op="add",
                                    task_id=f"ask_{node.task_id}",
                                    kind="ask_human",
                                    payload={"prompt": orch3.open_questions[0]},
                                    idempotency_key=f"ask_{node.task_id}",
                                    priority=90,
                                )
                            ],
                        )
                    ]
            return None

        AgentRuntime(graph, dispatch=dispatch, replan=replan).run()

        status = "draft"
        if route_summary and (route_summary.get("routes") or []):
            status = "feasible" if not open_questions else "needs_user_input"

        task_graph = graph_to_board(
            graph,
            label="编排 AI（规划器）",
            children_by_id={
                tid: (val.get("task_board") or (val.get("metrics") or {}).get("task_board"))
                for tid, val in results.items()
                if isinstance(val, dict)
                and (val.get("task_board") or (val.get("metrics") or {}).get("task_board"))
            },
        )
        plan_out = {
            "trip_id": trip_brief.get("trip_id"),
            "status": status,
            "overnight": overnight.model_dump(),
            "route": route_summary,
            "day_legs": day_legs,
            "capability_results": results,
            "open_questions": list(dict.fromkeys(open_questions)),
            "risk_notes": list(dict.fromkeys(risk_notes)),
            "orchestration_revisions": orchestration_revisions,
            "graph_revision": graph.revision,
            "replan_log": [e.model_dump() for e in graph.replan_log],
            "task_graph": task_graph,
            "task_board": task_graph,
        }
        # Ensure nested boards from specialists / search are attached
        plan_out["task_board"] = board_from_planner(plan_out)
        return plan_out

    def _tool_catalog(self) -> list[dict[str, str]]:
        catalog = []
        for name in self.tools:
            catalog.append({"tool": name, "kind": "tool_call"})
        catalog.append({"tool": "search_agent", "kind": "search"})
        catalog.append({"tool": "ask_human", "kind": "ask_human"})
        return catalog

    def _orchestrate(
        self,
        *,
        trip_brief: dict[str, Any],
        overnight: OvernightPreferences,
        route_summary: dict[str, Any] | None,
        prior_results: dict[str, Any],
    ) -> PlannerOrchestration:
        prompt = self.prompts.render(
            "templates/orchestrate.v1.md",
            {
                "trip_brief": trip_brief,
                "overnight": overnight.model_dump(),
                "route_summary": route_summary or {},
                "tool_catalog": self._tool_catalog(),
                "prior_results": {
                    k: {
                        "status": v.get("status"),
                        "tool": v.get("tool"),
                        "field_status": v.get("field_status"),
                        "answers_preview": _preview_answers(v.get("answers")),
                    }
                    for k, v in prior_results.items()
                },
            },
        )
        llm = self.llm
        if llm is None:
            # Prefer configured client; tests inject MockLLMClient
            try:
                from pathlib import Path as P

                from rv_llm import LLMClient as LC

                root = P(__file__).resolve().parents[2]
                llm = LC.from_yaml(root / "config" / "llm.yaml")
            except Exception:  # noqa: BLE001
                llm = MockLLMClient({"planner": json.dumps(_minimal_orchestration(trip_brief))})

        try:
            resp = llm.chat("planner", [{"role": "user", "content": prompt}])
            data = _parse_json(resp.content)
            return PlannerOrchestration.model_validate(data)
        except Exception:  # noqa: BLE001
            # Last resort: still not a campsite list — only ask / fetch route
            return PlannerOrchestration.model_validate(_minimal_orchestration(trip_brief))

    def _apply_orchestration_tasks(
        self, graph: TaskGraph, orch: PlannerOrchestration, trip_brief: dict[str, Any]
    ) -> None:
        ops = self._orchestration_to_ops(orch, trip_brief, skip_existing=None)
        if ops:
            graph.apply_replan("llm_initial_orchestration", ops)

    def _orchestration_to_ops(
        self,
        orch: PlannerOrchestration,
        trip_brief: dict[str, Any],
        skip_existing: TaskGraph | None,
    ) -> list[ReplanOp]:
        ops: list[ReplanOp] = []
        for t in orch.tasks:
            task_id = str(t.get("task_id") or "")
            if not task_id:
                continue
            if skip_existing and skip_existing.get(task_id):
                continue
            kind = str(t.get("kind") or "tool_call")
            tool = t.get("tool") or t.get("capability")
            # Weather / roads / visa → specialist agent nodes
            if tool and str(tool) in SPECIALIST_MAP and kind == "tool_call":
                kind = "specialist"
            payload: dict[str, Any] = {
                "tool": tool,
                "capability": t.get("capability") or tool,
                "args": t.get("args") or {},
                "reason": t.get("reason") or "",
                "objective": t.get("objective") or t.get("reason") or "",
                "required_fields": t.get("required_fields") or [],
                "result_key": t.get("result_key") or task_id,
                "title": (
                    SPECIALIST_MAP[str(tool)]["title_zh"]
                    if tool and str(tool) in SPECIALIST_MAP
                    else None
                ),
                "budget": t.get("budget") or {},
            }
            if payload["title"] is None:
                payload.pop("title")
            # For route/weather, empty args → use trip_brief fields via merge in dispatch
            ops.append(
                ReplanOp(
                    op="add",
                    task_id=task_id,
                    kind=kind,
                    payload=payload,
                    depends_on=list(t.get("depends_on") or []),
                    priority=int(t.get("priority") or 50),
                    idempotency_key=str(t.get("idempotency_key") or f"{trip_brief.get('trip_id')}:{task_id}"),
                )
            )
        for q in orch.open_questions:
            qid = f"ask_{abs(hash(q)) % 10_000}"
            if skip_existing and skip_existing.get(qid):
                continue
            ops.append(
                ReplanOp(
                    op="add",
                    task_id=qid,
                    kind="ask_human",
                    payload={"prompt": q},
                    idempotency_key=qid,
                    priority=40,
                )
            )
        return ops

    @staticmethod
    def _status_from_tool(out: dict[str, Any]) -> str:
        fs = out.get("field_status") or {}
        if any(v == "found" for v in fs.values()):
            return "ok"
        if any(v == "unknown" for v in fs.values()):
            return "failed"
        return "partial"


def _preview_answers(answers: Any, limit: int = 800) -> Any:
    raw = json.dumps(answers, ensure_ascii=False) if not isinstance(answers, str) else answers
    if len(raw) <= limit:
        return answers
    if isinstance(answers, dict):
        slim = dict(answers)
        if "routes" in slim and isinstance(slim["routes"], list) and slim["routes"]:
            r0 = dict(slim["routes"][0])
            r0.pop("overview_polyline", None)
            slim["routes"] = [r0]
        if "places" in slim and isinstance(slim["places"], list):
            slim["places"] = slim["places"][:5]
        return slim
    return raw[:limit] + "…"


def _minimal_orchestration(trip_brief: dict[str, Any]) -> dict[str, Any]:
    """Safe fallback: request route only + ask user — never invent stop list."""
    return {
        "thought": "LLM unavailable or invalid JSON; request route evidence and user clarification",
        "day_legs": [],
        "tasks": [
            {
                "task_id": "route_1",
                "kind": "tool_call",
                "tool": "route_maps",
                "args": {},
                "depends_on": [],
                "priority": 100,
                "reason": "need route corridor before overnight planning",
            }
        ],
        "open_questions": [
            "请确认每天最多驾驶时长、最晚到达时间，以及是否必须 full hookup / 可否野营"
        ],
        "risk_notes": ["planner_llm_fallback"],
    }
