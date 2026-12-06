from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from rv_contracts.memory import MemoryItem


class DynamicStore:
    """Session/task scratchpad (in-memory + optional disk)."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    def key(self, agent: str, session_id: str, task_id: str = "") -> str:
        return f"{agent}:{session_id}:{task_id}"

    def set(self, agent: str, session_id: str, task_id: str, payload: dict[str, Any]) -> None:
        self._data[self.key(agent, session_id, task_id)] = payload

    def get(self, agent: str, session_id: str, task_id: str = "") -> dict[str, Any]:
        return dict(self._data.get(self.key(agent, session_id, task_id), {}))

    def append_list(
        self, agent: str, session_id: str, task_id: str, field: str, item: Any
    ) -> None:
        cur = self.get(agent, session_id, task_id)
        lst = list(cur.get(field) or [])
        lst.append(item)
        cur[field] = lst
        self.set(agent, session_id, task_id, cur)


class JsonIndexStore:
    """Minimal keyword index for Phase 0 (swap for vector DB later)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("[]", encoding="utf-8")

    def _load(self) -> list[dict[str, Any]]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def add(self, item: MemoryItem) -> MemoryItem:
        items = self._load()
        data = item.model_dump()
        if not data.get("memory_id"):
            data["memory_id"] = f"mem_{uuid.uuid4().hex[:10]}"
        items.append(data)
        self._save(items)
        return MemoryItem.model_validate(data)

    def search(
        self,
        agent: str,
        query: str,
        k: int = 5,
        *,
        kind: str | None = None,
        tags: list[str] | None = None,
    ) -> list[MemoryItem]:
        q = query.lower()
        tagset = {t.lower() for t in (tags or [])}
        scored: list[tuple[float, dict[str, Any]]] = []
        for it in self._load():
            if it.get("agent") != agent:
                continue
            if kind and it.get("kind") != kind:
                continue
            it_tags = {str(t).lower() for t in (it.get("capability_tags") or [])}
            if tagset and not tagset.intersection(it_tags):
                continue
            blob = json.dumps(it, ensure_ascii=False).lower()
            score = float(sum(1 for token in q.split() if token and token in blob))
            # Prefer recently successful skills
            bonus = float((it.get("score") or {}).get("success_count") or 0) * 0.1
            last = (it.get("score") or {}).get("last_success_at")
            if last:
                bonus += 0.5
            if score or (not q.strip() and (not kind or it.get("kind") == kind)):
                scored.append((score + bonus, it))
        scored.sort(key=lambda x: -x[0])
        return [MemoryItem.model_validate(x[1]) for x in scored[:k]]

    def bump_success(self, memory_id: str) -> None:
        items = self._load()
        for it in items:
            if it.get("memory_id") == memory_id:
                sc = dict(it.get("score") or {})
                sc["success_count"] = int(sc.get("success_count") or 0) + 1
                sc["last_success_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                it["score"] = sc
                self._save(items)
                return

    def upsert(self, item: MemoryItem) -> MemoryItem:
        """Replace by memory_id if present, else append."""
        items = self._load()
        data = item.model_dump()
        if not data.get("memory_id"):
            data["memory_id"] = f"mem_{uuid.uuid4().hex[:10]}"
        for i, it in enumerate(items):
            if it.get("memory_id") == data["memory_id"]:
                items[i] = data
                self._save(items)
                return MemoryItem.model_validate(data)
        items.append(data)
        self._save(items)
        return MemoryItem.model_validate(data)


# Fixed promotion workflow (Phase 4)
from rv_memory.promotion import (  # noqa: E402
    PromotionStore,
    approve,
    gate_candidate,
    nominate,
    reject,
)
