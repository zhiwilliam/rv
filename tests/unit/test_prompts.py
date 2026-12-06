from pathlib import Path

from rv_prompts import PromptRegistry


def test_prompt_render():
    root = Path(__file__).resolve().parents[2] / "packages" / "rv_agent_web" / "prompts"
    reg = PromptRegistry(root)
    text = reg.render(
        "templates/react_step.v1.md",
        {
            "goal": "open example",
            "extract_schema": {},
            "allowed_actions": ["click", "finish"],
            "history": [],
            "page_text": "hello",
            "page_url": "https://example.com",
            "fixed_memory": "rules",
            "human_hints": {},
            "last_effect": {},
            "current_subgoal": {"id": "sg_pursue_goal", "title": "Pursue"},
            "retrieved_skills": "- date picker",
        },
    )
    assert "open example" in text
    assert "hello" in text
