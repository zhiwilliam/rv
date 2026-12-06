"""rv_agent_web — L3 reusable web agent."""

from rv_agent_web.agent import WebAgent
from rv_agent_web.effect import screenshot_l0_diff, screenshot_l1_bbox
from rv_agent_web.memory_index import WebSkillIndex
from rv_agent_web.session import DEFAULT_SESSIONS, BrowseSession, SessionRegistry

__all__ = [
    "WebAgent",
    "WebSkillIndex",
    "screenshot_l0_diff",
    "screenshot_l1_bbox",
    "BrowseSession",
    "SessionRegistry",
    "DEFAULT_SESSIONS",
]
