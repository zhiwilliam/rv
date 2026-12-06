"""Fixed-memory promotion workflow: nominate → gate → human approve/reject."""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STORE = ROOT / "data" / "memory" / "promotions.json"

LEGAL_CAPS = frozenset({"immigration_stay", "health_insurance"})
PII_PATTERNS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN-ish
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class PromotionStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or DEFAULT_STORE)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("[]", encoding="utf-8")

    def _load(self) -> list[dict[str, Any]]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        items = self._load()
        if status:
            return [i for i in items if i.get("status") == status]
        return items

    def get(self, promotion_id: str) -> dict[str, Any] | None:
        for it in self._load():
            if it.get("promotion_id") == promotion_id:
                return it
        return None

    def upsert(self, item: dict[str, Any]) -> dict[str, Any]:
        items = self._load()
        for i, it in enumerate(items):
            if it.get("promotion_id") == item.get("promotion_id"):
                items[i] = item
                self._save(items)
                return item
        items.append(item)
        self._save(items)
        return item


def gate_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    """
    Apply minimum Gate rules before Fixed nomination can be approved.

    Returns {allowed: bool, reasons: [...], blocked: bool}.
    """
    reasons: list[str] = []
    content = str(candidate.get("content") or candidate.get("body") or "")
    agent = str(candidate.get("agent") or "planner")
    risk = str(candidate.get("risk_level") or "low")
    source_class = str(candidate.get("source_class") or "tool")
    capability_tags = [str(t) for t in (candidate.get("capability_tags") or [])]

    if any(rx.search(content) for rx in PII_PATTERNS):
        reasons.append("contains_possible_pii")
    if risk == "legal_sensitive" or any(t in LEGAL_CAPS for t in capability_tags):
        if source_class == "ugc":
            reasons.append("legal_sensitive_ugc_forbidden_for_fixed")
        reasons.append("legal_sensitive_requires_manual_extra_review")
    if candidate.get("kind") in ("site_playbook", "selector", "coordinates"):
        reasons.append("site_fragile_never_fixed")
    if not content.strip():
        reasons.append("empty_content")

    blocked = any(
        r
        in (
            "contains_possible_pii",
            "legal_sensitive_ugc_forbidden_for_fixed",
            "site_fragile_never_fixed",
            "empty_content",
        )
        for r in reasons
    )
    return {
        "allowed": not blocked,
        "blocked": blocked,
        "reasons": reasons,
        "agent": agent,
        "requires_human": True,  # Fixed always needs human for Phase 4
    }


def nominate(
    *,
    title: str,
    content: str,
    agent: str = "planner",
    risk_level: str = "low",
    source_class: str = "tool",
    capability_tags: list[str] | None = None,
    kind: str = "strategy_card",
    store: PromotionStore | None = None,
) -> dict[str, Any]:
    """Create a Fixed promotion nomination (pending human approval)."""
    store = store or PromotionStore()
    candidate = {
        "title": title,
        "content": content,
        "agent": agent,
        "risk_level": risk_level,
        "source_class": source_class,
        "capability_tags": capability_tags or [],
        "kind": kind,
    }
    gate = gate_candidate(candidate)
    pid = f"promo_{uuid.uuid4().hex[:10]}"
    item = {
        "promotion_id": pid,
        "status": "rejected" if gate["blocked"] else "pending",
        "created_at": _now(),
        "updated_at": _now(),
        "candidate": candidate,
        "gate": gate,
        "decision": None,
        "written_path": None,
    }
    if gate["blocked"]:
        item["decision"] = {
            "action": "auto_reject",
            "at": _now(),
            "by": "gate",
            "note": "; ".join(gate["reasons"]),
        }
    store.upsert(item)
    return item


def approve(
    promotion_id: str,
    *,
    approver: str = "human",
    note: str = "",
    store: PromotionStore | None = None,
    prompts_root: Path | None = None,
) -> dict[str, Any]:
    """Human approve → write markdown into agent prompts/system/promoted/."""
    store = store or PromotionStore()
    item = store.get(promotion_id)
    if not item:
        return {"ok": False, "error": "not_found"}
    if item.get("status") == "approved":
        return {"ok": True, "item": item, "note": "already_approved"}
    if item.get("gate", {}).get("blocked"):
        return {"ok": False, "error": "gate_blocked", "gate": item.get("gate")}

    cand = item.get("candidate") or {}
    agent = str(cand.get("agent") or "planner")
    root = prompts_root or (ROOT / "packages" / f"rv_agent_{agent}" / "prompts" / "system" / "promoted")
    # Fallback for planner/web package names
    if not root.parent.exists():
        alt = {
            "planner": ROOT / "packages" / "rv_agent_planner" / "prompts" / "system" / "promoted",
            "web": ROOT / "packages" / "rv_agent_web" / "prompts" / "system" / "promoted",
            "search": ROOT / "packages" / "rv_agent_search" / "prompts" / "system" / "promoted",
        }.get(agent)
        if alt:
            root = alt
    root.mkdir(parents=True, exist_ok=True)

    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(cand.get("title") or promotion_id).lower())[:40]
    version = time.strftime("%Y%m%d", time.gmtime())
    path = root / f"{slug}_{version}.md"
    body = "\n".join(
        [
            f"# {cand.get('title')}",
            "",
            f"<!-- promotion_id: {promotion_id} -->",
            f"<!-- approved_by: {approver} -->",
            f"<!-- approved_at: {_now()} -->",
            f"<!-- version: {version} -->",
            f"<!-- kind: {cand.get('kind')} -->",
            f"<!-- source_class: {cand.get('source_class')} -->",
            f"<!-- risk_level: {cand.get('risk_level')} -->",
            "",
            str(cand.get("content") or "").strip(),
            "",
            f"_Change note:_ {note or 'approved via rv memory-promote'}",
            "",
        ]
    )
    path.write_text(body, encoding="utf-8")

    item["status"] = "approved"
    item["updated_at"] = _now()
    item["written_path"] = str(path.resolve())
    item["decision"] = {
        "action": "approve",
        "at": _now(),
        "by": approver,
        "note": note,
    }
    store.upsert(item)
    return {"ok": True, "item": item, "written_path": item["written_path"]}


def reject(
    promotion_id: str,
    *,
    by: str = "human",
    note: str = "",
    store: PromotionStore | None = None,
) -> dict[str, Any]:
    store = store or PromotionStore()
    item = store.get(promotion_id)
    if not item:
        return {"ok": False, "error": "not_found"}
    item["status"] = "rejected"
    item["updated_at"] = _now()
    item["decision"] = {"action": "reject", "at": _now(), "by": by, "note": note}
    store.upsert(item)
    return {"ok": True, "item": item}
