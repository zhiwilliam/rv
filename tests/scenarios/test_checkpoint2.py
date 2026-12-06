from __future__ import annotations

from rv_host.checkpoint2 import run_checkpoint2


def test_checkpoint2_canvas_replan():
    report = run_checkpoint2()
    assert report["passed"] is True
    assert report["preferred_overnight"]["name"]
    assert report["replan_log"]
    assert report["route_summary"]["replanned"] is True
    assert report["report_path"]
