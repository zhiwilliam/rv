from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from rv_agent_web.effect import screenshot_l0_diff, screenshot_l1_bbox
from rv_agent_web.memory_index import WebSkillIndex, domain_of
from rv_agent_web.session import DEFAULT_SESSIONS, BrowseSession, SessionRegistry
from rv_agent_web.subgoals import (
    build_initial_subgoal_graph,
    graph_snapshot,
    replan_after_subgoal_failure,
    replan_ops_for_observation,
)
from rv_contracts.browse import BrowseResult, BrowseTask, EffectStats
from rv_contracts.graph import TaskStatus
from rv_llm import LLMClient, MockLLMClient
from rv_prompts import PromptRegistry

__all__ = [
    "WebAgent",
    "screenshot_l0_diff",
    "screenshot_l1_bbox",
    "BrowseSession",
    "SessionRegistry",
]


def _domain(url: str) -> str:
    return urlparse(url).hostname or ""


def _parse_json_decision(text: str) -> dict[str, Any]:
    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            raise
        return json.loads(m.group(0))


def _action_sig(decision: dict[str, Any]) -> tuple[Any, ...]:
    return (
        (decision.get("action") or "").lower(),
        decision.get("selector") or "",
        decision.get("x"),
        decision.get("y"),
        str(decision.get("text") or "")[:80],
    )


class WebAgent:
    """L3 reusable web agent: screenshot-first + L0/L2 effect + login pause/resume."""

    def __init__(
        self,
        llm: LLMClient | None = None,
        artifacts_dir: str | Path = "artifacts",
        headless: bool = False,
        sessions: SessionRegistry | None = None,
        prompt_root: str | Path | None = None,
        verify_with_vl: bool = True,
        skill_index: WebSkillIndex | None = None,
    ) -> None:
        self.llm = llm or MockLLMClient(
            {
                "web_vl": json.dumps(
                    {
                        "thought": "mock finish",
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
        self.artifacts_dir = Path(artifacts_dir)
        self.headless = headless
        self.sessions = sessions or DEFAULT_SESSIONS
        self.verify_with_vl = verify_with_vl
        self.skills = skill_index or WebSkillIndex()
        root = Path(prompt_root) if prompt_root else Path(__file__).parent / "prompts"
        self.prompts = PromptRegistry(root)
        _, fixed = self.prompts.load("system/role.md")
        self.fixed_memory = fixed.strip()

    def run(self, task: BrowseTask) -> BrowseResult:
        out_dir = self.artifacts_dir / task.browse_id
        out_dir.mkdir(parents=True, exist_ok=True)

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return BrowseResult(
                browse_id=task.browse_id,
                status="failed",
                error="playwright not installed; pip install -e '.[web]' && playwright install chromium",
            )

        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=self.headless, slow_mo=150)
        context = browser.new_context(
            viewport={"width": task.viewport.width, "height": task.viewport.height}
        )
        page = context.new_page()
        try:
            page.goto(task.start_url, wait_until="domcontentloaded", timeout=30_000)
        except Exception as exc:  # noqa: BLE001
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                pw.stop()
            except Exception:  # noqa: BLE001
                pass
            return BrowseResult(
                browse_id=task.browse_id,
                status="failed",
                error=f"navigation failed: {exc}",
                final_url=task.start_url,
            )
        time.sleep(0.8)

        session = BrowseSession(
            browse_id=task.browse_id,
            task=task.model_dump(),
            playwright=pw,
            browser=browser,
            context=context,
            page=page,
            graph=build_initial_subgoal_graph(task),
        )
        self.sessions.put(session)
        (out_dir / "subgoal_graph_initial.json").write_text(
            json.dumps(graph_snapshot(session.graph), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self._loop(task, session, out_dir, start_step=1)

    def resume(self, browse_id: str) -> BrowseResult:
        session = self.sessions.get(browse_id)
        if not session or not session.page:
            return BrowseResult(
                browse_id=browse_id,
                status="failed",
                error="no paused session; cannot resume",
            )
        task = BrowseTask.model_validate(session.task)
        out_dir = self.artifacts_dir / browse_id
        out_dir.mkdir(parents=True, exist_ok=True)

        if self._looks_like_login(session.page):
            shot = session.page.screenshot(full_page=False)
            path = out_dir / "still_login.png"
            path.write_bytes(shot)
            return BrowseResult(
                browse_id=browse_id,
                status="paused_for_login",
                final_url=session.page.url,
                resume_handle=browse_id,
                steps_taken=session.step,
                error="still on login page after resume",
                evidence={"screenshot_paths": [str(path)]},
                canvas_post={
                    "layer": {"kind": "screenshot", "image_ref": str(path)},
                    "ask_user": {
                        "prompt": "仍检测到登录页，请完成登录后再点继续",
                        "expected_intents": ["resume"],
                    },
                },
            )

        session.status = "running"
        # Resume paused subgoals
        if session.graph:
            for n in session.graph.nodes:
                if n.status == TaskStatus.PAUSED:
                    n.status = TaskStatus.PENDING
                elif n.status == TaskStatus.RUNNING:
                    n.status = TaskStatus.PENDING
        return self._loop(task, session, out_dir, start_step=session.step + 1)

    def _finish_ok(
        self,
        session: BrowseSession,
        task: BrowseTask,
        out_dir: Path,
        extracted: dict[str, Any] | None = None,
    ) -> BrowseResult:
        final = session.page.screenshot(full_page=False)
        (out_dir / "final.png").write_bytes(final)
        url = session.page.url
        steps = session.step
        stats = EffectStats(
            steps=steps, unchanged_steps=session.unchanged, escalations=session.escalations
        )
        merged = dict(session.extracted)
        if extracted:
            merged.update(extracted)
        self._maybe_distill(session, task)
        evidence: dict[str, Any] = {"screenshot_paths": [str(out_dir / "final.png")]}
        if session.graph:
            evidence["subgoal_graph"] = graph_snapshot(session.graph)
            (out_dir / "subgoal_graph_final.json").write_text(
                json.dumps(evidence["subgoal_graph"], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        self.sessions.close(session.browse_id)
        return BrowseResult(
            browse_id=task.browse_id,
            status="ok",
            final_url=url,
            extracted=merged,
            evidence=evidence,
            steps_taken=steps,
            effect_stats=stats,
        )

    def _pause_login(
        self, session: BrowseSession, task: BrowseTask, before_path: Path
    ) -> BrowseResult:
        session.status = "paused_for_login"
        if session.graph and session.current_subgoal_id:
            node = session.graph.get(session.current_subgoal_id)
            if node and node.status == TaskStatus.RUNNING:
                node.status = TaskStatus.PAUSED
        return BrowseResult(
            browse_id=task.browse_id,
            status="paused_for_login",
            final_url=session.page.url,
            resume_handle=task.browse_id,
            steps_taken=session.step,
            evidence={"screenshot_paths": [str(before_path)], "note": "login wall; browser kept open"},
            effect_stats=EffectStats(
                steps=session.step,
                unchanged_steps=session.unchanged,
                escalations=session.escalations,
            ),
            canvas_post={
                "layer": {"kind": "screenshot", "image_ref": str(before_path)},
                "ask_user": {
                    "prompt": "请在弹出的浏览器窗口完成登录，然后点「继续」",
                    "expected_intents": ["resume"],
                },
            },
        )

    def _escalate(
        self,
        session: BrowseSession,
        task: BrowseTask,
        shot_path: Path,
        *,
        reason: str,
        prompt: str | None = None,
    ) -> BrowseResult:
        session.escalations += 1
        session.status = "needs_human"
        if session.graph and session.current_subgoal_id:
            node = session.graph.get(session.current_subgoal_id)
            if node and node.status == TaskStatus.RUNNING:
                node.status = TaskStatus.PAUSED
        ask = prompt or reason
        try:
            ask = (
                self.prompts.render(
                    "templates/escalate_human.v1.md",
                    {
                        "goal": task.goal,
                        "reason": reason,
                        "attempts_summary": [
                            h.get("decision", {}).get("thought") for h in session.history[-5:]
                        ],
                    },
                ).strip()
                or ask
            )
        except Exception:  # noqa: BLE001
            pass
        return BrowseResult(
            browse_id=task.browse_id,
            status="needs_human",
            final_url=session.page.url if session.page else None,
            resume_handle=task.browse_id,
            steps_taken=session.step,
            error=reason,
            extracted=dict(session.extracted),
            evidence={"screenshot_paths": [str(shot_path)]},
            effect_stats=EffectStats(
                steps=session.step,
                unchanged_steps=session.unchanged,
                escalations=session.escalations,
            ),
            canvas_post={
                "layer": {"kind": "screenshot", "image_ref": str(shot_path)},
                "ask_user": {
                    "prompt": ask,
                    "expected_intents": ["click_here", "text_pin", "resume"],
                },
            },
        )

    def _maybe_distill(self, session: BrowseSession, task: BrowseTask) -> None:
        if not session.page or not session.history:
            return
        domain = domain_of(session.page.url)
        widget = "unknown"
        steps = []
        for h in session.history:
            d = h.get("decision") or {}
            if d.get("widget_guess") and d.get("widget_guess") != "unknown":
                widget = d["widget_guess"]
            if d.get("thought"):
                steps.append(str(d["thought"])[:120])
            eff = h.get("effect") or {}
            if eff.get("intent_matched") and d.get("action"):
                steps.append(f"ok:{d.get('action')}")
        if widget != "unknown" and steps:
            self.skills.distill_site_playbook(
                domain=domain,
                widget=widget,
                steps_summary=steps[-6:],
                browse_id=task.browse_id,
            )
            if widget == "date_picker":
                self.skills.note_skill_success("skill_date_picker_generic")
            elif widget == "cookie_banner":
                self.skills.note_skill_success("skill_cookie_banner")

    def _apply_observation_replans(self, session: BrowseSession, page_text: str) -> None:
        if not session.graph:
            return
        plans = replan_ops_for_observation(
            session.graph,
            page_text=page_text,
            page=session.page,
            current_subgoal_id=session.current_subgoal_id,
            browse_id=session.browse_id,
        )
        for reason, ops in plans:
            try:
                session.graph.apply_replan(reason, ops)
            except RuntimeError:
                break

    def _loop(
        self, task: BrowseTask, session: BrowseSession, out_dir: Path, start_step: int
    ) -> BrowseResult:
        page = session.page
        assert page is not None
        if session.graph is None:
            session.graph = build_initial_subgoal_graph(task)

        step = start_step
        while step <= task.limits.max_steps:
            # Observation-driven replan before picking next subgoal
            self._apply_observation_replans(session, self._page_text(page))

            ready = session.graph.ready_nodes()
            if not ready:
                if session.graph.is_idle():
                    return self._finish_ok(session, task, out_dir)
                break

            node = ready[0]
            session.current_subgoal_id = node.task_id
            node.status = TaskStatus.RUNNING
            result = self._run_subgoal(task, session, out_dir, node, step)
            if isinstance(result, BrowseResult):
                # Persist graph on pause/escalate
                if session.graph and result.evidence is not None:
                    result.evidence = dict(result.evidence)
                    result.evidence["subgoal_graph"] = graph_snapshot(session.graph)
                return result

            status = (result or {}).get("status", "ok")
            steps_used = int((result or {}).get("steps_used") or 1)
            step += steps_used
            if status == "ok":
                node.status = TaskStatus.OK
                node.result = result
                session.fail_streak = 0
            else:
                node.status = TaskStatus.FAILED
                node.result = result
                for reason, ops in replan_after_subgoal_failure(
                    session.graph,
                    node,
                    browse_id=task.browse_id,
                    reason=str((result or {}).get("error") or "subgoal_failed"),
                ):
                    try:
                        session.graph.apply_replan(reason, ops)
                    except RuntimeError:
                        break

            if task.allowed_domains:
                host = _domain(page.url)
                if host and not any(host.endswith(d) for d in task.allowed_domains):
                    self.sessions.close(session.browse_id)
                    return BrowseResult(
                        browse_id=task.browse_id,
                        status="failed",
                        final_url=page.url,
                        steps_taken=session.step,
                        error=f"navigated outside allowed_domains: {host}",
                        extracted=dict(session.extracted),
                        evidence={"subgoal_graph": graph_snapshot(session.graph)},
                        effect_stats=EffectStats(
                            steps=session.step,
                            unchanged_steps=session.unchanged,
                            escalations=session.escalations,
                        ),
                    )

        self.sessions.close(session.browse_id)
        return BrowseResult(
            browse_id=task.browse_id,
            status="partial",
            steps_taken=session.step or task.limits.max_steps,
            error="max_steps reached or subgoals unresolved",
            extracted=dict(session.extracted),
            evidence={"subgoal_graph": graph_snapshot(session.graph)} if session.graph else {},
            effect_stats=EffectStats(
                steps=session.step,
                unchanged_steps=session.unchanged,
                escalations=session.escalations,
            ),
        )

    def _run_subgoal(
        self,
        task: BrowseTask,
        session: BrowseSession,
        out_dir: Path,
        node: Any,
        start_step: int,
    ) -> BrowseResult | dict[str, Any]:
        """Run ReAct steps for one subgoal. Returns BrowseResult on terminal, else dict."""
        page = session.page
        assert page is not None
        payload = node.payload or {}
        prefer_dom = bool(payload.get("prefer_dom"))
        last_failed_sig: tuple[Any, ...] | None = None
        subgoal_budget = min(6, max(2, task.limits.max_steps - start_step + 1))
        steps_used = 0

        # Fast path: clear_obstacles with no cookie → skip
        if node.task_id == "sg_clear_obstacles":
            text = self._page_text(page)
            if not any(
                k in text.lower()
                for k in ("accept cookies", "we use cookies", "cookie consent", "同意使用 cookie")
            ):
                return {"status": "ok", "steps_used": 0, "skipped": True}

        # Auto date fill as soon as we see a date field + ISO in the goal
        if node.task_id in ("sg_pursue_goal", "sg_date_dom_shortcut") or prefer_dom:
            filled = self._try_auto_fill_date(task, session, page)
            if filled:
                session.step = max(session.step, start_step)
                session.history.append(
                    {
                        "step": session.step,
                        "subgoal": node.task_id,
                        "decision": {
                            "action": "type",
                            "thought": f"auto DOM fill date {filled}",
                            "widget_guess": "date_picker",
                            "text": filled,
                            "expected_effect": f"date input shows {filled}",
                        },
                        "effect": {
                            "changed": True,
                            "intent_matched": True,
                            "notes": "auto_dom_date",
                        },
                    }
                )
                return {"status": "ok", "steps_used": 1, "dom_shortcut": filled}

        # Dedicated DOM date shortcut subgoal (legacy path)
        if prefer_dom and payload.get("widget_guess") == "date_picker":
            iso = self._guess_iso_date(task, session)
            if iso and self._fill_date_dom(page, iso):
                session.step = start_step
                steps_used = 1
                session.history.append(
                    {
                        "step": start_step,
                        "subgoal": node.task_id,
                        "decision": {
                            "action": "type",
                            "thought": f"DOM fill date {iso}",
                            "widget_guess": "date_picker",
                        },
                        "effect": {"changed": True, "intent_matched": True, "notes": "dom_shortcut"},
                    }
                )
                return {"status": "ok", "steps_used": steps_used, "dom_shortcut": iso}

        # Finish subgoal: if date already set / goal done, finish without VL thrashing
        if node.task_id == "sg_finish":
            iso = self._guess_iso_date(task, session)
            if iso and self._read_date_input(page) == iso:
                return self._finish_ok(session, task, out_dir, {"date": iso})
            if session.extracted.get("checkin") and session.extracted.get("checkout"):
                return self._finish_ok(session, task, out_dir)
            if session.extracted.get("confirmation"):
                return self._finish_ok(session, task, out_dir)
            if session.extracted.get("places"):
                return self._finish_ok(session, task, out_dir)

        for step in range(start_step, start_step + subgoal_budget):
            if step > task.limits.max_steps:
                break
            steps_used += 1
            session.step = step
            before = page.screenshot(full_page=False)
            before_path = out_dir / f"step_{step:03d}_before.png"
            before_path.write_bytes(before)

            if self._looks_like_login(page):
                return self._pause_login(session, task, before_path)

            page_text = self._page_text(page)
            self._apply_observation_replans(session, page_text)

            last_effect = {}
            if session.history:
                last_effect = session.history[-1].get("effect") or {}

            decision = self._decide(task, session, page_text, before, last_effect, node)
            decision = self._apply_human_hints(task, decision)
            force_pursue_done = False

            # Prefer DOM date fill (ignore placeholders like yyyy-mm-dd)
            has_date_input = self._read_date_input(page) is not None
            wants_date = (
                decision.get("widget_guess") == "date_picker"
                or "date_picker" in (payload.get("hints") or [])
                or (
                    has_date_input
                    and (decision.get("action") or "").lower() in ("type", "click")
                )
            )
            if wants_date:
                iso = self._resolve_iso_date(task, session, str(decision.get("text") or ""))
                if iso and self._fill_date_dom(page, iso):
                    decision = {
                        **decision,
                        "action": "type",
                        "text": iso,
                        "thought": (decision.get("thought") or "") + " [dom date fill]",
                        "widget_guess": "date_picker",
                        "expected_effect": f"date input shows {iso}",
                        "selector": "input[type=date]",
                    }
                    session.extracted.setdefault("date", iso)
                    force_pursue_done = True

            sig = _action_sig(decision)
            if last_failed_sig is not None and sig == last_failed_sig:
                iso = self._resolve_iso_date(task, session, None)
                if iso and self._fill_date_dom(page, iso):
                    decision = {
                        "thought": f"retry via DOM fill {iso} after failed click",
                        "action": "type",
                        "text": iso,
                        "widget_guess": "date_picker",
                        "expected_effect": f"date input shows {iso}",
                        "selector": "input[type=date]",
                        "is_finished": False,
                    }
                    force_pursue_done = True
                    last_failed_sig = None
                else:
                    decision = {
                        **decision,
                        "action": "escalate_human",
                        "thought": "same action failed effect check; escalate instead of repeating",
                        "is_finished": False,
                    }

            session.history.append({"step": step, "subgoal": node.task_id, "decision": decision})
            action = (decision.get("action") or "").lower()

            if action == "pause_for_login":
                return self._pause_login(session, task, before_path)

            # Subgoal completion signals
            if node.task_id == "sg_finish" and (decision.get("is_finished") or action == "finish"):
                return self._finish_ok(session, task, out_dir, decision.get("extracted"))

            if decision.get("is_finished") or action == "finish":
                if node.task_id in ("sg_pursue_goal", "sg_extract", "sg_close_cookie", "sg_clear_obstacles"):
                    return {"status": "ok", "steps_used": steps_used, "early_finish_signal": True}
                return self._finish_ok(session, task, out_dir, decision.get("extracted"))

            if action == "escalate_human":
                return self._escalate(
                    session,
                    task,
                    before_path,
                    reason=decision.get("thought") or "model requested human help",
                )

            if action == "extract":
                extracted = self._do_extract(page, decision, task, page_text)
                session.extracted.update(extracted)
                session.history[-1]["extracted"] = extracted
                after = page.screenshot(full_page=False)
                after_path = out_dir / f"step_{step:03d}_after.png"
                after_path.write_bytes(after)
                effect = {
                    "changed": True,
                    "intent_matched": bool(extracted),
                    "diff_score": 0.0,
                    "notes": "extract",
                    "before_path": str(before_path),
                    "after_path": str(after_path),
                }
                session.history[-1]["effect"] = effect
                (out_dir / f"step_{step:03d}_meta.json").write_text(
                    json.dumps(
                        {"subgoal": node.task_id, "decision": decision, "effect": effect, "extracted": extracted},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                if node.task_id == "sg_extract" and task.extract_schema and all(
                    k in session.extracted for k in task.extract_schema.keys()
                ):
                    return {"status": "ok", "steps_used": steps_used}
                if task.extract_schema and all(k in session.extracted for k in task.extract_schema.keys()):
                    return {"status": "ok", "steps_used": steps_used}
                continue

            # If decision already applied DOM fill above, still need effect check
            if "[dom date fill]" in str(decision.get("thought") or ""):
                pass
            else:
                self._execute(page, decision, task)
            time.sleep(0.9)
            after = page.screenshot(full_page=False)
            after_path = out_dir / f"step_{step:03d}_after.png"
            after_path.write_bytes(after)

            l0 = screenshot_l0_diff(before, after)
            # DOM fill may not change much visually — check input value
            if "[dom date fill]" in str(decision.get("thought") or ""):
                iso = str(decision.get("text") or "")
                try:
                    val = page.locator("input[type=date]").first.input_value()
                    if val == iso:
                        l0 = {"changed": True, "diff_score": max(float(l0.get("diff_score") or 0), 0.05), "level": "L0"}
                except Exception:  # noqa: BLE001
                    pass

            l1 = screenshot_l1_bbox(before, after)
            effect = {
                **l0,
                "bbox": l1,
                "expected_effect": decision.get("expected_effect"),
                "before_path": str(before_path),
                "after_path": str(after_path),
                "subgoal": node.task_id,
            }
            if self.verify_with_vl:
                effect.update(
                    self._verify_intent(
                        action=action,
                        expected_effect=str(decision.get("expected_effect") or ""),
                        changed=bool(l0.get("changed")),
                        diff_score=float(l0.get("diff_score") or 0),
                        page_text_after=self._page_text(page),
                        after_shot=after,
                    )
                )
            else:
                effect["intent_matched"] = bool(l0.get("changed"))

            (out_dir / f"step_{step:03d}_meta.json").write_text(
                json.dumps(
                    {"subgoal": node.task_id, "decision": decision, "effect": effect},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            session.history[-1]["effect"] = effect

            ok = bool(effect.get("changed")) and effect.get("intent_matched", True)
            if force_pursue_done and self._read_date_input(page) == self._resolve_iso_date(
                task, session, str(decision.get("text") or "")
            ):
                ok = True
                effect["intent_matched"] = True
                effect["notes"] = (effect.get("notes") or "") + ";date_value_ok"
                session.history[-1]["effect"] = effect

            if not ok:
                session.unchanged += 1
                session.fail_streak += 1
                last_failed_sig = sig
            else:
                session.fail_streak = 0
                last_failed_sig = None
                # Cookie / clear obstacles success → complete subgoal early
                if node.task_id in ("sg_close_cookie", "sg_clear_obstacles"):
                    return {"status": "ok", "steps_used": steps_used}
                if node.task_id == "sg_date_dom_shortcut":
                    return {"status": "ok", "steps_used": steps_used}
                if force_pursue_done and node.task_id in ("sg_pursue_goal", "sg_date_dom_shortcut"):
                    return {"status": "ok", "steps_used": steps_used, "dom_shortcut": decision.get("text")}

            if session.fail_streak >= task.limits.max_fail_streak:
                # Try date replan before escalate
                fail_plans = replan_after_subgoal_failure(
                    session.graph,
                    node,
                    browse_id=task.browse_id,
                    reason=f"fail_streak>={task.limits.max_fail_streak}",
                )
                if fail_plans:
                    for reason, ops in fail_plans:
                        try:
                            session.graph.apply_replan(reason, ops)
                        except RuntimeError:
                            break
                    return {"status": "failed", "steps_used": steps_used, "error": "fail_streak_replan"}
                return self._escalate(
                    session,
                    task,
                    after_path,
                    reason=f"fail_streak>={task.limits.max_fail_streak}",
                )

        return {"status": "failed", "steps_used": steps_used, "error": "subgoal_budget_exhausted"}

    def _guess_iso_date(self, task: BrowseTask, session: BrowseSession) -> str | None:
        blobs = [
            task.goal,
            json.dumps(task.human_hints, ensure_ascii=False),
            json.dumps(session.extracted, ensure_ascii=False),
            json.dumps(task.extract_schema, ensure_ascii=False),
        ]
        for blob in blobs:
            m = re.search(r"(20\d{2}-\d{2}-\d{2})", str(blob))
            if m and self._is_iso_date(m.group(1)):
                return m.group(1)
        return None

    @staticmethod
    def _is_iso_date(text: str) -> bool:
        if not text or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", text.strip()):
            return False
        try:
            y, m, d = map(int, text.strip().split("-"))
            return 1 <= m <= 12 and 1 <= d <= 31
        except ValueError:
            return False

    def _resolve_iso_date(
        self, task: BrowseTask, session: BrowseSession, decision_text: str | None = None
    ) -> str | None:
        """Prefer a real ISO from the model; ignore placeholders like yyyy-mm-dd."""
        t = (decision_text or "").strip()
        if self._is_iso_date(t):
            return t
        return self._guess_iso_date(task, session)

    def _read_date_input(self, page: Any) -> str | None:
        try:
            loc = page.locator("input[type=date]")
            if loc.count() == 0:
                return None
            return loc.first.input_value()
        except Exception:  # noqa: BLE001
            return None

    def _fill_date_dom(self, page: Any, iso: str) -> bool:
        if not self._is_iso_date(iso):
            return False
        try:
            loc = page.locator("input[type=date]")
            if loc.count() == 0:
                return False
            el = loc.first
            el.fill(iso)
            # Some browsers need press Tab / change event
            try:
                el.evaluate(
                    "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); }",
                    iso,
                )
            except Exception:  # noqa: BLE001
                pass
            got = el.input_value()
            return got == iso
        except Exception:  # noqa: BLE001
            return False

    def _try_auto_fill_date(
        self, task: BrowseTask, session: BrowseSession, page: Any
    ) -> str | None:
        """If page has date input(s) and goal/hints have ISO, fill without VL."""
        hints = task.human_hints or {}
        checkin = hints.get("checkin") or hints.get("arrive")
        checkout = hints.get("checkout") or hints.get("depart")
        if checkin or checkout:
            ok_any = False
            if checkin and self._is_iso_date(str(checkin)):
                if self._fill_date_dom_selector(page, str(checkin), "#checkin, input[name=checkin]"):
                    session.extracted["checkin"] = str(checkin)
                    ok_any = True
                elif self._fill_date_dom(page, str(checkin)):
                    session.extracted["checkin"] = str(checkin)
                    ok_any = True
            if checkout and self._is_iso_date(str(checkout)):
                if self._fill_date_dom_selector(page, str(checkout), "#checkout, input[name=checkout]"):
                    session.extracted["checkout"] = str(checkout)
                    ok_any = True
            if ok_any:
                # Try submit
                try:
                    btn = page.locator("button[type=submit], input[type=submit]")
                    if btn.count() > 0:
                        btn.first.click()
                        time.sleep(0.4)
                        try:
                            session.extracted["confirmation"] = page.locator("#result").inner_text(
                                timeout=1000
                            )
                        except Exception:  # noqa: BLE001
                            pass
                except Exception:  # noqa: BLE001
                    pass
                return str(checkin or checkout)
        iso = self._guess_iso_date(task, session)
        if not iso:
            return None
        if self._read_date_input(page) == iso:
            return iso
        if self._fill_date_dom(page, iso):
            session.extracted.setdefault("date", iso)
            return iso
        return None

    def _fill_date_dom_selector(self, page: Any, iso: str, selector: str) -> bool:
        if not self._is_iso_date(iso):
            return False
        try:
            loc = page.locator(selector)
            if loc.count() == 0:
                return False
            el = loc.first
            el.fill(iso)
            try:
                el.evaluate(
                    "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); }",
                    iso,
                )
            except Exception:  # noqa: BLE001
                pass
            return el.input_value() == iso
        except Exception:  # noqa: BLE001
            return False

    def _page_text(self, page: Any) -> str:
        try:
            return page.evaluate("() => document.body.innerText.substring(0, 2500)")
        except Exception:  # noqa: BLE001
            return ""

    def _looks_like_login(self, page: Any) -> bool:
        url = (page.url or "").lower()
        path = urlparse(page.url).path.lower() if page.url else ""
        if any(p in path for p in ("/login", "/signin", "/sso", "/auth")):
            return True
        if "login" in path or "signin" in path:
            return True
        # IdP-style host without path keyword still caught by password field
        try:
            if page.locator("input[type=password]").count() > 0:
                return True
        except Exception:  # noqa: BLE001
            return False
        return False

    def _apply_human_hints(self, task: BrowseTask, decision: dict[str, Any]) -> dict[str, Any]:
        hints = task.human_hints or {}
        if (decision.get("action") or "").lower() != "click":
            # still allow forcing click from hint when escalate resumes with click_here only
            if not hints.get("nx") and not (hints.get("click_here") or {}).get("nx"):
                return decision
        if decision.get("x") is not None and decision.get("y") is not None:
            return decision
        nx, ny = hints.get("nx"), hints.get("ny")
        if nx is None or ny is None:
            click = hints.get("click_here") or {}
            nx, ny = click.get("nx"), click.get("ny")
        if nx is not None and ny is not None:
            w = task.viewport.width
            h = task.viewport.height
            return {
                **decision,
                "action": "click",
                "x": float(nx) * w,
                "y": float(ny) * h,
                "thought": (decision.get("thought") or "") + " [human_hint]",
            }
        return decision

    def _decide(
        self,
        task: BrowseTask,
        session: BrowseSession,
        page_text: str,
        shot: bytes,
        last_effect: dict[str, Any],
        node: Any | None = None,
    ) -> dict[str, Any]:
        payload = (node.payload if node else None) or {}
        widget_guess = str(payload.get("widget_guess") or "")
        domain = domain_of(session.page.url) if session.page else ""
        retrieved = self.skills.retrieve(
            domain=domain,
            widget_guess=widget_guess or "widget",
            query=" ".join(payload.get("hints") or []) + " " + task.goal[:80],
            k=4,
        )
        skills_txt = self.skills.format_for_prompt(retrieved)
        subgoal = {
            "id": getattr(node, "task_id", None),
            "title": payload.get("title"),
            "objective": payload.get("objective"),
            "success_when": payload.get("success_when"),
            "hints": payload.get("hints") or [],
        }
        prompt = self.prompts.render(
            "templates/react_step.v1.md",
            {
                "goal": task.goal,
                "extract_schema": task.extract_schema or {},
                "allowed_actions": task.allowed_actions,
                "history": session.history[-5:],
                "page_text": page_text[:1500],
                "page_url": session.page.url if session.page else "",
                "fixed_memory": self.fixed_memory,
                "human_hints": task.human_hints or {},
                "current_subgoal": subgoal,
                "retrieved_skills": skills_txt,
                "last_effect": {
                    "changed": last_effect.get("changed"),
                    "intent_matched": last_effect.get("intent_matched"),
                    "diff_score": last_effect.get("diff_score"),
                    "expected_effect": last_effect.get("expected_effect"),
                    "notes": last_effect.get("notes"),
                }
                if last_effect
                else {},
            },
        )
        b64 = base64.b64encode(shot).decode("ascii")
        resp = self.llm.chat("web_vl", [{"role": "user", "content": prompt}], images_b64=[b64])
        try:
            return _parse_json_decision(resp.content)
        except Exception:  # noqa: BLE001
            return {
                "thought": "parse failure; escalate",
                "action": "escalate_human",
                "expected_effect": "",
                "is_finished": False,
            }

    def _verify_intent(
        self,
        *,
        action: str,
        expected_effect: str,
        changed: bool,
        diff_score: float,
        page_text_after: str,
        after_shot: bytes,
    ) -> dict[str, Any]:
        if not changed:
            return {"intent_matched": False, "notes": "L0 unchanged"}
        if not expected_effect:
            return {"intent_matched": True, "notes": "no expected_effect; L0 only"}
        try:
            prompt = self.prompts.render(
                "templates/verify_effect.v1.md",
                {
                    "action": action,
                    "expected_effect": expected_effect,
                    "changed": changed,
                    "diff_score": diff_score,
                    "page_text_after": page_text_after[:1200],
                },
            )
            b64 = base64.b64encode(after_shot).decode("ascii")
            resp = self.llm.chat(
                "web_vl", [{"role": "user", "content": prompt}], images_b64=[b64]
            )
            data = _parse_json_decision(resp.content)
            if "intent_matched" not in data:
                return {"intent_matched": changed, "notes": "verify parse fallback to L0"}
            return {
                "intent_matched": bool(data.get("intent_matched")),
                "notes": str(data.get("notes") or ""),
            }
        except Exception as exc:  # noqa: BLE001
            return {"intent_matched": changed, "notes": f"verify fallback: {exc}"}

    def _do_extract(
        self,
        page: Any,
        decision: dict[str, Any],
        task: BrowseTask,
        page_text: str,
    ) -> dict[str, Any]:
        extracted: dict[str, Any] = {}
        raw = decision.get("extracted")
        if isinstance(raw, dict) and raw:
            extracted.update(raw)
        try:
            extracted.setdefault("title", page.title())
            h1 = page.locator("h1").first
            if h1.count() > 0:
                extracted.setdefault("h1", h1.inner_text(timeout=1000))
        except Exception:  # noqa: BLE001
            pass
        # Structured JSON embedded on page (demo / some sites)
        try:
            embedded = page.evaluate(
                """() => {
                  const el = document.querySelector('#places-json');
                  return el ? el.innerText : '';
                }"""
            )
            if embedded:
                parsed = json.loads(str(embedded))
                if isinstance(parsed, dict):
                    extracted.update(parsed)
        except Exception:  # noqa: BLE001
            pass
        if decision.get("text") and task.extract_schema:
            try:
                parsed = _parse_json_decision(str(decision["text"]))
                if isinstance(parsed, dict):
                    extracted.update(parsed)
            except Exception:  # noqa: BLE001
                extracted.setdefault("raw_text", str(decision["text"])[:500])
        if not extracted and page_text:
            extracted["page_text_preview"] = page_text[:500]
        return extracted

    def _execute(self, page: Any, decision: dict[str, Any], task: BrowseTask) -> None:
        action = (decision.get("action") or "").lower()
        selector = decision.get("selector") or ""
        x, y = decision.get("x"), decision.get("y")
        text = decision.get("text") or ""

        if action == "click":
            if selector and page.locator(selector).count() > 0:
                page.locator(selector).first.click()
            elif x is not None and y is not None:
                page.mouse.click(float(x), float(y))
        elif action == "type":
            if selector and page.locator(selector).count() > 0:
                page.locator(selector).first.fill(str(text))
            elif x is not None and y is not None:
                page.mouse.click(float(x), float(y))
                page.keyboard.type(str(text))
        elif action == "scroll":
            delta = 500
            try:
                delta = int(float(text)) if text else 500
            except ValueError:
                delta = 500
            page.mouse.wheel(0, delta)
        elif action == "wait":
            time.sleep(2)
        elif action == "navigate":
            url = str(text).strip()
            if url.startswith("http"):
                page.goto(url, wait_until="domcontentloaded")
        elif action == "press_key":
            key = str(text or "Enter")
            page.keyboard.press(key)
        elif action == "hover":
            if selector and page.locator(selector).count() > 0:
                page.locator(selector).first.hover()
            elif x is not None and y is not None:
                page.mouse.move(float(x), float(y))
