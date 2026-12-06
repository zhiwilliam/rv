from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

from rv_agent_planner import PlannerAgent
from rv_agent_search import SearchAgent
from rv_agent_web import WebAgent
from rv_contracts.browse import BrowseTask
from rv_tools.canvas_annotate import apply_canvas_annotation
from rv_tools.compliance import health_insurance_tool, immigration_stay_tool
from rv_tools.corridor_trip import plan_corridor_trip
from rv_tools.events import local_events_tool
from rv_tools.i18n import normalize_lang, t, ui_bundle
from rv_tools.ioverlander import ioverlander_search_tool
from rv_tools.ioverlander_live import make_ioverlander_live_tool
from rv_tools.maps import polyline_to_gpx, route_maps_tool
from rv_tools.official_web import official_web_lookup_tool
from rv_tools.overnight import overnight_candidates_tool
from rv_tools.places import places_search_tool
from rv_tools.ridb import ridb_search_tool
from rv_tools.route_replan import route_replan_tool
from rv_tools.rv_services import rv_services_tool
from rv_tools.thinking_trace import thinking_from_corridor, thinking_from_planner
from rv_tools.traveler_profile import (
    answer_question,
    ask_prompt,
    clear_profile,
    is_complete,
    load_profile,
    merge_profile,
    next_question,
    normalize_profile,
    parse_profile_from_text,
    preference_update_summary,
    profile_summary,
    save_profile,
)
from rv_tools.weather import weather_forecast_tool
from rv_tools.plan_log import PLANNER_LOG, plog, setup_planner_logging


STATIC = Path(__file__).resolve().parent / "static"
ARTIFACTS = ROOT / "artifacts"
ARTIFACTS.mkdir(parents=True, exist_ok=True)
PROFILE_PATH = ARTIFACTS / "traveler_profile.json"

# Fresh planner log on every process start (avoid mixing test runs)
setup_planner_logging(clear=True, also_console=True)
plog("rv_host.server loaded; planner log → %s", PLANNER_LOG.resolve())

app = FastAPI(title="RV Host UI U2")
app.mount("/artifacts", StaticFiles(directory=str(ARTIFACTS)), name="artifacts")

# In-process state for U0/U2
_STATE: dict[str, Any] = {
    "messages": [],
    "canvas": None,
    "resume_handle": None,
    "lang": "zh",
    "task_board": None,
    "traveler_profile": load_profile(PROFILE_PATH),
    "pending_trip": None,  # {destination, days, awaiting: "origin"|"destination"}
    "trip": {
        "trip_id": "trip_ui",
        "origin": {"place": "Toronto, ON"},
        "destination": {"place": "Thousand Islands, ON"},
        "overnight": {},
        "spatial_hints": {},
        "replan_log": [],
        "days": 2,
    },
    "web_agent": WebAgent(artifacts_dir=ARTIFACTS, headless=False),
}
_STATE["ioverlander_live"] = make_ioverlander_live_tool(_STATE["web_agent"].run)


def _publish_task_board(board: dict[str, Any] | None) -> None:
    if board:
        _STATE["task_board"] = board



class ChatIn(BaseModel):
    message: str = Field(min_length=1)
    lang: str | None = None
    # Optional browser geolocation (no dedicated UI button — used when origin omitted)
    client_lat: float | None = None
    client_lng: float | None = None


class LangIn(BaseModel):
    lang: str = "zh"


class ProfileIn(BaseModel):
    passport_identity: str | None = None
    nationality: str | None = None
    traveler_status: str | None = None
    is_local_resident: bool | None = None
    entry_date: str | None = None
    trip_start_date: str | None = None
    wake_time: str | None = None
    sleep_time: str | None = None
    transport_modes: list[str] | None = None
    primary_transport: str | None = None
    interests: list[str] | None = None
    food_preferences: list[str] | None = None
    # Answer the current chat interview question
    answer_question_id: str | None = None
    answer_text: str | None = None


def _profile_payload(lang: str | None = None) -> dict[str, Any]:
    lang = normalize_lang(lang or _STATE.get("lang") or "zh")
    profile = normalize_profile(_STATE.get("traveler_profile"))
    q = next_question(profile, lang=lang)
    from rv_tools.interests import interest_catalog_options, interest_labels

    return {
        "profile": profile,
        "complete": is_complete(profile),
        "summary": profile_summary(profile, lang=lang),
        "ask": ask_prompt(profile, lang=lang) if not is_complete(profile) else "",
        "pending_question": q,
        "interest_options": interest_catalog_options(lang=lang),
        "interest_labels": interest_labels(profile.get("interests"), lang=lang),
    }


def _reapply_trip_selection(profile: dict[str, Any]) -> str:
    """Re-rank checkbox picks on the current trip after hobby/food changes."""
    trip = _STATE.get("trip")
    if not isinstance(trip, dict) or not (trip.get("day_plans") or []):
        return ""
    try:
        from rv_tools.day_select import apply_day_selection_policy

        for d in trip.get("day_plans") or []:
            # Clear prior picks so new hobbies can re-rank (user can re-check after)
            for a in d.get("attractions") or []:
                a["selected"] = False
                a["recommended"] = False
                a.pop("recommend_reason", None)
            picked = apply_day_selection_policy(
                attractions=d.get("attractions"),
                events=d.get("events"),
                meals=d.get("meals") or d.get("meal_pool"),
                overnight=d.get("overnight"),
                profile=profile,
                interests=profile.get("interests"),
                drive_hours=(d.get("drive") or {}).get("hours"),
            )
            d["attractions"] = picked["attractions"]
            d["events"] = picked["events"]
            d["meals"] = picked["meals"]
            d["overnight"] = picked["overnight"]
            d["meal_pool"] = {
                "lunch": list((picked["meals"] or {}).get("lunch") or []),
                "dinner": list((picked["meals"] or {}).get("dinner") or []),
            }
            d["selection_policy"] = picked.get("selection_policy")
        trip["traveler_profile"] = normalize_profile(profile)
        _STATE["trip"] = trip
        return "ok"
    except Exception:  # noqa: BLE001
        return ""


def _sync_profile_to_trip() -> None:
    trip = _STATE.get("trip")
    if isinstance(trip, dict):
        trip["traveler_profile"] = normalize_profile(_STATE.get("traveler_profile"))


@app.get("/api/profile")
def get_profile() -> dict[str, Any]:
    return _profile_payload()


@app.post("/api/profile")
def post_profile(body: ProfileIn) -> dict[str, Any]:
    data = body.model_dump()
    prev = normalize_profile(_STATE.get("traveler_profile"))
    if data.get("answer_question_id") and data.get("answer_text") is not None:
        merged = answer_question(
            _STATE.get("traveler_profile"),
            str(data["answer_question_id"]),
            str(data.get("answer_text") or ""),
        )
    else:
        patch = {
            k: v
            for k, v in data.items()
            if v is not None and k not in ("answer_question_id", "answer_text")
        }
        # Allow clearing hobbies via empty list from the chip UI
        if "interests" in data and data["interests"] is not None:
            patch["interests"] = list(data["interests"] or [])
        merged = merge_profile(_STATE.get("traveler_profile"), patch)
    _STATE["traveler_profile"] = save_profile(PROFILE_PATH, merged)
    _sync_profile_to_trip()
    out = _profile_payload()
    if (merged.get("interests") or []) != (prev.get("interests") or []) or (
        merged.get("food_preferences") or []
    ) != (prev.get("food_preferences") or []):
        if _reapply_trip_selection(merged):
            trip = _STATE.get("trip")
            if isinstance(trip, dict) and trip.get("day_plans"):
                out["trip_plan"] = {"day_plans": trip.get("day_plans")}
                out["day_plans"] = trip.get("day_plans")
                out["selection_refreshed"] = True
    return out


@app.delete("/api/profile")
def delete_profile() -> dict[str, Any]:
    _STATE["traveler_profile"] = clear_profile(PROFILE_PATH)
    _sync_profile_to_trip()
    return _profile_payload()


@app.get("/api/lang")
def get_lang() -> dict[str, Any]:
    lang = normalize_lang(_STATE.get("lang") or "zh")
    return {"lang": lang, "ui": ui_bundle(lang)}


@app.get("/api/task-board")
def get_task_board() -> dict[str, Any]:
    """Live orchestration board for UI polling while a plan is running."""
    board = _STATE.get("task_board") or {
        "graph_id": "g_idle",
        "agent": "orchestrator",
        "label": "编排待命" if normalize_lang(_STATE.get("lang") or "zh") == "zh" else "Orchestrator idle",
        "revision": 0,
        "summary": {"total": 0},
        "nodes": [],
    }
    return board


@app.post("/api/lang")
def set_lang(body: LangIn) -> dict[str, Any]:
    lang = normalize_lang(body.lang)
    _STATE["lang"] = lang
    return {"lang": lang, "ui": ui_bundle(lang), "reply": t("lang_switched", lang)}


def _current_lang(override: str | None = None) -> str:
    if override:
        return normalize_lang(override, default=normalize_lang(_STATE.get("lang") or "zh"))
    return normalize_lang(_STATE.get("lang") or "zh")


def _looks_like_trip_request(text: str) -> bool:
    """Detect corridor trip intents including short '多伦多→千岛湖'."""
    from rv_tools.trip_request import parse_trip_request

    low = text.lower().replace("－", "-").replace("—", "-")
    parsed = parse_trip_request(text)
    if parsed.get("parsed_destination") or (
        parsed.get("parsed_origin") and parsed.get("parsed_destination")
    ):
        if parsed.get("parsed_destination") and (
            parsed.get("parsed_origin")
            or any(tok in text or tok in low for tok in ("天", "日", "day", "行程", "trip", "去", "到", "旅游"))
        ):
            return True
    places = (
        "多伦多",
        "蒙特利尔",
        "montreal",
        "toronto",
        "金斯顿",
        "kingston",
        "渥太华",
        "ottawa",
        "千岛",
        "thousand island",
        "gananoque",
        "温哥华",
        "vancouver",
        "班夫",
        "banff",
        "尼亚加拉",
        "niagara",
    )
    has_place = any(p in text or p in low for p in places)
    if not has_place:
        # generic trip words still need duration/itinerary signal
        generic = ("行程", "旅游", "itinerary", "trip", "沿途", "景点", "游行", "活动")
        if not any(k in text or k in low for k in generic):
            return False
    # Corridor pair shorthand (arrow / 到 / to / 从…到…)
    if re.search(r"从.+到", text) and has_place:
        return True
    if ("多伦多" in text or "toronto" in low) and (
        "千岛" in text or "thousand island" in low or "gananoque" in low
    ):
        return True
    if ("多伦多" in text or "toronto" in low) and ("蒙特利尔" in text or "montreal" in low):
        return True
    if any(tok in text for tok in ("→", "->", "到", "至")) and has_place:
        return True
    return any(
        tok in text or tok in low
        for tok in ("天", "日", "day", "行程", "itinerary", "plan", "旅游")
    )


def _ask_trip_days(
    lang: str,
    *,
    destination: str,
    parsed_origin: str | None = None,
    client_lat: float | None = None,
    client_lng: float | None = None,
) -> dict[str, Any]:
    _STATE["pending_trip"] = {
        "awaiting": "days",
        "destination": destination,
        "parsed_origin": parsed_origin,
        "client_lat": client_lat,
        "client_lng": client_lng,
    }
    reply = (
        f"好的，目的地是 {destination}。请问这次打算玩几天？（例如：2 天、3 天）"
        if lang == "zh"
        else f"Got it — heading to {destination}. How many days? (e.g. 2 or 3 days)"
    )
    return {
        "reply": reply,
        "lang": lang,
        "ui": ui_bundle(lang),
        "profile": _profile_payload(lang),
        "needs_profile": not is_complete(normalize_profile(_STATE.get("traveler_profile"))),
        "needs_days": True,
        "pending_trip": _STATE["pending_trip"],
        "canvas": _STATE.get("canvas"),
        "map": _demo_map_payload(),
    }


def _ask_trip_origin(
    lang: str,
    *,
    destination: str,
    days: int,
    parsed_origin: str | None = None,
    client_lat: float | None = None,
    client_lng: float | None = None,
) -> dict[str, Any]:
    _STATE["pending_trip"] = {
        "awaiting": "origin",
        "destination": destination,
        "days": days,
        "parsed_origin": parsed_origin,
        "client_lat": client_lat,
        "client_lng": client_lng,
    }
    reply = (
        f"好的，目的地是 {destination}（{days} 天）。我没拿到您的当前位置，请问您现在从哪里出发？"
        if lang == "zh"
        else f"Got it — heading to {destination} ({days} days). I couldn't read your current location; where are you starting from?"
    )
    return {
        "reply": reply,
        "lang": lang,
        "ui": ui_bundle(lang),
        "profile": _profile_payload(lang),
        "needs_profile": not is_complete(normalize_profile(_STATE.get("traveler_profile"))),
        "needs_origin": True,
        "pending_trip": _STATE["pending_trip"],
        "canvas": _STATE.get("canvas"),
        "map": _demo_map_payload(),
    }


def _resolve_and_run_trip(
    *,
    lang: str,
    destination: str,
    days: int,
    parsed_origin: str | None,
    client_lat: float | None,
    client_lng: float | None,
) -> dict[str, Any]:
    from rv_tools.trip_request import resolve_trip_origin

    resolved = resolve_trip_origin(
        parsed_origin=parsed_origin,
        client_lat=client_lat,
        client_lng=client_lng,
        lang=lang,
    )
    origin = resolved.get("origin")
    if not origin:
        return _ask_trip_origin(
            lang,
            destination=destination,
            days=days,
            client_lat=client_lat,
            client_lng=client_lng,
        )

    _STATE["pending_trip"] = None
    out = _run_corridor_trip(
        lang=lang,
        origin=str(origin),
        destination=str(destination),
        days=int(days),
    )
    # Annotate reply when origin came from device location
    src = resolved.get("source")
    if src in ("geolocation", "geolocation_coords") and out.get("reply"):
        note = (
            f"（起点按当前位置：{origin}）\n"
            if lang == "zh"
            else f"(Starting from your current location: {origin})\n"
        )
        out["reply"] = note + str(out["reply"])
        out["origin_source"] = src
    return out


def _downloads_from_exports(exports: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for key in ("pdf", "gpx", "geojson", "markdown", "gpx_polyline"):
        path = (exports or {}).get(key)
        url = _artifact_url(path) if path else None
        if url:
            out[key] = url
    return out


def _run_corridor_trip(
    *,
    lang: str,
    origin: str = "Toronto, ON",
    destination: str = "Thousand Islands, ON",
    days: int = 2,
) -> dict[str, Any]:
    plog("API trip request: %s → %s days=%s lang=%s", origin, destination, days, lang)
    profile = normalize_profile(_STATE.get("traveler_profile"))
    if not is_complete(profile):
        ask = ask_prompt(profile, lang=lang)
        reply = ask or (
            "请先在对话里回答几个问题（护照身份、行程日期、起床/睡觉时间）。"
            if lang == "zh"
            else "Please answer a few questions in chat first (passport, dates, wake/sleep times)."
        )
        return {
            "reply": reply,
            "lang": lang,
            "ui": ui_bundle(lang),
            "profile": _profile_payload(lang),
            "needs_profile": True,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    _sync_profile_to_trip()
    out_dir = ARTIFACTS / "trips"
    out_dir.mkdir(parents=True, exist_ok=True)
    trip_id = f"trip_{uuid.uuid4().hex[:8]}"
    _publish_task_board(
        {
            "graph_id": f"g_orch_{trip_id}",
            "agent": "orchestrator",
            "label": "编排 AI（启动中）" if lang == "zh" else "Orchestrator (starting)",
            "revision": 0,
            "summary": {"pending": 1, "total": 1},
            "nodes": [
                {
                    "task_id": "boot",
                    "kind": "intent",
                    "status": "running",
                    "title": "启动编排" if lang == "zh" else "Boot orchestration",
                }
            ],
        }
    )

    web = _STATE["web_agent"]
    search = SearchAgent(
        browse=web.run,
        tools={
            "weather": weather_forecast_tool,
            "immigration_stay": immigration_stay_tool,
            "health_insurance": health_insurance_tool,
            "official_web_lookup": official_web_lookup_tool,
            "route_maps": route_maps_tool,
            "overnight_candidates": overnight_candidates_tool,
            "rv_services": rv_services_tool,
            "local_events": local_events_tool,
            "places_search": places_search_tool,
            "ioverlander_live": _STATE["ioverlander_live"],
        },
    )

    plan = plan_corridor_trip(
        origin=origin,
        destination=destination,
        days=days,
        language=lang,
        start_date=profile.get("trip_start_date"),
        traveler_profile=profile,
        trip_id=trip_id,
        export_dir=str(out_dir / trip_id),
        on_board_publish=_publish_task_board,
        search=search.run,
        tools={
            "route_maps": route_maps_tool,
            "weather": weather_forecast_tool,
            "immigration_stay": immigration_stay_tool,
            "places_search": places_search_tool,
            "local_events": local_events_tool,
            "overnight_candidates": overnight_candidates_tool,
            "rv_services": rv_services_tool,
        },
    )
    mp = plan.get("map") or {}
    route_coords = mp.get("route") or mp.get("overview_coords") or []
    r0 = plan.get("route") or {}
    # Fresh trip state — drop Yosemite canvas pollution
    trip = {
        "trip_id": trip_id,
        "origin": plan.get("origin") or {"place": origin},
        "destination": plan.get("destination") or {"place": destination},
        "language": lang,
        "day_plans": plan.get("day_plans"),
        "window": plan.get("window"),
        "traveler_profile": profile,
        "spatial_hints": {},
        "replan_log": [],
        "needs_replan": False,
        "route": {
            "overview_coords": route_coords,
            "distance_km": r0.get("distance_km"),
            "duration_hours": r0.get("duration_hours"),
            "summary": r0.get("summary"),
            "mode": r0.get("mode") or plan.get("mode"),
            "via_waypoints": [],
            "replanned": False,
        },
        "map_pois": mp.get("pois") or [],
    }
    _STATE["trip"] = trip
    task_board = plan.get("task_board")
    _publish_task_board(task_board)
    downloads = _downloads_from_exports(plan.get("exports"))
    map_out = {
        "route": route_coords,
        "pois": mp.get("pois") or [],
        "avoid_polygons": [],
        "preferred_overnight": None,
        "via_waypoints": [],
        "route_meta": mp.get("route_meta")
        or {
            "distance_km": r0.get("distance_km"),
            "duration_hours": r0.get("duration_hours"),
            "mode": plan.get("mode"),
        },
        "replan_log": [],
        "needs_replan": False,
        "origin": mp.get("origin"),
        "destination": mp.get("destination"),
    }
    return {
        "reply": plan.get("narrative") or "",
        "thinking": thinking_from_corridor(plan, lang),
        "trip_plan": plan,
        "task_board": task_board,
        "downloads": downloads,
        "canvas": _STATE.get("canvas"),
        "map": map_out,
        "lang": lang,
        "ui": ui_bundle(lang),
        "profile": _profile_payload(lang),
        "day_plans": plan.get("day_plans"),
    }


class AnnotateIn(BaseModel):
    kind: str
    ring: list[list[float]] | None = None
    label: str | None = None
    place: dict[str, Any] | None = None
    items: list[dict[str, Any]] | None = None
    lang: str | None = None
    replan: bool | None = True
    live_refresh: bool | None = False


def _artifact_url(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    try:
        rel = p.resolve().relative_to(ARTIFACTS.resolve())
    except ValueError:
        return None
    return f"/artifacts/{rel.as_posix()}"


def _set_canvas_from_post(canvas_post: dict[str, Any] | None) -> dict[str, Any] | None:
    if not canvas_post:
        return None
    layer = canvas_post.get("layer") or {}
    image_ref = layer.get("image_ref")
    url = _artifact_url(image_ref)
    ask = (canvas_post.get("ask_user") or {}).get("prompt")
    canvas = {"image_url": url, "prompt": ask, "raw": canvas_post}
    _STATE["canvas"] = canvas
    return canvas


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@app.get("/api/maps-config")
def maps_config() -> dict[str, Any]:
    """Browser Maps JS key (same project as Routes/Places). Localhost only intended."""
    import os

    key = (os.environ.get("GOOGLE_MAPS_API_KEY") or "").strip()
    return {
        "apiKey": key,
        "enabled": bool(key),
        "hint": None
        if key
        else "缺少 GOOGLE_MAPS_API_KEY；请在 .env 配置并启用 Maps JavaScript API",
    }


@app.get("/api/canvas")
def get_canvas() -> dict[str, Any]:
    return {
        "canvas": _STATE.get("canvas"),
        "trip": _STATE.get("trip"),
        "map": _demo_map_payload(),
    }


@app.get("/api/map")
def get_map() -> dict[str, Any]:
    return _demo_map_payload()


@app.post("/api/canvas/annotate")
def canvas_annotate(body: AnnotateIn) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    return _handle_itinerary_or_annotate(payload)


class ItinerarySelectIn(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)
    lang: str | None = None
    replan: bool | None = True
    live_refresh: bool | None = False


@app.post("/api/itinerary/select")
def itinerary_select(body: ItinerarySelectIn) -> dict[str, Any]:
    """Dedicated endpoint for itinerary checkbox apply / meal refresh."""
    payload = {
        "kind": "select_itinerary_items",
        "items": body.items or [],
        "lang": body.lang,
        "replan": body.replan if body.replan is not None else True,
        "live_refresh": bool(body.live_refresh),
    }
    return _handle_itinerary_or_annotate(payload)


def _handle_itinerary_or_annotate(payload: dict[str, Any]) -> dict[str, Any]:
    _sync_profile_to_trip()
    if payload.get("kind") in (
        "select_itinerary_items",
        "itinerary_select",
        "select_items",
    ):
        payload = {**payload, "kind": "select_itinerary_items"}
        payload["places_fn"] = places_search_tool
    result = apply_canvas_annotation(_STATE.get("trip"), payload)
    if result.get("ok"):
        _STATE["trip"] = result["trip"]
        conf = result.get("confirmation") or ""
        replan_result: dict[str, Any] = {"ok": False}
        do_replan = payload.get("replan", True)
        if do_replan and payload.get("kind") in (
            "avoid_polygon",
            "select_overnight",
            "select_itinerary_items",
        ):
            import os

            use_demo = not bool((os.environ.get("GOOGLE_MAPS_API_KEY") or "").strip())
            replan_result = _run_trip_replan(demo=use_demo)
            if replan_result.get("ok"):
                mode = ((replan_result.get("route") or {}).get("mode")) or (
                    "demo" if use_demo else "live"
                )
                conf = f"{conf} 已改线（{mode}）。"
        return {
            "ok": True,
            "confirmation": conf,
            "replan_log": (_STATE.get("trip") or {}).get("replan_log"),
            "trip": _STATE.get("trip"),
            "day_plans": (_STATE.get("trip") or {}).get("day_plans"),
            "selection_summary": (_STATE.get("trip") or {}).get("selection_summary"),
            "preferred_overnight": result.get("preferred_overnight"),
            "route": replan_result.get("route"),
            "map": _demo_map_payload(),
            "drive_legs": result.get("drive_legs")
            or ((_STATE.get("trip") or {}).get("selection_summary") or {}).get("drive_legs"),
        }
    return {
        "ok": False,
        "confirmation": result.get("error"),
        "replan_log": (_STATE.get("trip") or {}).get("replan_log"),
        "trip": _STATE.get("trip"),
        "map": _demo_map_payload(),
    }


def _run_trip_replan(*, demo: bool = True) -> dict[str, Any]:
    """Apply spatial_hints to recompute route; store on trip for canvas."""
    trip = dict(_STATE.get("trip") or {})
    out = route_replan_tool(
        "route_replan",
        {
            "origin": trip.get("origin") or {"place": "San Francisco, CA"},
            "destination": trip.get("destination") or {"place": "Yosemite National Park, CA"},
            "spatial_hints": trip.get("spatial_hints") or {},
            "base_coords": (trip.get("route") or {}).get("overview_coords")
            or [
                [37.77, -122.42],
                [37.75, -121.45],
                [37.84, -120.85],
                [37.75, -119.59],
            ],
            "demo": demo,
        },
    )
    status = (out.get("field_status") or {}).get("route")
    answers = out.get("answers") or {}
    routes = answers.get("routes") or []
    if status not in ("found", "uncertain") or not routes:
        return {"ok": False, "error": answers.get("error") or "replan failed", "raw": out}
    r0 = routes[0]
    trip["route"] = {
        "overview_coords": r0.get("overview_coords"),
        "overview_polyline": r0.get("overview_polyline"),
        "distance_km": r0.get("distance_km"),
        "duration_hours": r0.get("duration_hours"),
        "via_waypoints": r0.get("via_waypoints") or [],
        "avoid_hits_before": r0.get("avoid_hits_before") or [],
        "avoid_hits_after": r0.get("avoid_hits_after") or [],
        "replanned": r0.get("replanned"),
        "mode": r0.get("mode"),
        "provider": answers.get("provider"),
    }
    log = list(trip.get("replan_log") or [])
    log.append(
        {
            "op": "route_replan",
            "mode": r0.get("mode"),
            "via_count": len(r0.get("via_waypoints") or []),
            "distance_km": r0.get("distance_km"),
            "avoid_hits_before": r0.get("avoid_hits_before"),
            "avoid_hits_after": r0.get("avoid_hits_after"),
            "source": "route_replan",
        }
    )
    trip["replan_log"] = log
    trip["needs_replan"] = False
    _STATE["trip"] = trip
    return {"ok": True, "route": trip["route"], "answers": answers}


def _demo_map_payload() -> dict[str, Any]:
    """Prefer current trip.route (corridor); only fall back to SF→Yosemite fixtures."""
    trip = _STATE.get("trip") or {}
    spatial = trip.get("spatial_hints") or {}
    stored = trip.get("route") or {}
    trip_pois = trip.get("map_pois") or []

    if stored.get("overview_coords"):
        return {
            "route": stored["overview_coords"],
            "pois": trip_pois,
            "avoid_polygons": spatial.get("avoid_polygons") or [],
            "preferred_overnight": spatial.get("preferred_overnight"),
            "via_waypoints": stored.get("via_waypoints") or [],
            "route_meta": {
                "distance_km": stored.get("distance_km"),
                "duration_hours": stored.get("duration_hours"),
                "replanned": stored.get("replanned"),
                "mode": stored.get("mode"),
                "summary": stored.get("summary"),
                "avoid_hits_before": stored.get("avoid_hits_before"),
                "avoid_hits_after": stored.get("avoid_hits_after"),
            },
            "replan_log": trip.get("replan_log") or [],
            "needs_replan": bool(trip.get("needs_replan")),
            "origin": trip.get("origin"),
            "destination": trip.get("destination"),
        }

    # No active corridor trip — legacy Yosemite demo fixtures
    route = [
        [37.77, -122.42],
        [37.75, -121.45],
        [37.84, -120.85],
        [37.75, -119.59],
    ]
    pois = [
        {
            "id": "poi_upper_pines",
            "name": "Fixture Upper Pines Area",
            "lat": 37.76,
            "lng": -119.61,
            "category": "Established Campground",
            "provider": "ioverlander_live",
            "role": "overnight",
        },
        {
            "id": "poi_forest",
            "name": "Fixture Forest Pullout",
            "lat": 37.77,
            "lng": -119.58,
            "category": "Wild Camping",
            "provider": "ioverlander_live",
            "role": "overnight",
            "access": "drive-in",
        },
        {
            "id": "poi_hike",
            "name": "Fixture Hike-In Meadow",
            "lat": 37.79,
            "lng": -119.55,
            "category": "Wild Camping",
            "provider": "demo",
            "role": "overnight_ineligible",
            "access": "hike-in",
            "description": "Hike-in only; no vehicle access.",
        },
        {
            "id": "poi_dump",
            "name": "Fixture Dump Station",
            "lat": 37.745,
            "lng": -119.598,
            "category": "Dump Station",
            "provider": "ioverlander_live",
            "role": "service",
        },
    ]
    return {
        "route": route,
        "pois": pois,
        "avoid_polygons": spatial.get("avoid_polygons") or [],
        "preferred_overnight": spatial.get("preferred_overnight"),
        "via_waypoints": stored.get("via_waypoints") or [],
        "route_meta": {
            "distance_km": stored.get("distance_km"),
            "duration_hours": stored.get("duration_hours"),
            "replanned": stored.get("replanned"),
            "mode": stored.get("mode"),
            "avoid_hits_before": stored.get("avoid_hits_before"),
            "avoid_hits_after": stored.get("avoid_hits_after"),
        },
        "replan_log": trip.get("replan_log") or [],
        "needs_replan": bool(trip.get("needs_replan")),
    }


@app.post("/api/chat")
def chat(body: ChatIn) -> dict[str, Any]:
    text = body.message.strip()
    if body.lang:
        _STATE["lang"] = normalize_lang(body.lang)
    lang = _current_lang()
    _STATE["messages"].append({"role": "user", "text": text})

    if text.startswith("/lang") or text.lower().startswith("lang "):
        parts = text.split()
        if len(parts) >= 2:
            lang = normalize_lang(parts[1])
            _STATE["lang"] = lang
        return {
            "reply": t("lang_switched", lang),
            "lang": lang,
            "ui": ui_bundle(lang),
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if text.startswith("/help"):
        return {
            "reply": t("help", lang),
            "lang": lang,
            "ui": ui_bundle(lang),
            "profile": _profile_payload(lang),
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    # Reset remembered traveler profile
    if text.startswith("/reset") or text.lower() in ("reset", "重置", "重置资料", "忘记资料"):
        _STATE["traveler_profile"] = clear_profile(PROFILE_PATH)
        _STATE["pending_trip"] = None
        _sync_profile_to_trip()
        reply = (
            "已清除记住的出行资料。我会用对话再问一遍需要的信息。"
            if lang == "zh"
            else "Cleared remembered profile. I'll ask again in chat."
        )
        p = _profile_payload(lang)
        return {
            "reply": reply + (("\n\n" + p["ask"]) if p.get("ask") else ""),
            "lang": lang,
            "ui": ui_bundle(lang),
            "profile": p,
            "needs_profile": not p["complete"],
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    # Answer current interview question from free chat text
    prev_profile = normalize_profile(_STATE.get("traveler_profile"))
    pending = next_question(prev_profile, lang=lang)
    looks_trip = text.startswith("/trip") or _looks_like_trip_request(text)

    # Resume trip planning when we previously asked for days / start location
    pending_trip = _STATE.get("pending_trip")
    if (
        isinstance(pending_trip, dict)
        and pending_trip.get("awaiting") == "days"
        and not text.startswith("/")
    ):
        from rv_tools.trip_request import parse_days, parse_trip_request

        parsed_ans = parse_trip_request(text)
        if parsed_ans.get("days_missing") and not re.search(
            r"\d+\s*天|\d+\s*-?\s*days?|[两二三四五六七八九十]天", text, re.I
        ):
            return _ask_trip_days(
                lang,
                destination=str(pending_trip.get("destination") or "Thousand Islands, ON"),
                parsed_origin=pending_trip.get("parsed_origin"),
                client_lat=body.client_lat
                if body.client_lat is not None
                else pending_trip.get("client_lat"),
                client_lng=body.client_lng
                if body.client_lng is not None
                else pending_trip.get("client_lng"),
            )
        days = int(parsed_ans.get("days") or parse_days(text, default=2))
        return _resolve_and_run_trip(
            lang=lang,
            destination=str(pending_trip.get("destination") or "Thousand Islands, ON"),
            days=days,
            parsed_origin=pending_trip.get("parsed_origin"),
            client_lat=body.client_lat
            if body.client_lat is not None
            else pending_trip.get("client_lat"),
            client_lng=body.client_lng
            if body.client_lng is not None
            else pending_trip.get("client_lng"),
        )

    if (
        isinstance(pending_trip, dict)
        and pending_trip.get("awaiting") == "origin"
        and not text.startswith("/")
        and not looks_trip
    ):
        from rv_tools.trip_request import normalize_place, parse_trip_request

        # Prefer an explicit place in this message; else try browser coords again
        origin_guess = normalize_place(text)
        if not origin_guess:
            parsed_ans = parse_trip_request(text)
            origin_guess = parsed_ans.get("parsed_origin")
        if origin_guess or body.client_lat is not None:
            return _resolve_and_run_trip(
                lang=lang,
                destination=str(pending_trip.get("destination") or "Thousand Islands, ON"),
                days=int(pending_trip.get("days") or 2),
                parsed_origin=origin_guess,
                client_lat=body.client_lat
                if body.client_lat is not None
                else pending_trip.get("client_lat"),
                client_lng=body.client_lng
                if body.client_lng is not None
                else pending_trip.get("client_lng"),
            )
        return _ask_trip_origin(
            lang,
            destination=str(pending_trip.get("destination") or "Thousand Islands, ON"),
            days=int(pending_trip.get("days") or 2),
            client_lat=pending_trip.get("client_lat"),
            client_lng=pending_trip.get("client_lng"),
        )

    if pending and not text.startswith("/") and not looks_trip:
        before = dict(prev_profile)
        merged = answer_question(prev_profile, str(pending["id"]), text)
        # Also merge any other fields the user volunteered in the same message
        merged = parse_profile_from_text(text, current=merged)
        _STATE["traveler_profile"] = save_profile(PROFILE_PATH, merged)
        _sync_profile_to_trip()
        p = _profile_payload(lang)
        if merged == before or (
            pending["id"]
            in (
                "wake_time",
                "sleep_time",
                "entry_date",
                "trip_start_date",
                "transport_modes",
                "interests",
            )
            and not (
                merged.get(pending["id"])
                if pending["id"] not in ("transport_modes", "interests")
                else (
                    (merged.get("transport_modes") or merged.get("primary_transport"))
                    if pending["id"] == "transport_modes"
                    else merged.get("interests")
                )
            )
        ):
            # Failed to parse — re-ask
            reply = (
                f"没能识别，请再试一次。\n{pending['prompt']}"
                if lang == "zh"
                else f"I couldn't parse that — please try again.\n{pending['prompt']}"
            )
        elif p["complete"]:
            reply = (
                f"已记住：{p['summary']}。可以说「多伦多到千岛湖」开始规划。"
                if lang == "zh"
                else f"Saved: {p['summary']}. You can start planning (e.g. Toronto→Thousand Islands)."
            )
        else:
            nxt = p.get("pending_question") or {}
            reply = (
                f"收到。{nxt.get('prompt') or p.get('ask')}"
                if lang == "zh"
                else f"Got it. {nxt.get('prompt') or p.get('ask')}"
            )
        return {
            "reply": reply,
            "lang": lang,
            "ui": ui_bundle(lang),
            "profile": p,
            "needs_profile": not p["complete"],
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    # Opportunistic merge when user volunteers info while chatting commands
    merged = parse_profile_from_text(text, current=prev_profile)
    pref_note = preference_update_summary(prev_profile, merged, lang=lang)
    if merged != prev_profile:
        _STATE["traveler_profile"] = save_profile(PROFILE_PATH, merged)
        _sync_profile_to_trip()

    # Preference-only chat — always confirm hobby/food statements (even if unchanged)
    from rv_tools.food_prefs import food_intent
    from rv_tools.interests import interest_intent, interest_labels

    pref_chat = (
        bool(pref_note)
        or interest_intent(text)
        or food_intent(text)
    )
    if (
        pref_chat
        and not looks_trip
        and not text.startswith("/")
        and not pending
    ):
        # Ensure hobby text actually lands in memory even when list was already similar
        if interest_intent(text):
            from rv_tools.interests import parse_interests

            ids = parse_interests(text)
            if ids or re.search(r"清空|清除|clear|no\s+hobb", text, re.I):
                if (merged.get("interests") or []) != ids:
                    merged = merge_profile(merged, {"interests": ids})
                    _STATE["traveler_profile"] = save_profile(PROFILE_PATH, merged)
                    _sync_profile_to_trip()
                    pref_note = preference_update_summary(prev_profile, merged, lang=lang)
        p = _profile_payload(lang)
        trip = _STATE.get("trip")
        refresh_hint = ""
        interests_changed = (merged.get("interests") or []) != (
            prev_profile.get("interests") or []
        )
        food_changed = (merged.get("food_preferences") or []) != (
            prev_profile.get("food_preferences") or []
        )
        if interests_changed or food_changed:
            if _reapply_trip_selection(merged):
                trip = _STATE.get("trip")
                if interests_changed and food_changed:
                    refresh_hint = (
                        "；已按新爱好/口味重排当前行程预选（完整沿途重搜请再点规划）"
                        if lang == "zh"
                        else "; re-ranked picks for new hobbies/food (say plan again to re-search along route)"
                    )
                elif interests_changed:
                    refresh_hint = (
                        "；已按新爱好重排景点预选（完整沿途重搜请再点规划）"
                        if lang == "zh"
                        else "; re-ranked sight picks for new hobbies (plan again to re-search along route)"
                    )
                else:
                    refresh_hint = (
                        "；已按新口味重排当前行程的午餐/晚餐预选"
                        if lang == "zh"
                        else "; re-ranked lunch/dinner picks on the current trip"
                    )
        hobby_labels = interest_labels(merged.get("interests"), lang=lang)
        if pref_note:
            reply = (
                f"好的，已更新记忆：{pref_note}{refresh_hint}。\n已记住：{p['summary']}"
                if lang == "zh"
                else f"Updated memory: {pref_note}{refresh_hint}.\nRemembered: {p['summary']}"
            )
        else:
            reply = (
                f"好的，已记住爱好：{'、'.join(hobby_labels) or '（无）'}。\n已记住：{p['summary']}"
                if lang == "zh"
                else f"Got it — hobbies: {', '.join(hobby_labels) or '(none)'}.\nRemembered: {p['summary']}"
            )
        out = {
            "reply": reply,
            "lang": lang,
            "ui": ui_bundle(lang),
            "profile": p,
            "needs_profile": not p["complete"],
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }
        if isinstance(trip, dict) and trip.get("day_plans"):
            out["trip_plan"] = {"day_plans": trip.get("day_plans")}
            out["day_plans"] = trip.get("day_plans")
        return out

    if text.startswith("/profile") or text.startswith("/资料"):
        p = _profile_payload(lang)
        reply = (
            f"当前已记住：{p['summary']}"
            + (("\n\n" + p["ask"]) if p.get("ask") else ("\n\n资料已齐全。" if lang == "zh" else "\n\nProfile complete."))
            if lang == "zh"
            else f"Remembered: {p['summary']}"
            + (("\n\n" + p["ask"]) if p.get("ask") else "\n\nProfile complete.")
        )
        return {
            "reply": reply,
            "lang": lang,
            "ui": ui_bundle(lang),
            "profile": p,
            "needs_profile": not p["complete"],
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if looks_trip:
        from rv_tools.trip_request import parse_trip_request

        parsed = parse_trip_request(text)
        plog(
            "chat trip parse: text=%r origin=%s dest=%s days=%s missing_origin=%s geo=(%s,%s)",
            text[:160],
            parsed.get("parsed_origin"),
            parsed.get("parsed_destination"),
            parsed.get("days"),
            parsed.get("origin_missing"),
            body.client_lat,
            body.client_lng,
        )
        destination = parsed.get("parsed_destination") or parsed.get("destination")
        if not destination:
            reply = (
                "想去哪里玩？可以说「去蒙特利尔三天」或「从多伦多到千岛湖」。"
                if lang == "zh"
                else "Where would you like to go? e.g. “to Montreal for 3 days” or “Toronto to Thousand Islands”."
            )
            return {
                "reply": reply,
                "lang": lang,
                "ui": ui_bundle(lang),
                "profile": _profile_payload(lang),
                "needs_profile": not is_complete(normalize_profile(_STATE.get("traveler_profile"))),
                "canvas": _STATE.get("canvas"),
                "map": _demo_map_payload(),
            }
        days = int(parsed.get("days") or 2)
        if parsed.get("days_missing"):
            return _ask_trip_days(
                lang,
                destination=str(destination),
                parsed_origin=parsed.get("parsed_origin"),
                client_lat=body.client_lat,
                client_lng=body.client_lng,
            )
        return _resolve_and_run_trip(
            lang=lang,
            destination=str(destination),
            days=days,
            parsed_origin=parsed.get("parsed_origin"),
            client_lat=body.client_lat,
            client_lng=body.client_lng,
        )

    if text.startswith("/plan"):
        from rv_llm import LLMClient

        web = _STATE["web_agent"]
        search = SearchAgent(
            browse=web.run,
            tools={
                "weather": weather_forecast_tool,
                "ioverlander_search": ioverlander_search_tool,
                "ioverlander_live": _STATE["ioverlander_live"],
                "ridb_search": ridb_search_tool,
                "places_search": places_search_tool,
                "overnight_candidates": overnight_candidates_tool,
                "rv_services": rv_services_tool,
                "local_events": local_events_tool,
                "immigration_stay": immigration_stay_tool,
                "health_insurance": health_insurance_tool,
                "official_web_lookup": official_web_lookup_tool,
            },
        )
        planner = PlannerAgent(
            search=search.run,
            tools={
                "route_maps": route_maps_tool,
                "weather": weather_forecast_tool,
                "ioverlander_search": ioverlander_search_tool,
                "ioverlander_live": _STATE["ioverlander_live"],
                "ridb_search": ridb_search_tool,
                "places_search": places_search_tool,
                "overnight_candidates": overnight_candidates_tool,
                "rv_services": rv_services_tool,
                "local_events": local_events_tool,
                "immigration_stay": immigration_stay_tool,
                "health_insurance": health_insurance_tool,
                "official_web_lookup": official_web_lookup_tool,
            },
            llm=LLMClient.from_yaml(ROOT / "config" / "llm.yaml"),
        )
        prev = _STATE.get("trip") or {}
        overnight = {
            "daily_drive": {"max_hours": 5, "avoid_night_driving": True},
            "hookup": {"level": "full_hookup", "must_have": ["electric", "water", "sewer"]},
            "arrival_window": {"latest_local": "17:30", "hard": False},
            "site_style": {"allow_boondock": False, "allow_private_campground": True},
        }
        overnight.update(prev.get("overnight") or {})
        out = planner.plan(
            {
                "trip_id": f"trip_{uuid.uuid4().hex[:8]}",
                "origin": {"place": "San Francisco, CA"},
                "destination": {"place": "Yosemite National Park, CA"},
                "overnight": overnight,
                "spatial_hints": prev.get("spatial_hints") or {},
            }
        )
        gpx_note = ""
        routes = (out.get("route") or {}).get("routes") or []
        if routes and routes[0].get("overview_polyline"):
            gpx_path = ARTIFACTS / f"{out['trip_id']}.gpx"
            gpx_path.write_text(
                polyline_to_gpx(routes[0]["overview_polyline"], name=out["trip_id"]),
                encoding="utf-8",
            )
            out["gpx_path"] = str(gpx_path)
            gpx_note = f"\nGPX: {_artifact_url(str(gpx_path))}"
        trip = dict(prev)
        trip["trip_id"] = out.get("trip_id") or trip.get("trip_id")
        trip["needs_replan"] = False
        if routes:
            r0p = routes[0]
            coords = r0p.get("overview_coords")
            if not coords and r0p.get("overview_polyline"):
                from rv_tools.maps import decode_polyline

                coords = [[a, b] for a, b in decode_polyline(r0p["overview_polyline"])]
            trip["route"] = {
                "overview_coords": coords,
                "overview_polyline": r0p.get("overview_polyline"),
                "distance_km": r0p.get("distance_km"),
                "duration_hours": r0p.get("duration_hours"),
                "via_waypoints": r0p.get("via_waypoints") or [],
                "avoid_hits_before": r0p.get("avoid_hits_before") or [],
                "avoid_hits_after": r0p.get("avoid_hits_after") or [],
                "replanned": r0p.get("replanned"),
                "mode": r0p.get("mode"),
            }
        elif trip.get("spatial_hints"):
            _STATE["trip"] = trip
            _run_trip_replan(demo=True)
            trip = dict(_STATE["trip"])
        _STATE["trip"] = trip
        r0 = routes[0] if routes else (trip.get("route") or {})
        status = out.get("status") or "unknown"
        dist = r0.get("distance_km")
        hours = r0.get("duration_hours")
        n_legs = len(out.get("day_legs") or [])
        if lang == "zh":
            reply = (
                f"旧版 /plan 演示完成（San Francisco → Yosemite）。"
                f"状态 {status}，约 {dist} km / {hours} h，共 {n_legs} 段。"
                f"{' 已导出 GPX。' if gpx_note else ''}"
                "完整行程请用「多伦多→千岛湖」或自然语言描述。"
            )
        else:
            reply = (
                f"Legacy /plan demo done (San Francisco → Yosemite). "
                f"Status {status}, ~{dist} km / {hours} h, {n_legs} legs."
                f"{' GPX exported.' if gpx_note else ''} "
                "For a full itinerary, use Toronto→Thousand Islands or describe your trip."
            )
        downloads: dict[str, str] = {}
        if out.get("gpx_path"):
            url = _artifact_url(out["gpx_path"])
            if url:
                downloads["gpx"] = url
        think = thinking_from_planner(out, lang)
        # Keep raw planner JSON in thinking only (not user-facing reply)
        detail = {
            "open_questions": out.get("open_questions"),
            "day_legs": out.get("day_legs"),
            "risk_notes": out.get("risk_notes"),
            "spatial_hints": trip.get("spatial_hints"),
            "route_meta": {
                "replanned": r0.get("replanned"),
                "via_waypoints": r0.get("via_waypoints"),
                "mode": r0.get("mode"),
            },
            "replan_log": trip.get("replan_log") or [],
        }
        steps = list((think or {}).get("steps") or [])
        steps.append(
            {
                "kind": "debug",
                "title": "规划详情 / Plan detail" if lang == "zh" else "Plan detail",
                "detail": json.dumps(detail, ensure_ascii=False, indent=2)[:4000],
            }
        )
        think = {**(think or {}), "steps": steps}
        task_board = out.get("task_board")
        _publish_task_board(task_board)
        return {
            "reply": reply,
            "thinking": think,
            "plan": out,
            "task_board": task_board,
            "downloads": downloads,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
            "lang": lang,
        }

    if text.startswith("/replan"):
        live = "live" in text.lower()
        result = _run_trip_replan(demo=not live)
        if not result.get("ok"):
            return {
                "reply": f"改线失败: {result.get('error')}",
                "canvas": _STATE.get("canvas"),
                "map": _demo_map_payload(),
            }
        route = result["route"]
        return {
            "reply": (
                "改线完成\n"
                + json.dumps(
                    {
                        "distance_km": route.get("distance_km"),
                        "duration_hours": route.get("duration_hours"),
                        "via_waypoints": route.get("via_waypoints"),
                        "avoid_hits_before": route.get("avoid_hits_before"),
                        "avoid_hits_after": route.get("avoid_hits_after"),
                        "mode": route.get("mode"),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            ),
            "route": route,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if text.startswith("/services"):
        out = rv_services_tool(
            "rv_services",
            {
                "demo": True,
                "corridor_km": 40,
                "day_legs": [
                    {"day_index": 1, "distance_km": 200},
                    {"day_index": 2, "distance_km": 180},
                ],
            },
        )
        answers = out.get("answers") or {}
        slim = {
            "tank_plan": answers.get("tank_plan"),
            "services": [
                {
                    "name": s.get("name"),
                    "service_types": s.get("service_types"),
                    "must_stop_before": s.get("must_stop_before"),
                }
                for s in (answers.get("services") or [])
            ],
        }
        return {
            "reply": "沿途 RV 补给 + must_stop_before（demo）:\n"
            + json.dumps(slim, ensure_ascii=False, indent=2),
            "rv_services": answers,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if text.startswith("/events"):
        want_live = "live" in text.lower().split()
        out = local_events_tool(
            "local_events",
            {
                "lat": 37.75,
                "lng": -119.59,
                "radius_km": 120,
                "demo": False if want_live else None,
            },
        )
        answers = out.get("answers") or {}
        slim = answers.get("events") or []
        mode = answers.get("mode") or ("live" if want_live else "auto")
        return {
            "reply": f"当地事件（{mode}）:\n" + json.dumps(slim, ensure_ascii=False, indent=2),
            "local_events": answers,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if text.startswith("/immigration") or text.startswith("/compliance"):
        from rv_tools.traveler_profile import immigration_args_from_profile

        confirm = "confirm" in text.lower().split()
        profile = normalize_profile(_STATE.get("traveler_profile"))
        trip = _STATE.get("trip") or {}
        window = (trip.get("window") if isinstance(trip.get("window"), dict) else None) or {}
        dest = ((trip.get("destination") or {}) if isinstance(trip.get("destination"), dict) else {}).get(
            "place"
        ) or "Thousand Islands, ON"
        args = immigration_args_from_profile(
            profile,
            destination=str(dest),
            trip_end_date=window.get("end") or profile.get("trip_start_date"),
            confirm_human=confirm,
        )
        if not profile.get("passport_identity") and not profile.get("traveler_status"):
            # Fall back to prior demo defaults only when profile empty
            args.setdefault("from_country", "US")
            args.setdefault("traveler_status", "us_citizen")
            args.setdefault("passport_expiry", "2030-01-01")
        out = immigration_stay_tool("immigration_stay", args)
        a = out.get("answers") or {}
        slim = {
            "status": out.get("status"),
            "used_profile": profile_summary(profile, lang=_current_lang()),
            "args": {
                "from_country": args.get("from_country"),
                "to_country": args.get("to_country"),
                "traveler_status": args.get("traveler_status"),
                "entry_date": args.get("entry_date"),
                "trip_end_date": args.get("trip_end_date"),
            },
            "entry_documents": a.get("entry_documents"),
            "max_stay_days": a.get("max_stay_days"),
            "hard_blocks": a.get("hard_blocks"),
            "followups": a.get("followups_suggested"),
            "disclaimer": a.get("disclaimer"),
            "human_confirmed": a.get("human_confirmed"),
        }
        return {
            "reply": "跨境入境摘要（legal_sensitive）:\n"
            + json.dumps(slim, ensure_ascii=False, indent=2),
            "immigration_stay": a,
            "profile": _profile_payload(_current_lang()),
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if text.startswith("/insurance"):
        confirm = "confirm" in text.lower().split()
        out = health_insurance_tool(
            "health_insurance",
            {
                "countries": ["CA", "US"],
                "has_auto_liability": True if confirm else None,
                "has_travel_medical": True if confirm else None,
                "confirm_human": confirm,
            },
        )
        a = out.get("answers") or {}
        slim = {
            "status": out.get("status"),
            "checks": a.get("checks"),
            "followups": a.get("followups_suggested"),
            "disclaimer": a.get("disclaimer"),
        }
        return {
            "reply": "保险合规摘要（legal_sensitive）:\n"
            + json.dumps(slim, ensure_ascii=False, indent=2),
            "health_insurance": a,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    if text.startswith("/demo-canvas"):
        demo_dir = ARTIFACTS / "ui_demo"
        demo_dir.mkdir(parents=True, exist_ok=True)
        # generate a simple PNG via Pillow
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (960, 540), (24, 36, 48))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 40, 920, 500], outline=(61, 156, 240), width=3)
        draw.text((70, 80), "RV Canvas U0 demo", fill=(231, 238, 246))
        draw.text((70, 130), "Read-only image post from agent", fill=(143, 163, 184))
        draw.ellipse([120, 220, 280, 380], outline=(62, 207, 142), width=4)
        path = demo_dir / "demo.png"
        img.save(path)
        canvas = _set_canvas_from_post(
            {
                "layer": {"kind": "diagram", "image_ref": str(path)},
                "ask_user": {"prompt": "这是演示贴图（只读）。Phase 2 起可在此标注。"},
            }
        )
        return {"reply": "已向画布推送演示图像。", "canvas": canvas}

    if text.startswith("/resume"):
        handle = _STATE.get("resume_handle")
        if not handle:
            return {"reply": "当前没有可续跑的暂停任务。", "canvas": _STATE.get("canvas")}
        result = _STATE["web_agent"].resume(handle)
        canvas = _set_canvas_from_post(result.canvas_post)
        if result.status == "paused_for_login":
            _STATE["resume_handle"] = result.resume_handle
            return {
                "reply": "仍在登录页。请在浏览器完成登录后再点继续。",
                "canvas": canvas,
                "resume_handle": result.resume_handle,
                "browse_result": result.model_dump(),
            }
        _STATE["resume_handle"] = result.resume_handle if result.status in (
            "paused_for_login",
            "needs_human",
        ) else None
        return {
            "reply": f"续跑结束：status={result.status}",
            "canvas": canvas,
            "resume_handle": _STATE["resume_handle"],
            "browse_result": result.model_dump(),
        }

    if text.startswith("/browse"):
        # /browse https://example.com goal...
        parts = text.split(maxsplit=2)
        url = parts[1] if len(parts) > 1 else "https://example.com"
        goal = parts[2] if len(parts) > 2 else "Summarize the page title and finish"
        task = BrowseTask(
            browse_id=f"br_{uuid.uuid4().hex[:8]}",
            start_url=url,
            goal=goal,
        )
        result = _STATE["web_agent"].run(task)
        canvas = _set_canvas_from_post(result.canvas_post)
        if result.resume_handle:
            _STATE["resume_handle"] = result.resume_handle
        return {
            "reply": f"Browse 结束：status={result.status}\n{result.error or ''}",
            "canvas": canvas,
            "resume_handle": _STATE.get("resume_handle"),
            "browse_result": result.model_dump(),
        }

    if text.startswith("/ioverlander"):
        # /ioverlander 37.75 -119.59
        # /ioverlander demo 37.75 -119.59
        parts = text.split()
        use_demo = len(parts) > 1 and parts[1].lower() == "demo"
        try:
            if use_demo:
                lat = float(parts[2]) if len(parts) > 2 else 37.75
                lng = float(parts[3]) if len(parts) > 3 else -119.59
            else:
                lat = float(parts[1]) if len(parts) > 1 else 37.75
                lng = float(parts[2]) if len(parts) > 2 else -119.59
        except ValueError:
            return {
                "reply": "用法: /ioverlander [demo] <lat> <lng>",
                "canvas": _STATE.get("canvas"),
            }
        out = _STATE["ioverlander_live"](
            "ioverlander_live",
            {"lat": lat, "lng": lng, "radius_km": 40, "max_places": 6, "use_demo": use_demo},
        )
        answers = out.get("answers") or {}
        if answers.get("resume_handle"):
            _STATE["resume_handle"] = answers["resume_handle"]
        canvas = _set_canvas_from_post(answers.get("canvas_post"))
        preview = [
            {
                "name": p.get("name"),
                "category": p.get("category"),
                "electricity": p.get("electricity"),
                "water": p.get("water"),
                "sewer_dump": p.get("sewer_dump"),
                "price": p.get("price"),
                "bears_wildlife": p.get("bears_wildlife"),
            }
            for p in (answers.get("places") or [])[:6]
        ]
        return {
            "reply": (
                f"iOverlander live status={answers.get('status')}\n"
                + json.dumps(
                    {
                        "count": answers.get("count"),
                        "export_paths": answers.get("export_paths"),
                        "hint": answers.get("hint"),
                        "places": preview,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            ),
            "canvas": canvas,
            "resume_handle": _STATE.get("resume_handle"),
            "ioverlander_live": answers,
        }

    if text.startswith("/overnight"):
        # /overnight [llm] [lat lng]
        parts = text.split()
        use_llm = any(p.lower() == "llm" for p in parts[1:])
        nums = [p for p in parts[1:] if p.lower() != "llm"]
        try:
            lat = float(nums[0]) if len(nums) > 0 else 37.75
            lng = float(nums[1]) if len(nums) > 1 else -119.59
        except ValueError:
            return {
                "reply": "用法: /overnight [llm] [lat lng]",
                "canvas": _STATE.get("canvas"),
                "map": _demo_map_payload(),
            }
        out = overnight_candidates_tool(
            "overnight_candidates",
            {
                "lat": lat,
                "lng": lng,
                "radius_m": 35000,
                "max_results": 10,
                "use_llm": use_llm,
                "context": {"source": "ui_chat", "vehicle": "RV"},
                "overnight": {
                    "hookup": {"level": "full_hookup", "must_have": ["electric", "water"]},
                    "site_style": {"allow_boondock": True, "allow_private_campground": True},
                },
            },
        )
        answers = out.get("answers") or {}
        cands = answers.get("candidates") or []
        preview = [
            {
                "score": c.get("score"),
                "llm_rank": c.get("llm_rank"),
                "llm_rationale": c.get("llm_rationale"),
                "name": c.get("name"),
                "provider": c.get("provider"),
                "distance_km": c.get("distance_km"),
                "category": c.get("category"),
            }
            for c in cands[:8]
        ]
        return {
            "reply": (
                "过夜候选"
                + ("（含 LLM 重排）" if use_llm else "（规则分）")
                + ":\n"
                + json.dumps(
                    {
                        "llm_rerank": answers.get("llm_rerank"),
                        "excluded_count": answers.get("excluded_count"),
                        "top": preview,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            ),
            "overnight": answers,
            "canvas": _STATE.get("canvas"),
            "map": _demo_map_payload(),
        }

    return {
        "reply": (
            "可用命令：\n"
            "/plan — 跑规划器+天气（会带上画布标注）\n"
            "/replan — 按避让/营地点选改线（加 live 走 Google Routes）\n"
            "/services — 沿途 RV 补给 demo\n"
            "/events — 当地事件（有密钥则 live，否则 demo）\n"
            "/events live — 强制 Ticketmaster\n"
            "/immigration [confirm] — 跨境入境规则摘要\n"
            "/insurance [confirm] — 医保/车险规则摘要\n"
            "/overnight [llm] [lat lng] — 过夜候选（可选 LLM 重排）\n"
            "/ioverlander [demo] [lat lng] — 登录后实勘探取附近点并导出 GPX/CSV\n"
            "/demo-canvas — 演示只读贴图\n"
            "/browse <url> [goal] — 启动网页智能体\n"
            "/resume — 登录暂停后续跑"
        ),
        "canvas": _STATE.get("canvas"),
        "map": _demo_map_payload(),
    }


@app.get("/demo/login", response_class=HTMLResponse)
def demo_login() -> str:
    return """
    <html><body style="font-family:sans-serif;padding:40px">
    <h2>Checkpoint 1 — Test Login</h2>
    <p>This is a fake login page for agent pause/resume.</p>
    <form method="post" action="/demo/login">
      <div><label>User <input name="user" value="demo"/></label></div>
      <div><label>Pass <input name="password" type="password" value="demo"/></label></div>
      <button type="submit">Sign in</button>
    </form>
    </body></html>
    """


@app.post("/demo/login")
def demo_login_post(user: str = Form("demo"), password: str = Form("demo")) -> RedirectResponse:
    _ = (user, password)
    return RedirectResponse(url="/demo/home", status_code=303)


@app.get("/demo/home", response_class=HTMLResponse)
def demo_home() -> str:
    return """
    <html><body style="font-family:sans-serif;padding:40px">
    <h2>Welcome — login success</h2>
    <p id="ok">You are signed in. Agent may resume and finish.</p>
    </body></html>
    """


@app.get("/demo/date", response_class=HTMLResponse)
def demo_date() -> str:
    return """
    <html><body style="font-family:sans-serif;padding:40px">
    <h2>Date Widget Demo</h2>
    <p>Pick a departure date for the RV trip.</p>
    <label>Departure <input id="depart" name="depart" type="date" /></label>
    <p id="status">No date yet.</p>
    <script>
      const el = document.getElementById('depart');
      el.addEventListener('change', () => {
        document.getElementById('status').textContent = 'Selected: ' + el.value;
      });
    </script>
    </body></html>
    """


@app.get("/demo/ioverlander", response_class=HTMLResponse)
def demo_ioverlander(lat: float = 37.75, lng: float = -119.59) -> str:
    """Fake iOverlander nearby list for agent extract tests (no login)."""
    places = [
        {
            "name": "Fixture Upper Pines Area",
            "lat": lat + 0.01,
            "lng": lng - 0.02,
            "category": "Established Campground",
            "electricity": "30A",
            "water": "potable",
            "sewer_dump": "yes",
            "price": "36 USD / night",
            "bears_wildlife": "bears - food lockers required",
            "wifi": "no",
            "showers": "yes",
            "toilets": "yes",
            "big_rig": "limited",
            "last_verified": "2026-08-01",
            "rating_or_sentiment": "busy but reliable hookups",
            "reviews_summary": "Travelers like hookups; expect generators quiet hours.",
            "recent_reviews": ["Full hookups worked.", "Bear box was full on weekend."],
            "description": "Demo campground near corridor.",
            "url": "http://127.0.0.1:8787/demo/ioverlander",
        },
        {
            "name": "Fixture Forest Pullout",
            "lat": lat + 0.02,
            "lng": lng + 0.01,
            "category": "Wild Camping",
            "electricity": "no",
            "water": "no",
            "sewer_dump": "no",
            "price": "free",
            "bears_wildlife": "bears possible",
            "wifi": "no",
            "showers": "no",
            "toilets": "no",
            "big_rig": "no",
            "last_verified": "2026-07-15",
            "rating_or_sentiment": "quiet boondock",
            "reviews_summary": "Level-ish pullout; pack out trash.",
            "recent_reviews": ["Stayed one night, quiet.", "No services."],
            "description": "Demo wild camping spot.",
            "url": "http://127.0.0.1:8787/demo/ioverlander",
        },
        {
            "name": "Fixture Dump Station",
            "lat": lat - 0.005,
            "lng": lng - 0.008,
            "category": "Dump Station",
            "electricity": "no",
            "water": "non-potable rinse",
            "sewer_dump": "yes",
            "price": "10 USD",
            "bears_wildlife": "none noted",
            "wifi": "no",
            "showers": "no",
            "toilets": "yes",
            "big_rig": "yes",
            "last_verified": "2026-06-20",
            "rating_or_sentiment": "easy access dump",
            "reviews_summary": "Working dump with rinse water.",
            "recent_reviews": ["Hose available."],
            "description": "Demo sanitation dump.",
            "url": "http://127.0.0.1:8787/demo/ioverlander",
        },
    ]
    blob = json.dumps({"search_center": {"lat": lat, "lng": lng}, "places": places}, ensure_ascii=False)
    cards = []
    for p in places:
        cards.append(
            f"<article class='place'><h3>{p['name']}</h3>"
            f"<p>category: {p['category']} | lat={p['lat']} lng={p['lng']}</p>"
            f"<p>electricity: {p['electricity']} | water: {p['water']} | sewer_dump: {p['sewer_dump']}</p>"
            f"<p>price: {p['price']} | bears_wildlife: {p['bears_wildlife']}</p>"
            f"<p>reviews: {p['reviews_summary']}</p></article>"
        )
    return f"""
    <html><body style="font-family:sans-serif;padding:24px;max-width:900px">
    <h2>iOverlander Demo Nearby</h2>
    <p>Fake nearby list for agent extract (no real iOverlander login).</p>
    <p>Center: {lat}, {lng}</p>
    {''.join(cards)}
    <pre id="places-json">{blob}</pre>
    </body></html>
    """


@app.get("/demo/reserve", response_class=HTMLResponse)
def demo_reserve() -> str:
    """Campground reservation form with date widgets (S6)."""
    return """
    <html><body style="font-family:sans-serif;padding:40px;max-width:640px">
    <h2>Demo Campground Reservation</h2>
    <p>Book a site at Fixture Valley Campground (synthetic page for agent date filling).</p>
    <form id="reserve" onsubmit="event.preventDefault(); document.getElementById('result').textContent =
      'Booked checkin=' + checkin.value + ' checkout=' + checkout.value + ' site=' + site.value;">
      <div style="margin:12px 0">
        <label>Check-in <input id="checkin" name="checkin" type="date" required /></label>
      </div>
      <div style="margin:12px 0">
        <label>Check-out <input id="checkout" name="checkout" type="date" required /></label>
      </div>
      <div style="margin:12px 0">
        <label>Site type
          <select id="site" name="site">
            <option value="full_hookup">Full hookup</option>
            <option value="electric_only">Electric only</option>
            <option value="tent">Tent</option>
          </select>
        </label>
      </div>
      <button type="submit">Reserve</button>
    </form>
    <p id="result">No reservation yet.</p>
    <pre id="places-json" style="display:none">{"form":"reserve"}</pre>
    </body></html>
    """


@app.get("/favicon.ico")
def favicon() -> dict[str, str]:
    return {"ok": "true"}
