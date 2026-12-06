from __future__ import annotations

from rv_agent_web.agent import WebAgent


def test_iso_date_rejects_placeholder():
    assert WebAgent._is_iso_date("2026-07-01")
    assert not WebAgent._is_iso_date("yyyy-mm-dd")
    assert not WebAgent._is_iso_date("2026-13-01")
    assert not WebAgent._is_iso_date("")


def test_resolve_iso_prefers_goal_over_placeholder():
    from rv_contracts.browse import BrowseTask
    from rv_agent_web.session import BrowseSession

    agent = WebAgent(verify_with_vl=False)
    task = BrowseTask(
        browse_id="t",
        start_url="http://127.0.0.1/demo/date",
        goal="把出发日期填成 2026-07-01 然后 finish",
    )
    session = BrowseSession(browse_id="t", task=task.model_dump())
    assert agent._resolve_iso_date(task, session, "yyyy-mm-dd") == "2026-07-01"
    assert agent._resolve_iso_date(task, session, "2026-07-01") == "2026-07-01"
