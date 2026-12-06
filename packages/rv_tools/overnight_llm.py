"""LLM soft re-rank of overnight candidates (after hard eligibility filters)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from rv_contracts.preferences import OvernightPreferences
from rv_llm import LLMClient, MockLLMClient
from rv_prompts import PromptRegistry


def _parse_json(text: str) -> dict[str, Any]:
    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            raise
        return json.loads(m.group(0))


def _candidate_id(c: dict[str, Any], index: int) -> str:
    raw = c.get("id") or c.get("name") or f"cand_{index}"
    return str(raw)


def _slim_for_llm(candidates: list[dict[str, Any]], *, limit: int = 12) -> list[dict[str, Any]]:
    slim: list[dict[str, Any]] = []
    for i, c in enumerate(candidates[:limit]):
        slim.append(
            {
                "id": _candidate_id(c, i),
                "name": c.get("name"),
                "category": c.get("category"),
                "distance_km": c.get("distance_km"),
                "score": c.get("score"),
                "score_reasons": (c.get("score_reasons") or [])[:6],
                "hookup_hints": c.get("hookup_hints") or [],
                "electricity": c.get("electricity"),
                "water": c.get("water"),
                "sewer_dump": c.get("sewer_dump"),
                "price": c.get("price"),
                "bears_wildlife": c.get("bears_wildlife"),
                "reviews_summary": (str(c.get("reviews_summary") or ""))[:180],
                "provider": c.get("provider"),
                "rating": c.get("rating"),
            }
        )
    return slim


def _default_llm() -> LLMClient | None:
    try:
        root = Path(__file__).resolve().parents[2]
        return LLMClient.from_yaml(root / "config" / "llm.yaml")
    except Exception:  # noqa: BLE001
        return None


def llm_rerank_overnight(
    candidates: list[dict[str, Any]],
    prefs: OvernightPreferences,
    *,
    llm: LLMClient | MockLLMClient | None = None,
    context: dict[str, Any] | None = None,
    prompt_root: str | Path | None = None,
) -> dict[str, Any]:
    """
    Soft re-rank eligible overnight candidates via LLM.

    Returns:
      {
        applied: bool,
        mode: llm|passthrough|error,
        thought, top_pick, tradeoffs,
        candidates: reordered list with llm_rank / llm_rationale,
        error?: str
      }
    """
    if not candidates:
        return {
            "applied": False,
            "mode": "passthrough",
            "candidates": [],
            "thought": "",
            "top_pick": None,
            "tradeoffs": [],
        }

    # Stable ids for this pass
    indexed = []
    by_id: dict[str, dict[str, Any]] = {}
    for i, c in enumerate(candidates):
        cid = _candidate_id(c, i)
        row = {**c, "_rerank_id": cid}
        indexed.append(row)
        by_id[cid] = row

    client = llm
    if client is None:
        client = _default_llm()
    if client is None:
        return {
            "applied": False,
            "mode": "passthrough",
            "candidates": candidates,
            "thought": "",
            "top_pick": None,
            "tradeoffs": [],
            "error": "no llm client",
        }

    root = Path(prompt_root) if prompt_root else Path(__file__).resolve().parents[1] / "rv_agent_planner" / "prompts"
    prompts = PromptRegistry(root)
    slim = _slim_for_llm(indexed)
    try:
        prompt = prompts.render(
            "templates/overnight_rerank.v1.md",
            {
                "overnight": prefs.model_dump(),
                "context": context or {},
                "candidates": slim,
            },
        )
        resp = client.chat("planner", [{"role": "user", "content": prompt}])
        data = _parse_json(resp.content)
    except Exception as exc:  # noqa: BLE001
        return {
            "applied": False,
            "mode": "error",
            "candidates": candidates,
            "thought": "",
            "top_pick": None,
            "tradeoffs": [],
            "error": str(exc)[:300],
        }

    ordered_ids = [str(x) for x in (data.get("ordered_ids") or []) if str(x) in by_id]
    rationales = data.get("rationales") or {}
    if not isinstance(rationales, dict):
        rationales = {}

    # Keep any eligible candidates the model dropped, appended in original score order
    remaining = [c["_rerank_id"] for c in indexed if c["_rerank_id"] not in set(ordered_ids)]
    final_ids = ordered_ids + remaining

    out_rows: list[dict[str, Any]] = []
    for rank, cid in enumerate(final_ids, start=1):
        row = dict(by_id[cid])
        rationale = str(rationales.get(cid) or "").strip()
        row["llm_rank"] = rank
        row["llm_rationale"] = "".join(
            ch if ch >= " " or ch in "\t" else " " for ch in rationale
        ).strip()
        # Soft blend: keep rule score, add small rank bonus for display sort stability
        base = float(row.get("score") or 0)
        row["score_rule"] = base
        row["score"] = round(min(100.0, base + max(0, 8 - rank)), 1)
        reasons = list(row.get("score_reasons") or [])
        reasons.append(f"llm_rank={rank}")
        if rationale:
            reasons.append("llm_rationale")
        row["score_reasons"] = reasons
        row.pop("_rerank_id", None)
        out_rows.append(row)

    top_pick = data.get("top_pick")
    if top_pick is not None and str(top_pick) not in by_id:
        top_pick = out_rows[0].get("id") or out_rows[0].get("name") if out_rows else None

    return {
        "applied": True,
        "mode": "llm",
        "thought": str(data.get("thought") or ""),
        "top_pick": top_pick,
        "tradeoffs": list(data.get("tradeoffs") or []),
        "candidates": out_rows,
    }
