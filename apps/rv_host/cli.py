from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

from rv_agent_planner import PlannerAgent
from rv_agent_search import SearchAgent
from rv_llm import LLMClient, MockLLMClient
from rv_tools.canvas_annotate import apply_canvas_annotation
from rv_tools.compliance import health_insurance_tool, immigration_stay_tool
from rv_tools.events import local_events_tool
from rv_tools.ioverlander import ioverlander_search_tool
from rv_tools.ioverlander_live import make_ioverlander_live_tool
from rv_tools.maps import polyline_to_gpx, route_maps_tool
from rv_tools.official_web import official_web_lookup_tool
from rv_tools.overnight import overnight_candidates_tool
from rv_tools.places import places_search_tool
from rv_tools.reserve import make_reserve_date_tool
from rv_tools.ridb import ridb_search_tool
from rv_tools.route_replan import route_replan_tool
from rv_tools.rv_services import rv_services_tool
from rv_tools.trip_export import write_trip_exports
from rv_tools.weather import weather_forecast_tool


def cmd_doctor(_: argparse.Namespace) -> int:
    import os

    cfg = ROOT / "config" / "llm.yaml"
    print(f"config: {cfg} exists={cfg.exists()}")
    key = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    print(f"GOOGLE_MAPS_API_KEY: {'set' if key else 'MISSING'}")
    from rv_tools.ioverlander import _default_data_dir, load_places

    iodir = _default_data_dir()
    n = len(load_places(iodir))
    print(f"ioverlander data: {iodir} places={n}")
    ridb = bool(os.environ.get("RIDB_API_KEY") or os.environ.get("RECREATION_GOV_API_KEY"))
    print(f"RIDB_API_KEY: {'set' if ridb else 'MISSING (optional)'}")
    tm = bool(os.environ.get("TICKETMASTER_API_KEY") or os.environ.get("TM_API_KEY"))
    print(f"TICKETMASTER_API_KEY: {'set' if tm else 'MISSING (optional)'}")
    try:
        client = LLMClient.from_yaml(cfg)
        roles = list((client.config.get("roles") or {}).keys())
        print(f"llm roles: {roles}")
        print(f"planner model: {client.role_config('planner').get('model')}")
    except Exception as exc:  # noqa: BLE001
        print(f"llm config load error: {exc}")
        return 1
    print("packages: ok")
    return 0


def _default_planner() -> PlannerAgent:
    from rv_agent_web import WebAgent

    web = WebAgent(
        artifacts_dir=ROOT / "artifacts" / "browse",
        headless=True,
        verify_with_vl=False,
    )
    io_live = make_ioverlander_live_tool(web.run)
    search = SearchAgent(
        browse=web.run,
        tools={
            "weather": weather_forecast_tool,
            "ioverlander_search": ioverlander_search_tool,
            "ioverlander_live": io_live,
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
    return PlannerAgent(
        search=search.run,
        tools={
            "route_maps": route_maps_tool,
            "weather": weather_forecast_tool,
            "ioverlander_search": ioverlander_search_tool,
            "ioverlander_live": io_live,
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


def cmd_plan_trip(args: argparse.Namespace) -> int:
    from rv_tools.corridor_trip import plan_corridor_trip

    out_dir = ROOT / "artifacts" / "trips" / f"cli_{args.days}d"
    plan = plan_corridor_trip(
        origin=args.origin,
        destination=args.destination,
        days=int(args.days),
        language=args.lang,
        demo=bool(args.demo) or None,
        export_dir=str(out_dir),
        trip_id=f"cli_{args.days}d",
    )
    slim = {
        "status": plan.get("status"),
        "language": plan.get("language"),
        "mode": plan.get("mode"),
        "route": {
            "distance_km": (plan.get("route") or {}).get("distance_km"),
            "duration_hours": (plan.get("route") or {}).get("duration_hours"),
            "summary": (plan.get("route") or {}).get("summary"),
        },
        "days": [
            {
                "day_index": d.get("day_index"),
                "label": d.get("label"),
                "attractions": [a.get("name") for a in (d.get("attractions") or [])[:3]],
                "events": [e.get("name") for e in (d.get("events") or [])[:2]],
                "overnight": [c.get("name") for c in (d.get("overnight") or [])[:2]],
            }
            for d in (plan.get("day_plans") or [])
        ],
        "exports": plan.get("exports"),
        "narrative": plan.get("narrative"),
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    return 0 if plan.get("status") == "feasible" else 1


def cmd_demo_plan(_: argparse.Namespace) -> int:
    planner = _default_planner()
    out = planner.plan(
        {
            "trip_id": "trip_demo",
            "origin": {"place": "San Francisco, CA"},
            "destination": {"place": "Yosemite National Park, CA"},
            "overnight": {
                "daily_drive": {"max_hours": 5, "avoid_night_driving": True},
                "hookup": {
                    "level": "full_hookup",
                    "amps": "30A",
                    "must_have": ["electric", "water", "sewer"],
                },
                "arrival_window": {"latest_local": "17:30", "hard": False},
                "site_style": {
                    "allow_boondock": False,
                    "allow_private_campground": True,
                    "allow_uncertain_policy_stops": False,
                },
                "budget": {"currency": "USD", "per_night_max": 80},
                "notes": "Prefer quieter sites if possible",
            },
        }
    )
    routes = (out.get("route") or {}).get("routes") or []
    if routes and routes[0].get("overview_polyline"):
        gpx_path = ROOT / "artifacts" / "demo_route.gpx"
        gpx_path.parent.mkdir(parents=True, exist_ok=True)
        gpx_path.write_text(
            polyline_to_gpx(routes[0]["overview_polyline"], name="trip_demo"),
            encoding="utf-8",
        )
        out["gpx_path"] = str(gpx_path)
    # Keep demo output readable
    slim = {
        "trip_id": out.get("trip_id"),
        "status": out.get("status"),
        "overnight": out.get("overnight"),
        "day_legs": out.get("day_legs"),
        "open_questions": out.get("open_questions"),
        "risk_notes": out.get("risk_notes"),
        "route_summary": {
            "distance_km": routes[0].get("distance_km") if routes else None,
            "duration_hours": routes[0].get("duration_hours") if routes else None,
            "summary": routes[0].get("summary") if routes else None,
        },
        "task_results": {
            k: {"status": v.get("status"), "tool": v.get("tool"), "field_status": v.get("field_status")}
            for k, v in (out.get("capability_results") or {}).items()
        },
        "places_preview": _places_preview(out.get("capability_results") or {}),
        "ioverlander_preview": _ioverlander_preview(out.get("capability_results") or {}),
        "gpx_path": out.get("gpx_path"),
        "graph_revision": out.get("graph_revision"),
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    return 0 if out.get("status") in ("draft", "feasible", "needs_user_input") else 1


def _places_preview(results: dict) -> list:
    prev = []
    for v in results.values():
        if v.get("tool") == "places_search":
            places = (v.get("answers") or {}).get("places") or []
            prev.extend([{"name": p.get("name"), "address": p.get("address")} for p in places[:3]])
    return prev


def _ioverlander_preview(results: dict) -> list:
    prev = []
    for v in results.values():
        if v.get("tool") == "ioverlander_search":
            places = (v.get("answers") or {}).get("places") or []
            prev.extend(
                [
                    {
                        "name": p.get("name"),
                        "category": p.get("category"),
                        "distance_km": p.get("distance_km"),
                    }
                    for p in places[:5]
                ]
            )
    return prev


def cmd_llm_switch_smoke(_: argparse.Namespace) -> int:
    mock = MockLLMClient({"planner": '{"hello":1}'})
    r = mock.chat("planner", [{"role": "user", "content": "hi"}])
    assert r.provider == "mock"
    print("llm mock smoke ok", r.content)
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    import socket

    import uvicorn

    from rv_tools.plan_log import PLANNER_LOG, setup_planner_logging

    # Always wipe previous test logs on UI restart
    log_path = setup_planner_logging(clear=True, also_console=True)
    print(f"Planner log (fresh): {log_path}")

    host = (args.host or "0.0.0.0").strip() or "0.0.0.0"
    port = int(args.port)
    # Fail fast with a clear message if the port is taken
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host if host not in ("0.0.0.0", "::") else "0.0.0.0", port))
        except OSError as exc:
            print(
                f"ERROR: cannot bind {host}:{port} — {exc}\n"
                f"Another RV UI (or process) is using this port. "
                f"Close it, or run start.bat again (it frees the port)."
            )
            return 1

    print(f"UI U2 → http://127.0.0.1:{port}/")
    if host in ("0.0.0.0", "::"):
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip and not ip.startswith("127."):
                    print(f"         http://{ip}:{port}/  (LAN)")
        except Exception:  # noqa: BLE001
            pass
        print(f"Listening on {host}:{port} (all interfaces)")
    else:
        print(f"Listening on http://{host}:{port}/")
    print(f"Tail planner log: Get-Content -Wait {PLANNER_LOG}")
    uvicorn.run("rv_host.server:app", host=host, port=port, reload=False)
    return 0


def cmd_checkpoint1(args: argparse.Namespace) -> int:
    from rv_host.checkpoint1 import run_checkpoint1

    report = run_checkpoint1(port=args.port, headless=not args.headed)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 1


def cmd_checkpoint2(_: argparse.Namespace) -> int:
    from rv_host.checkpoint2 import run_checkpoint2

    report = run_checkpoint2()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 1


def cmd_acceptance_report(_: argparse.Namespace) -> int:
    from rv_host.acceptance_report import run_acceptance_report

    report = run_acceptance_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 1


def cmd_checkpoint3(args: argparse.Namespace) -> int:
    from rv_host.checkpoint3 import run_checkpoint3

    report = run_checkpoint3(regenerate=not args.reuse)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 1


def cmd_plugin_new(args: argparse.Namespace) -> int:
    from rv_tools.capability_registry import scaffold_plugin

    out = scaffold_plugin(
        args.capability_id,
        risk_level=args.risk_level,
        force=bool(args.force),
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


def cmd_plugin_list(_: argparse.Namespace) -> int:
    from rv_tools.capability_registry import default_registry

    reg = default_registry()
    rows = [
        {
            "capability_id": p.capability_id,
            "version": p.version,
            "risk_level": p.risk_level,
            "path": str(p.path) if p.path else None,
            "has_module": p.module is not None,
        }
        for p in reg.list()
    ]
    print(json.dumps({"count": len(rows), "plugins": rows}, ensure_ascii=False, indent=2))
    return 0


def cmd_memory_promote(args: argparse.Namespace) -> int:
    from pathlib import Path

    from rv_memory.promotion import PromotionStore, approve, nominate, reject

    store = PromotionStore(Path(args.store) if args.store else None)
    action = args.action
    if action == "nominate":
        item = nominate(
            title=args.title or "untitled strategy",
            content=args.content or "",
            agent=args.agent,
            risk_level=args.risk_level,
            source_class=args.source_class,
            capability_tags=[t for t in (args.tags or "").split(",") if t.strip()],
            kind=args.kind,
            store=store,
        )
        print(json.dumps(item, ensure_ascii=False, indent=2))
        return 0 if item.get("status") == "pending" else 2
    if action == "list":
        items = store.list(status=args.status or None)
        slim = [
            {
                "promotion_id": i.get("promotion_id"),
                "status": i.get("status"),
                "title": (i.get("candidate") or {}).get("title"),
                "gate": i.get("gate"),
                "written_path": i.get("written_path"),
            }
            for i in items
        ]
        print(json.dumps(slim, ensure_ascii=False, indent=2))
        return 0
    if action == "approve":
        out = approve(
            args.id,
            approver=args.by or "human",
            note=args.note or "",
            store=store,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1
    if action == "reject":
        out = reject(args.id, by=args.by or "human", note=args.note or "", store=store)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1
    print(json.dumps({"error": f"unknown action {action}"}, ensure_ascii=False))
    return 1


def cmd_browse(args: argparse.Namespace) -> int:
    """Run L3 WebAgent against a URL (uses Ollama VL by default)."""
    import uuid

    from rv_agent_web import WebAgent
    from rv_contracts.browse import BrowseTask
    from rv_llm import LLMClient

    browse_id = f"br_{uuid.uuid4().hex[:8]}"
    domains = []
    if args.domain:
        domains = [d.strip() for d in args.domain.split(",") if d.strip()]
    else:
        from urllib.parse import urlparse

        host = urlparse(args.url).hostname
        if host:
            domains = [host]

    llm = LLMClient.from_yaml(ROOT / "config" / "llm.yaml")
    agent = WebAgent(
        llm=llm,
        artifacts_dir=ROOT / "artifacts" / "browse",
        headless=not args.headed,
        verify_with_vl=not args.no_verify,
    )
    task = BrowseTask(
        browse_id=browse_id,
        start_url=args.url,
        goal=args.goal,
        allowed_domains=domains,
        limits={
            "max_steps": args.max_steps,
            "timeout_sec": 300,
            "max_fail_streak": 3,
        },
        extract_schema=json.loads(args.extract_schema) if args.extract_schema else {},
    )
    result = agent.run(task)
    print(
        json.dumps(
            {
                "browse_id": result.browse_id,
                "status": result.status,
                "final_url": result.final_url,
                "steps_taken": result.steps_taken,
                "extracted": result.extracted,
                "error": result.error,
                "resume_handle": result.resume_handle,
                "effect_stats": result.effect_stats.model_dump() if result.effect_stats else None,
                "artifacts": str(ROOT / "artifacts" / "browse" / browse_id),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if result.status == "paused_for_login":
        print("\n浏览器已暂停在登录页：完成登录后执行: rv browse-resume", result.resume_handle)
    return 0 if result.status in ("ok", "paused_for_login", "needs_human", "partial") else 1


def cmd_ioverlander_near(args: argparse.Namespace) -> int:
    """Open iOverlander (or local demo) near lat/lng, extract places, export GPX/CSV."""
    import json as _json

    from rv_agent_web import WebAgent
    from rv_llm import LLMClient, MockLLMClient

    if args.demo:
        # Deterministic extract without VL: mock finishes after one extract
        llm = MockLLMClient(
            {
                "web_vl": _json.dumps(
                    {
                        "thought": "page has places-json; extract then finish",
                        "action": "extract",
                        "expected_effect": "places extracted",
                        "widget_guess": "unknown",
                        "selector": "#places-json",
                        "x": None,
                        "y": None,
                        "text": "",
                        "extracted": {},
                        "is_finished": False,
                    }
                )
            }
        )
        # Sequencing: first extract, then finish — use a tiny wrapper
        class Seq(MockLLMClient):
            def __init__(self) -> None:
                super().__init__({})
                self.n = 0

            def chat(self, role, messages, *, images_b64=None):
                from rv_llm import LLMResponse

                self.n += 1
                if self.n == 1:
                    content = _json.dumps(
                        {
                            "thought": "extract embedded places json",
                            "action": "extract",
                            "expected_effect": "schema filled",
                            "is_finished": False,
                        }
                    )
                else:
                    content = _json.dumps(
                        {
                            "thought": "done",
                            "action": "finish",
                            "expected_effect": "done",
                            "is_finished": True,
                        }
                    )
                return LLMResponse(content=content, provider="mock", model="mock")

        llm = Seq()
        headed = False
        verify = False
    else:
        llm = LLMClient.from_yaml(ROOT / "config" / "llm.yaml")
        headed = args.headed or True  # real iO needs headed login by default
        verify = not args.no_verify

    agent = WebAgent(
        llm=llm,
        artifacts_dir=ROOT / "artifacts" / "browse",
        headless=not headed,
        verify_with_vl=verify,
    )
    tool = make_ioverlander_live_tool(agent.run)
    out = tool(
        "ioverlander_live",
        {
            "lat": args.lat,
            "lng": args.lng,
            "radius_km": args.radius_km,
            "max_places": args.max_places,
            "use_demo": bool(args.demo),
            "demo_base": args.demo_base,
        },
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    answers = out.get("answers") or {}
    if answers.get("status") == "paused_for_login":
        print(
            "\n请在浏览器登录 iOverlander 后: UI 点继续，或保持同一进程 resume browse_id=",
            answers.get("resume_handle"),
        )
    return 0 if out.get("field_status", {}).get("ioverlander_live") in ("found", "uncertain") else 1


def cmd_reserve_demo(args: argparse.Namespace) -> int:
    """S6: fill campground reservation dates on demo (or custom URL)."""
    from rv_agent_web import WebAgent
    from rv_llm import MockLLMClient

    class Seq(MockLLMClient):
        def __init__(self) -> None:
            super().__init__({})
            self.n = 0

        def chat(self, role, messages, *, images_b64=None):
            from rv_llm import LLMResponse

            self.n += 1
            content = json.dumps(
                {
                    "thought": "dates should already be filled; finish",
                    "action": "finish",
                    "expected_effect": "done",
                    "is_finished": True,
                }
            )
            return LLMResponse(content=content, provider="mock", model="mock")

    agent = WebAgent(
        llm=Seq(),
        artifacts_dir=ROOT / "artifacts" / "browse",
        headless=not args.headed,
        verify_with_vl=False,
    )
    tool = make_reserve_date_tool(agent.run)
    url = args.url or f"{args.demo_base.rstrip('/')}/demo/reserve"
    out = tool(
        "reserve_date",
        {
            "url": url,
            "checkin": args.checkin,
            "checkout": args.checkout,
            "site": args.site,
            "allowed_domains": ["127.0.0.1", "localhost"] if "127.0.0.1" in url else [],
        },
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("field_status", {}).get("reservation") in ("found", "uncertain") else 1


def cmd_demo_overnight(args: argparse.Namespace) -> int:
    """Rank overnight candidates near Yosemite for full_hookup prefs."""
    from rv_tools.ioverlander import clear_ioverlander_cache

    clear_ioverlander_cache()
    out = overnight_candidates_tool(
        "overnight_candidates",
        {
            "lat": 37.75,
            "lng": -119.59,
            "radius_m": 40000,
            "max_results": 10,
            "use_llm": bool(getattr(args, "llm", False)),
            "context": {
                "leg": "SF → Yosemite corridor",
                "arrive_by_local": "17:30",
                "vehicle": "Class C RV",
            },
            "overnight": {
                "hookup": {"level": "full_hookup", "must_have": ["electric", "water", "sewer"]},
                "site_style": {
                    "allow_boondock": False,
                    "allow_private_campground": True,
                    "allow_public_park": True,
                },
            },
        },
    )
    answers = out.get("answers") or {}
    slim = {
        "field_status": out.get("field_status"),
        "count": answers.get("count"),
        "source_errors": answers.get("source_errors"),
        "excluded_count": answers.get("excluded_count"),
        "llm_rerank": answers.get("llm_rerank"),
        "top": [
            {
                "score": c.get("score"),
                "score_rule": c.get("score_rule"),
                "llm_rank": c.get("llm_rank"),
                "llm_rationale": c.get("llm_rationale"),
                "name": c.get("name"),
                "provider": c.get("provider"),
                "distance_km": c.get("distance_km"),
                "category": c.get("category"),
                "electricity": c.get("electricity"),
                "water": c.get("water"),
                "sewer_dump": c.get("sewer_dump"),
                "reasons": c.get("score_reasons"),
            }
            for c in (answers.get("candidates") or [])[:8]
        ],
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    return 0 if answers.get("count") or answers.get("source_errors") else 1


def cmd_demo_services(_: argparse.Namespace) -> int:
    out = rv_services_tool(
        "rv_services",
        {
            "demo": True,
            "corridor_km": 40,
            "service_types": ["dump_station", "propane", "fuel", "fresh_water"],
            "day_legs": [
                {"day_index": 1, "distance_km": 200},
                {"day_index": 2, "distance_km": 180},
            ],
            "vehicle": {
                "tank_caps": {
                    "fresh_gal": 28,
                    "gray_gal": 22,
                    "black_gal": 12,
                    "propane_lb": 25,
                    "fuel_gal": 45,
                },
                "burn_rates": {
                    "fresh_gal_per_day": 14,
                    "gray_gal_per_day": 11,
                    "black_gal_per_day": 6,
                    "propane_lb_per_day": 2,
                    "mpg": 8,
                },
            },
        },
    )
    answers = out.get("answers") or {}
    slim = {
        "field_status": out.get("field_status"),
        "tank_plan": answers.get("tank_plan"),
        "services": [
            {
                "name": s.get("name"),
                "service_types": s.get("service_types"),
                "distance_to_route_km": s.get("distance_to_route_km"),
                "must_stop_before": s.get("must_stop_before"),
            }
            for s in (answers.get("services") or [])
        ],
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    return 0 if out.get("field_status", {}).get("rv_services") == "found" else 1


def cmd_demo_events(args: argparse.Namespace) -> int:
    demo = False if getattr(args, "live", False) else True
    out = local_events_tool(
        "local_events",
        {
            "lat": float(args.lat),
            "lng": float(args.lng),
            "radius_km": float(args.radius_km),
            "demo": demo,
            "keyword": args.keyword or None,
        },
    )
    answers = out.get("answers") or {}
    slim = {
        "mode": answers.get("mode"),
        "count": answers.get("count"),
        "error": answers.get("error"),
        "events": [
            {
                "name": e.get("name"),
                "category": e.get("category"),
                "distance_km": e.get("distance_km"),
                "overnight_impact": e.get("overnight_impact"),
                "traffic_impact": e.get("traffic_impact"),
                "window_start": e.get("window_start"),
                "window_end": e.get("window_end"),
                "venue": e.get("venue"),
                "provider": e.get("provider"),
            }
            for e in (answers.get("events") or [])
        ],
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    if answers.get("mode") == "live_unconfigured":
        return 2
    return 0 if out.get("field_status", {}).get("local_events") == "found" else 1


def cmd_demo_compliance(args: argparse.Namespace) -> int:
    want_web = bool(args.fetch) or bool(args.demo_official)
    imm = immigration_stay_tool(
        "immigration_stay",
        {
            "from_country": args.from_country,
            "to_country": args.to_country,
            "traveler_status": args.traveler_status,
            "mode": args.mode,
            "passport_expiry": args.passport_expiry or None,
            "trip_end_date": args.trip_end or None,
            "has_visa_or_eta": (
                None
                if args.visa is None
                else (args.visa.lower() in ("1", "true", "yes", "y"))
            ),
            "confirm_human": bool(args.confirm),
            **(
                {
                    "fetch_official": True,
                    "demo_official": bool(args.demo_official) and not bool(args.fetch),
                }
                if want_web
                else {}
            ),
        },
    )
    ins = health_insurance_tool(
        "health_insurance",
        {
            "countries": [args.to_country],
            "has_auto_liability": True if args.confirm else None,
            "has_travel_medical": True if args.confirm else None,
            "confirm_human": bool(args.confirm),
            **(
                {
                    "fetch_official": True,
                    "demo_official": bool(args.demo_official) and not bool(args.fetch),
                }
                if want_web
                else {}
            ),
        },
    )
    slim = {
        "immigration": {
            "status": imm.get("status"),
            "rule_id": (imm.get("answers") or {}).get("rule_id"),
            "entry_documents": (imm.get("answers") or {}).get("entry_documents"),
            "hard_blocks": (imm.get("answers") or {}).get("hard_blocks"),
            "followups": (imm.get("answers") or {}).get("followups_suggested"),
            "official_web": (imm.get("field_status") or {}).get("official_web"),
            "browse_hints": (imm.get("answers") or {}).get("browse_hints"),
            "sources": [
                {
                    "url": s.get("url"),
                    "title": s.get("title"),
                    "source_class": s.get("source_class"),
                }
                for s in ((imm.get("answers") or {}).get("sources") or [])[:4]
            ],
            "disclaimer": (imm.get("answers") or {}).get("disclaimer"),
        },
        "insurance": {
            "status": ins.get("status"),
            "checks": [
                {
                    "country": c.get("country"),
                    "kind": c.get("kind"),
                    "mandatory": c.get("mandatory"),
                    "gap": c.get("gap"),
                    "status": c.get("status"),
                }
                for c in ((ins.get("answers") or {}).get("checks") or [])
            ],
            "official_web": (ins.get("field_status") or {}).get("official_web"),
            "followups": (ins.get("answers") or {}).get("followups_suggested"),
            "disclaimer": (ins.get("answers") or {}).get("disclaimer"),
        },
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    return 0 if imm.get("status") != "blocked" else 1


def cmd_demo_canvas_annotate(_: argparse.Namespace) -> int:
    trip: dict = {"trip_id": "trip_canvas_demo", "overnight": {}, "spatial_hints": {}, "replan_log": []}
    a1 = apply_canvas_annotation(
        trip,
        {
            "kind": "avoid_polygon",
            "label": "demo_fire",
            "ring": [[37.74, -119.62], [37.74, -119.56], [37.78, -119.56], [37.78, -119.62]],
        },
    )
    trip = a1["trip"]
    a2 = apply_canvas_annotation(
        trip,
        {
            "kind": "select_overnight",
            "place": {
                "id": "poi_upper_pines",
                "name": "Fixture Upper Pines Area",
                "lat": 37.76,
                "lng": -119.61,
                "provider": "ioverlander_live",
            },
        },
    )
    print(
        json.dumps(
            {
                "avoid": {"ok": a1["ok"], "confirmation": a1["confirmation"]},
                "select": {"ok": a2["ok"], "confirmation": a2["confirmation"]},
                "replan_log": a2["trip"].get("replan_log"),
                "spatial_hints": a2["trip"].get("spatial_hints"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if a1["ok"] and a2["ok"] else 1


def cmd_demo_replan(_: argparse.Namespace) -> int:
    """Avoid polygon + preferred overnight → demo route replan."""
    out = route_replan_tool(
        "route_replan",
        {
            "origin": {"place": "San Francisco, CA"},
            "destination": {"place": "Yosemite National Park, CA"},
            "demo": True,
            "spatial_hints": {
                "avoid_polygons": [
                    {
                        "label": "demo_fire",
                        "ring": [
                            [37.80, -121.00],
                            [37.80, -120.70],
                            [37.90, -120.70],
                            [37.90, -121.00],
                        ],
                    }
                ],
                "preferred_overnight": {
                    "name": "Fixture Upper Pines Area",
                    "lat": 37.76,
                    "lng": -119.61,
                },
            },
        },
    )
    answers = out.get("answers") or {}
    r0 = (answers.get("routes") or [{}])[0]
    slim = {
        "field_status": out.get("field_status"),
        "provider": answers.get("provider"),
        "distance_km": r0.get("distance_km"),
        "via_waypoints": r0.get("via_waypoints"),
        "avoid_hits_before": r0.get("avoid_hits_before"),
        "avoid_hits_after": r0.get("avoid_hits_after"),
        "coords": len(r0.get("overview_coords") or []),
        "replanned": r0.get("replanned"),
    }
    print(json.dumps(slim, ensure_ascii=False, indent=2))
    return 0 if out.get("field_status", {}).get("route") in ("found", "uncertain") else 1


def cmd_search_demo(args: argparse.Namespace) -> int:
    """L2 Search → optional L3 browse on seed_url."""
    import uuid

    from rv_agent_web import WebAgent
    from rv_contracts.search import SearchTask

    web = WebAgent(
        artifacts_dir=ROOT / "artifacts" / "browse",
        headless=not args.headed,
        verify_with_vl=False,
    )
    search = SearchAgent(
        browse=web.run,
        tools={"weather": weather_forecast_tool, "overnight_candidates": overnight_candidates_tool},
    )
    task = SearchTask(
        task_id=f"s_{uuid.uuid4().hex[:6]}",
        capability="overnight_parking",
        objective=args.goal,
        required_fields=list(args.fields.split(",")) if args.fields else [],
        context={"seed_url": args.url} if args.url else {},
        budget={"allow_web": bool(args.url), "max_browse_tasks": 1},
    )
    if not args.url:
        search.tools["overnight_parking"] = overnight_candidates_tool
        task.capability = "overnight_parking"
        task.context = {
            "lat": 37.75,
            "lng": -119.59,
            "radius_m": 30000,
            "overnight": {"hookup": {"level": "any"}},
        }
    result = search.run(task)
    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))
    return 0 if result.status in ("ok", "partial") else 1


def cmd_browse_resume(args: argparse.Namespace) -> int:
    from rv_agent_web import DEFAULT_SESSIONS, WebAgent

    agent = WebAgent(
        llm=LLMClient.from_yaml(ROOT / "config" / "llm.yaml"),
        artifacts_dir=ROOT / "artifacts" / "browse",
        headless=not args.headed,
        sessions=DEFAULT_SESSIONS,
    )
    result = agent.resume(args.handle)
    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))
    return 0 if result.status in ("ok", "paused_for_login", "needs_human") else 1


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="rv")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="check local install")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("plan-trip", help="multi-day corridor trip (attractions/events/overnight)")
    p.add_argument("--origin", default="Toronto, ON")
    p.add_argument("--destination", default="Thousand Islands, ON")
    p.add_argument("--days", type=int, default=2)
    p.add_argument("--lang", default="zh", choices=["zh", "en"])
    p.add_argument("--demo", action="store_true", help="force offline fixtures (no Maps/Places)")
    p.set_defaults(func=cmd_plan_trip)

    p = sub.add_parser("demo-plan", help="planner + Google route + Open-Meteo weather")
    p.set_defaults(func=cmd_demo_plan)

    p = sub.add_parser("demo-overnight", help="merge+rank overnight candidates near Yosemite")
    p.add_argument(
        "--llm",
        action="store_true",
        help="after hard filters, soft-rerank with planner LLM + Chinese rationales",
    )
    p.set_defaults(func=cmd_demo_overnight)

    p = sub.add_parser("demo-services", help="Phase2 RV corridor services (demo fixtures)")
    p.set_defaults(func=cmd_demo_services)

    p = sub.add_parser("demo-events", help="Phase2 local events (demo or Ticketmaster)")
    p.add_argument("--live", action="store_true", help="use Ticketmaster (needs TICKETMASTER_API_KEY)")
    p.add_argument("--lat", type=float, default=37.75)
    p.add_argument("--lng", type=float, default=-119.59)
    p.add_argument("--radius-km", type=float, default=120.0)
    p.add_argument("--keyword", default="", help="optional Ticketmaster keyword")
    p.set_defaults(func=cmd_demo_events)

    p = sub.add_parser("demo-compliance", help="Phase3 immigration + insurance rule lookup")
    p.add_argument("--from-country", default="US")
    p.add_argument("--to-country", default="CA")
    p.add_argument("--traveler-status", default="us_citizen")
    p.add_argument("--mode", default="land", choices=["land", "air"])
    p.add_argument("--passport-expiry", default="2030-01-01")
    p.add_argument("--trip-end", default="2026-10-01")
    p.add_argument("--visa", default=None, help="true/false/omit for unknown")
    p.add_argument("--confirm", action="store_true", help="mark human disclaimer acknowledged")
    p.add_argument("--fetch", action="store_true", help="HTTP-fetch official whitelist pages")
    p.add_argument(
        "--demo-official",
        action="store_true",
        help="attach official seed URLs without network",
    )
    p.set_defaults(func=cmd_demo_compliance)

    p = sub.add_parser("demo-canvas", help="Phase2 canvas annotate → replan_log")
    p.set_defaults(func=cmd_demo_canvas_annotate)

    p = sub.add_parser("demo-replan", help="Phase2 avoid/prefer → route replan (demo)")
    p.set_defaults(func=cmd_demo_replan)

    p = sub.add_parser("reserve-demo", help="S6 fill reservation dates on /demo/reserve")
    p.add_argument("--checkin", default="2026-07-01")
    p.add_argument("--checkout", default="2026-07-03")
    p.add_argument("--site", default="full_hookup")
    p.add_argument("--url", default="", help="override reservation URL")
    p.add_argument("--demo-base", default="http://127.0.0.1:8787")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(func=cmd_reserve_demo)

    p = sub.add_parser("ioverlander-near", help="L3 live iOverlander nearby extract → GPX/CSV")
    p.add_argument("--lat", type=float, default=37.75)
    p.add_argument("--lng", type=float, default=-119.59)
    p.add_argument("--radius-km", type=float, default=40.0)
    p.add_argument("--max-places", type=int, default=8)
    p.add_argument("--demo", action="store_true", help="use local /demo/ioverlander (no real login)")
    p.add_argument("--demo-base", default="http://127.0.0.1:8787")
    p.add_argument("--headed", action="store_true", help="show browser (default on for real site)")
    p.add_argument("--no-verify", action="store_true")
    p.set_defaults(func=cmd_ioverlander_near)

    p = sub.add_parser("search-demo", help="L2 Search (± L3 browse)")
    p.add_argument("--url", default="", help="optional seed_url for browse")
    p.add_argument("--goal", default="Find overnight options near Yosemite")
    p.add_argument("--fields", default="", help="comma-separated required fields")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(func=cmd_search_demo)

    p = sub.add_parser("llm-smoke", help="mock llm role routing smoke")
    p.set_defaults(func=cmd_llm_switch_smoke)

    p = sub.add_parser("ui", help="start Web UI U2 (chat + annotatable canvas)")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument(
        "--host",
        default="0.0.0.0",
        help="bind address (default 0.0.0.0 for LAN; use 127.0.0.1 for local-only)",
    )
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("checkpoint1", help="run Checkpoint 1 login pause/resume")
    p.add_argument("--port", type=int, default=8791)
    p.add_argument("--headed", action="store_true", help="show browser window")
    p.set_defaults(func=cmd_checkpoint1)

    p = sub.add_parser("checkpoint2", help="run Checkpoint 2 canvas avoid/select → replan")
    p.set_defaults(func=cmd_checkpoint2)

    p = sub.add_parser("acceptance-report", help="Phase4 generate S1–S8 acceptance pack (MD/PDF/GPX)")
    p.set_defaults(func=cmd_acceptance_report)

    p = sub.add_parser("checkpoint3", help="run Checkpoint 3 acceptance pack gate")
    p.add_argument("--reuse", action="store_true", help="reuse LATEST acceptance pack if present")
    p.set_defaults(func=cmd_checkpoint3)

    p = sub.add_parser("plugin-new", help="scaffold a Capability Plugin under plugins/")
    p.add_argument("capability_id", help="e.g. border_wait")
    p.add_argument(
        "--risk-level",
        default="low",
        choices=["low", "medium", "high", "legal_sensitive"],
    )
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_plugin_new)

    p = sub.add_parser("plugin-list", help="list discovered Capability Plugins")
    p.set_defaults(func=cmd_plugin_list)

    p = sub.add_parser("memory-promote", help="Fixed memory nomination / approve / reject")
    p.add_argument("action", choices=["nominate", "list", "approve", "reject"])
    p.add_argument("--title", default="")
    p.add_argument("--content", default="")
    p.add_argument("--agent", default="planner", choices=["planner", "search", "web"])
    p.add_argument("--risk-level", default="low")
    p.add_argument("--source-class", default="tool", choices=["official", "tool", "ugc"])
    p.add_argument("--tags", default="", help="comma-separated capability tags")
    p.add_argument("--kind", default="strategy_card")
    p.add_argument("--id", default="", help="promotion_id for approve/reject")
    p.add_argument("--status", default="", help="filter for list: pending|approved|rejected")
    p.add_argument("--by", default="human")
    p.add_argument("--note", default="")
    p.add_argument("--store", default="", help="override promotions.json path")
    p.set_defaults(func=cmd_memory_promote)

    p = sub.add_parser("browse", help="L3 WebAgent: open URL and pursue goal")
    p.add_argument("url", help="start URL")
    p.add_argument("--goal", default="Summarize the main heading then finish", help="browse goal")
    p.add_argument("--headed", action="store_true", help="show browser")
    p.add_argument("--max-steps", type=int, default=10)
    p.add_argument("--domain", default="", help="comma-separated allowed domains")
    p.add_argument("--extract-schema", default="", help='JSON schema keys e.g. {"title":"string"}')
    p.add_argument("--no-verify", action="store_true", help="skip L2 VL intent verify")
    p.set_defaults(func=cmd_browse)

    p = sub.add_parser("browse-resume", help="resume paused browse (same process only)")
    p.add_argument("handle", help="resume_handle / browse_id")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(func=cmd_browse_resume)

    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
