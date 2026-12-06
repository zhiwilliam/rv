from __future__ import annotations

from pathlib import Path

from rv_agent_web.memory_index import WebSkillIndex
from rv_agent_web.subgoals import (
    build_initial_subgoal_graph,
    detect_cookie_banner,
    replan_ops_for_observation,
)
from rv_contracts.browse import BrowseTask
from rv_contracts.graph import TaskStatus


def test_initial_subgoal_graph_with_extract():
    task = BrowseTask(
        browse_id="br_t1",
        start_url="https://example.com",
        goal="fill date 2026-07-01",
        extract_schema={"title": "string"},
    )
    g = build_initial_subgoal_graph(task)
    ids = [n.task_id for n in g.nodes]
    assert ids == ["sg_clear_obstacles", "sg_pursue_goal", "sg_extract", "sg_finish"]
    ready = g.ready_nodes()
    assert ready[0].task_id == "sg_clear_obstacles"


def test_cookie_replan_inserts_close_cookie():
    task = BrowseTask(browse_id="br_t2", start_url="https://example.com", goal="x")
    g = build_initial_subgoal_graph(task)
    # mark clear done so pursue is next
    g.get("sg_clear_obstacles").status = TaskStatus.OK
    plans = replan_ops_for_observation(
        g,
        page_text="We use cookies. Accept all cookies to continue.",
        page=None,
        current_subgoal_id="sg_pursue_goal",
        browse_id="br_t2",
    )
    assert any(r == "detected_cookie_banner" for r, _ in plans)
    for reason, ops in plans:
        g.apply_replan(reason, ops)
    assert g.get("sg_close_cookie") is not None
    assert "sg_close_cookie" in (g.get("sg_pursue_goal").depends_on or [])


def test_skill_index_seeds_and_retrieve(tmp_path: Path):
    idx = WebSkillIndex(tmp_path / "web_index.json")
    items = idx.retrieve(widget_guess="date_picker", query="calendar date", k=3)
    assert any(i.memory_id == "skill_date_picker_generic" for i in items)
    txt = idx.format_for_prompt(items)
    assert "date" in txt.lower()
    saved = idx.distill_site_playbook(
        domain="example.com",
        widget="date_picker",
        steps_summary=["filled input type=date", "verified value"],
        browse_id="br_x",
    )
    assert saved is not None
    plays = idx.store.search("web", "example.com", k=5, kind="site_playbook")
    assert any(p.memory_id.startswith("playbook_example") for p in plays)


def test_detect_cookie_banner_precision():
    assert detect_cookie_banner("We use cookies on this site")
    assert not detect_cookie_banner("Welcome to the cookbook section")
