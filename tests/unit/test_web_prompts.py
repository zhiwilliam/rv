from __future__ import annotations

from pathlib import Path

from rv_agent_web import WebAgent
from rv_prompts import PromptRegistry


def test_web_prompts_render():
    root = Path(__file__).resolve().parents[2] / "packages" / "rv_agent_web" / "prompts"
    reg = PromptRegistry(root)
    text = reg.render(
        "templates/react_step.v1.md",
        {
            "goal": "open page",
            "extract_schema": {},
            "allowed_actions": ["click", "finish"],
            "history": [],
            "page_text": "hello",
            "page_url": "https://example.com",
            "fixed_memory": "no passwords",
            "human_hints": {},
            "last_effect": {},
            "current_subgoal": {"id": "sg_pursue_goal"},
            "retrieved_skills": "(none)",
        },
    )
    assert "open page" in text
    assert "expected_effect" in text


def test_web_agent_loads_prompts():
    agent = WebAgent(verify_with_vl=False)
    assert "密码" in agent.fixed_memory or "password" in agent.fixed_memory.lower()
