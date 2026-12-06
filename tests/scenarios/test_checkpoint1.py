import pytest

pytest.importorskip("playwright")

from rv_host.checkpoint1 import run_checkpoint1


def test_checkpoint1_login_pause_resume():
    report = run_checkpoint1(port=8792, headless=True)
    assert report["passed"] is True
    assert report["pause_status"] == "paused_for_login"
    assert report["resume_status"] == "ok"
