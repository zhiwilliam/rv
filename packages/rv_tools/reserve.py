"""Fill campground reservation dates via L3 WebAgent (S6)."""

from __future__ import annotations

import uuid
from typing import Any, Callable

from rv_contracts.browse import BrowseResult, BrowseTask

BrowseRunner = Callable[[BrowseTask], BrowseResult]


def build_reserve_goal(checkin: str, checkout: str, site: str = "full_hookup") -> str:
    return (
        f"Fill the campground reservation form: check-in={checkin}, check-out={checkout}, "
        f"site type={site}. Prefer input[type=date] DOM fill with ISO dates. "
        "Then submit the form. Extract confirmation text from #result, then finish."
    )


def run_reserve_date(
    *,
    browse: BrowseRunner,
    start_url: str,
    checkin: str,
    checkout: str,
    site: str = "full_hookup",
    allowed_domains: list[str] | None = None,
) -> dict[str, Any]:
    browse_id = f"rsv_{uuid.uuid4().hex[:8]}"
    task = BrowseTask(
        browse_id=browse_id,
        start_url=start_url,
        goal=build_reserve_goal(checkin, checkout, site),
        extract_schema={"confirmation": "string", "checkin": "string", "checkout": "string"},
        allowed_domains=allowed_domains or [],
        limits={"max_steps": 12, "timeout_sec": 180, "max_fail_streak": 3},
        human_hints={"checkin": checkin, "checkout": checkout, "site": site},
    )
    result = browse(task)
    extracted = result.extracted or {}
    ok = result.status == "ok" and (
        bool(extracted.get("confirmation"))
        or (extracted.get("checkin") and extracted.get("checkout"))
    )
    return {
        "answers": {
            "browse_id": browse_id,
            "status": result.status,
            "final_url": result.final_url,
            "extracted": extracted,
            "resume_handle": result.resume_handle,
            "error": result.error,
            "steps_taken": result.steps_taken,
            "requested": {"checkin": checkin, "checkout": checkout, "site": site},
        },
        "field_status": {
            "reservation": "found"
            if ok
            else (
                "uncertain"
                if result.status in ("partial", "needs_human", "paused_for_login", "ok")
                else "unknown"
            )
        },
    }


def make_reserve_date_tool(browse: BrowseRunner) -> Callable[[str, dict[str, Any]], dict[str, Any]]:
    def reserve_date_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
        url = args.get("url") or args.get("seed_url")
        checkin = args.get("checkin") or args.get("arrive") 
        checkout = args.get("checkout") or args.get("depart")
        if not url or not checkin or not checkout:
            return {
                "answers": {"error": "need url, checkin, checkout (YYYY-MM-DD)"},
                "field_status": {"reservation": "unknown"},
            }
        domains = list(args.get("allowed_domains") or [])
        return run_reserve_date(
            browse=browse,
            start_url=str(url),
            checkin=str(checkin),
            checkout=str(checkout),
            site=str(args.get("site") or "full_hookup"),
            allowed_domains=domains,
        )

    return reserve_date_tool
