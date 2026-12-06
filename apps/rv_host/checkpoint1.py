"""Checkpoint 1: login pause → user (or simulated) login → resume."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

import uvicorn

from rv_agent_web import WebAgent
from rv_agent_web.session import SessionRegistry
from rv_contracts.browse import BrowseTask
from rv_llm import MockLLMClient


ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "artifacts" / "checkpoints"


def _start_server(port: int) -> uvicorn.Server:
    config = uvicorn.Config(
        "rv_host.server:app",
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )
    server = uvicorn.Server(config)

    def run() -> None:
        server.run()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    # wait until up
    import httpx

    for _ in range(50):
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/demo/login", timeout=0.5)
            if r.status_code == 200:
                break
        except Exception:  # noqa: BLE001
            time.sleep(0.1)
    return server


def run_checkpoint1(*, port: int = 8791, headless: bool = True) -> dict:
    """
    Automated Checkpoint 1:
    1) Browse fake login page → paused_for_login (browser kept open)
    2) Simulate user: fill form + submit
    3) resume → agent finishes on /demo/home
    """
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    server = _start_server(port)
    browse_id = f"cp1_{uuid.uuid4().hex[:8]}"
    sessions = SessionRegistry()
    llm = MockLLMClient(
        {
            "web_vl": json.dumps(
                {
                    "thought": "page loaded after login; finish",
                    "action": "finish",
                    "expected_effect": "done",
                    "widget_guess": "unknown",
                    "selector": "",
                    "x": None,
                    "y": None,
                    "text": "",
                    "is_finished": True,
                }
            )
        }
    )
    agent = WebAgent(
        llm=llm,
        artifacts_dir=ARTIFACTS,
        headless=headless,
        sessions=sessions,
    )

    task = BrowseTask(
        browse_id=browse_id,
        start_url=f"http://127.0.0.1:{port}/demo/login",
        goal="After user logs in, confirm welcome page and finish",
        limits={"max_steps": 8, "timeout_sec": 120, "max_fail_streak": 3},
    )

    paused = agent.run(task)
    if paused.status != "paused_for_login":
        report = {
            "checkpoint": 1,
            "passed": False,
            "stage": "pause",
            "status": paused.status,
            "error": paused.error,
            "result": paused.model_dump(),
        }
        _write_report(report)
        server.should_exit = True
        return report

    # Simulate user login on the kept-alive page
    session = sessions.get(browse_id)
    assert session and session.page
    page = session.page
    page.fill("input[name=user]", "demo")
    page.fill("input[name=password]", "demo")
    page.click("button[type=submit]")
    page.wait_for_url("**/demo/home", timeout=10000)
    time.sleep(0.5)

    resumed = agent.resume(browse_id)
    passed = resumed.status == "ok" and (resumed.final_url or "").endswith("/demo/home")
    report = {
        "checkpoint": 1,
        "passed": passed,
        "pause_status": paused.status,
        "resume_status": resumed.status,
        "final_url": resumed.final_url,
        "steps_taken": resumed.steps_taken,
        "artifacts": str(ARTIFACTS / browse_id),
        "note": "browser kept open across pause; user login simulated then resume",
    }
    _write_report(report)
    server.should_exit = True
    return report


def _write_report(report: dict) -> None:
    from datetime import datetime, timezone

    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    path = ARTIFACTS / f"CP1_{day}.md"
    status = "PASS" if report.get("passed") else "FAIL"
    body = (
        f"# Checkpoint 1 — {status}\n\n"
        f"- time: {datetime.now(timezone.utc).isoformat()}\n"
        f"- passed: {report.get('passed')}\n"
        f"- pause_status: {report.get('pause_status') or report.get('status')}\n"
        f"- resume_status: {report.get('resume_status')}\n"
        f"- final_url: {report.get('final_url')}\n"
        f"- artifacts: {report.get('artifacts')}\n"
        f"- error: {report.get('error')}\n"
    )
    path.write_text(body, encoding="utf-8")
    report["report_path"] = str(path)
