from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class BrowseSession:
    browse_id: str
    task: dict[str, Any]
    playwright: Any = None
    browser: Any = None
    context: Any = None
    page: Any = None
    history: list[dict[str, Any]] = field(default_factory=list)
    extracted: dict[str, Any] = field(default_factory=dict)
    graph: Any = None  # TaskGraph
    current_subgoal_id: str | None = None
    fail_streak: int = 0
    unchanged: int = 0
    escalations: int = 0
    step: int = 0
    status: str = "running"


class SessionRegistry:
    """In-process pause/resume handles for L3 (login / human assist)."""

    def __init__(self) -> None:
        self._sessions: dict[str, BrowseSession] = {}

    def put(self, session: BrowseSession) -> None:
        self._sessions[session.browse_id] = session

    def get(self, browse_id: str) -> BrowseSession | None:
        return self._sessions.get(browse_id)

    def pop(self, browse_id: str) -> BrowseSession | None:
        return self._sessions.pop(browse_id, None)

    def close(self, browse_id: str) -> None:
        s = self.pop(browse_id)
        if not s:
            return
        try:
            if s.browser:
                s.browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if s.playwright:
                s.playwright.stop()
        except Exception:  # noqa: BLE001
            pass


DEFAULT_SESSIONS = SessionRegistry()
