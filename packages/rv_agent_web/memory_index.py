"""L3 widget skills + site playbooks (Index memory)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rv_contracts.memory import MemoryItem
from rv_memory import JsonIndexStore

SEED_SKILLS: list[dict[str, Any]] = [
    {
        "memory_id": "skill_date_picker_generic",
        "agent": "web",
        "kind": "widget_skill",
        "title": "Generic date picker",
        "capability_tags": ["date_picker", "widget"],
        "content": {
            "widget": "date_picker",
            "procedure": [
                "Prefer input[type=date] or aria date field: fill ISO YYYY-MM-DD then Tab",
                "Else click the date field and wait for calendar panel (verify effect)",
                "Navigate month if needed, click day, confirm input shows the date",
                "Never spam the same pixel if panel did not open",
            ],
            "dom_shortcuts": ["input[type=date]", "input[aria-label*=date i]"],
        },
        "score": {"success_count": 1},
        "provenance": {"source": "seed", "source_class": "tool"},
    },
    {
        "memory_id": "skill_cookie_banner",
        "agent": "web",
        "kind": "widget_skill",
        "title": "Cookie / consent banner",
        "capability_tags": ["cookie", "modal", "widget"],
        "content": {
            "widget": "cookie_banner",
            "procedure": [
                "Look for Accept / Agree / 同意 / OK buttons",
                "Click once; verify banner gone via screenshot diff",
                "If overlay blocks page, escalate after 2 fails",
            ],
            "selector_hints": [
                "button:has-text('Accept')",
                "button:has-text('Agree')",
                "#onetrust-accept-btn-handler",
            ],
        },
        "score": {"success_count": 1},
        "provenance": {"source": "seed", "source_class": "tool"},
    },
    {
        "memory_id": "skill_select_dropdown",
        "agent": "web",
        "kind": "widget_skill",
        "title": "Select / dropdown",
        "capability_tags": ["select", "widget"],
        "content": {
            "widget": "select",
            "procedure": [
                "Prefer native <select>: use select_option by label/value",
                "Custom dropdown: open → wait panel → click option → verify text",
            ],
        },
        "score": {"success_count": 0},
        "provenance": {"source": "seed", "source_class": "tool"},
    },
]


def default_index_path() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "memory_index" / "web_index.json"


class WebSkillIndex:
    def __init__(self, path: str | Path | None = None) -> None:
        self.store = JsonIndexStore(path or default_index_path())
        self.ensure_seeds()

    def ensure_seeds(self) -> None:
        existing = {it.memory_id for it in self.store.search("web", "", k=200)}
        # empty query may return nothing with old logic — load raw
        raw_ids = set()
        try:
            import json

            raw_ids = {x.get("memory_id") for x in json.loads(self.store.path.read_text(encoding="utf-8"))}
        except Exception:  # noqa: BLE001
            raw_ids = existing
        for skill in SEED_SKILLS:
            if skill["memory_id"] not in raw_ids:
                self.store.upsert(MemoryItem.model_validate(skill))

    def retrieve(
        self,
        *,
        domain: str = "",
        widget_guess: str = "",
        query: str = "",
        k: int = 4,
    ) -> list[MemoryItem]:
        tags = []
        if widget_guess and widget_guess != "unknown":
            tags.append(widget_guess)
        q_parts = [query, domain, widget_guess]
        q = " ".join(p for p in q_parts if p).strip() or "widget"
        items = self.store.search("web", q, k=k, tags=tags or None)
        if len(items) < k:
            more = self.store.search("web", widget_guess or "widget", k=k, kind="widget_skill")
            seen = {i.memory_id for i in items}
            for m in more:
                if m.memory_id not in seen:
                    items.append(m)
                if len(items) >= k:
                    break
        # site playbooks for domain
        if domain:
            plays = self.store.search("web", domain, k=2, kind="site_playbook")
            seen = {i.memory_id for i in items}
            for p in plays:
                if p.memory_id not in seen:
                    items.append(p)
        return items[:k]

    def format_for_prompt(self, items: list[MemoryItem]) -> str:
        if not items:
            return "(none)"
        lines = []
        for it in items:
            proc = (it.content or {}).get("procedure") or []
            lines.append(f"- [{it.kind}] {it.title}: " + " → ".join(str(x) for x in proc[:4]))
        return "\n".join(lines)

    def distill_site_playbook(
        self,
        *,
        domain: str,
        widget: str,
        steps_summary: list[str],
        browse_id: str,
    ) -> MemoryItem | None:
        if not domain or not steps_summary:
            return None
        # Redact: only heuristics, no user data / coords
        clean = [s for s in steps_summary if s and "password" not in s.lower()][:6]
        mid = f"playbook_{domain.replace('.', '_')}_{widget}"[:80]
        item = MemoryItem(
            memory_id=mid,
            agent="web",
            kind="site_playbook",
            title=f"{domain} / {widget}",
            capability_tags=[widget, domain, "playbook"],
            content={
                "domain": domain,
                "widget": widget,
                "procedure": clean,
            },
            score={"success_count": 1},
            provenance={
                "source": "distill",
                "source_class": "tool",
                "browse_id": browse_id,
            },
        )
        saved = self.store.upsert(item)
        self.store.bump_success(saved.memory_id)
        return saved

    def note_skill_success(self, memory_id: str) -> None:
        self.store.bump_success(memory_id)


def domain_of(url: str) -> str:
    return urlparse(url).hostname or ""
