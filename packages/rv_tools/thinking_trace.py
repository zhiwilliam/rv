"""Build UI-facing thinking traces from planner / trip results."""

from __future__ import annotations

from typing import Any

from rv_tools.i18n import normalize_lang


def thinking_from_corridor(plan: dict[str, Any], lang: str = "zh") -> dict[str, Any]:
    lang = normalize_lang(lang)
    block = plan.get("thinking") or {}
    steps = list(block.get("steps") or [])
    return {
        "label": block.get("label") or ("思考过程" if lang == "zh" else "Thinking"),
        "steps": steps,
        "open": True,
    }


def thinking_from_planner(plan: dict[str, Any], lang: str = "zh") -> dict[str, Any]:
    """Extract orchestration thoughts + task outcomes for /plan replies."""
    lang = normalize_lang(lang)
    steps: list[dict[str, Any]] = []
    for i, rev in enumerate(plan.get("orchestration_revisions") or [], start=1):
        thought = (rev or {}).get("thought") or ""
        if thought:
            steps.append(
                {
                    "kind": "llm",
                    "title": (f"编排思考 #{i}" if lang == "zh" else f"Orchestration thought #{i}"),
                    "detail": thought,
                }
            )
        for leg in (rev or {}).get("day_legs") or []:
            rationale = leg.get("rationale") or ""
            if rationale:
                steps.append(
                    {
                        "kind": "day",
                        "title": (
                            f"日切分 D{leg.get('day_index')}: {leg.get('from_label')} → {leg.get('to_label')}"
                            if lang == "zh"
                            else f"Day leg D{leg.get('day_index')}: {leg.get('from_label')} → {leg.get('to_label')}"
                        ),
                        "detail": rationale,
                    }
                )
        for task in (rev or {}).get("tasks") or []:
            reason = task.get("reason") or task.get("tool") or task.get("kind")
            steps.append(
                {
                    "kind": "task",
                    "title": f"{task.get('task_id') or 'task'} · {task.get('tool') or task.get('kind')}",
                    "detail": str(reason),
                }
            )

    for key, val in (plan.get("capability_results") or {}).items():
        status = val.get("status")
        tool = val.get("tool") or val.get("capability") or key
        steps.append(
            {
                "kind": "tool",
                "title": f"{tool} → {status}",
                "detail": (val.get("reason") or key),
            }
        )

    for q in plan.get("open_questions") or []:
        steps.append(
            {
                "kind": "question",
                "title": "待确认" if lang == "zh" else "Open question",
                "detail": str(q),
            }
        )
    for r in plan.get("risk_notes") or []:
        steps.append(
            {
                "kind": "risk",
                "title": "风险" if lang == "zh" else "Risk",
                "detail": str(r),
            }
        )

    return {
        "label": "思考过程" if lang == "zh" else "Thinking",
        "steps": steps,
        "open": True,
    }
