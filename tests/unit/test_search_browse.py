from __future__ import annotations

from rv_agent_search import SearchAgent
from rv_contracts.browse import BrowseResult, BrowseTask
from rv_contracts.search import SearchTask


def test_search_dispatches_browse():
    calls = {"n": 0}

    def browse(task: BrowseTask) -> BrowseResult:
        calls["n"] += 1
        assert task.start_url.startswith("http")
        return BrowseResult(
            browse_id=task.browse_id,
            status="ok",
            extracted={"title": "Demo"},
            final_url=task.start_url,
        )

    agent = SearchAgent(browse=browse, tools={})
    result = agent.run(
        SearchTask(
            task_id="s1",
            capability="generic",
            objective="get page title",
            required_fields=["title"],
            context={"seed_url": "http://127.0.0.1/demo"},
            budget={"allow_web": True},
        )
    )
    assert calls["n"] == 1
    assert result.status == "ok"
    assert result.answers.get("title") == "Demo"
    assert result.metrics.get("browse_tasks_used") == 1
