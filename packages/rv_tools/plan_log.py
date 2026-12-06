"""Planner diagnostics logger — fresh file each server start for clean test review."""

from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Repo root: packages/rv_tools/plan_log.py → parents[2]
_ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = _ROOT / "artifacts" / "logs"
PLANNER_LOG = LOG_DIR / "planner.log"
SESSION_LOG = LOG_DIR / "planner_session.log"

_LOGGER_NAME = "rv.planner"
_configured = False


def planner_logger() -> logging.Logger:
    return logging.getLogger(_LOGGER_NAME)


def setup_planner_logging(*, clear: bool = True, also_console: bool = True) -> Path:
    """Configure file (+ optional console) logging. Clears old logs when ``clear``."""
    global _configured
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    if clear:
        for path in (PLANNER_LOG, SESSION_LOG):
            try:
                path.write_text("", encoding="utf-8")
            except OSError:
                pass

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    # Drop previous handlers so restarts don't duplicate
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:  # noqa: BLE001
            pass

    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-5s | %(message)s",
        datefmt="%H:%M:%S",
    )

    fh = logging.FileHandler(PLANNER_LOG, mode="a", encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # Mirror to a "session" file that tests can tail; same content for now
    sh = logging.FileHandler(SESSION_LOG, mode="a", encoding="utf-8")
    sh.setLevel(logging.DEBUG)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    if also_console:
        ch = logging.StreamHandler(sys.stdout)
        ch.setLevel(logging.INFO)
        ch.setFormatter(fmt)
        logger.addHandler(ch)

    _configured = True
    started = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    logger.info("======== planner log started %s (cleared=%s) ========", started, clear)
    logger.info("log_file=%s", PLANNER_LOG.resolve())
    return PLANNER_LOG


def ensure_planner_logging() -> logging.Logger:
    if not _configured:
        setup_planner_logging(clear=False)
    return planner_logger()


def plog(msg: str, *args: Any, level: int = logging.INFO) -> None:
    ensure_planner_logging().log(level, msg, *args)


def plog_section(title: str) -> None:
    ensure_planner_logging().info("---- %s ----", title)


def plog_day_plan(day: dict[str, Any], *, lang: str = "zh") -> None:
    """Dump one day's selections + schedule for post-test review."""
    log = ensure_planner_logging()
    di = day.get("day_index")
    label = day.get("label") or day.get("place")
    log.info("[day %s] %s", di, label)

    def _sel(rows: list[dict[str, Any]] | None) -> list[str]:
        out = []
        for r in rows or []:
            if not r.get("selected"):
                continue
            dwell = r.get("dwell_min") or r.get("dwell_hours")
            dwell_s = f" dwell={dwell}" if dwell is not None else ""
            out.append(f"{r.get('name')}{dwell_s}")
        return out

    attrs = _sel(day.get("attractions"))
    evs = _sel(day.get("events"))
    lunch = _sel((day.get("meals") or {}).get("lunch"))
    dinner = _sel((day.get("meals") or {}).get("dinner"))
    ov = _sel(day.get("overnight"))
    log.info("  selected attractions (%d): %s", len(attrs), attrs or "—")
    log.info("  selected events (%d): %s", len(evs), evs or "—")
    log.info("  lunch: %s | dinner: %s | overnight: %s", lunch or "—", dinner or "—", ov or "—")

    policy = day.get("selection_policy") or {}
    if policy:
        log.info("  selection_policy: %s", policy)

    sched = day.get("schedule") or {}
    blocks = sched.get("blocks") or []
    log.info("  schedule summary: %s", sched.get("summary") or "—")
    if not blocks:
        log.warning("  schedule.blocks EMPTY")
        return
    log.info("  schedule.blocks (%d):", len(blocks))
    for b in blocks:
        log.info(
            "    %s–%s [%s] %s%s",
            b.get("start"),
            b.get("end"),
            b.get("kind"),
            b.get("label") or b.get("name") or "",
            f" ({b.get('duration_min')}min)" if b.get("duration_min") else "",
        )


def plog_trip_summary(plan: dict[str, Any]) -> None:
    log = ensure_planner_logging()
    plog_section("TRIP PLAN RESULT")
    log.info(
        "corridor: %s → %s | days=%s | status=%s | demo=%s",
        (plan.get("origin") or {}).get("place") if isinstance(plan.get("origin"), dict) else plan.get("origin"),
        (plan.get("destination") or {}).get("place")
        if isinstance(plan.get("destination"), dict)
        else plan.get("destination"),
        plan.get("days") or len(plan.get("day_plans") or []),
        plan.get("status"),
        plan.get("demo"),
    )
    for d in plan.get("day_plans") or []:
        plog_day_plan(d)
    log.info("==== end trip plan ====")
