from __future__ import annotations

import json

from rv_agent_planner import PlannerAgent
from rv_agent_search import SearchAgent
from rv_llm import MockLLMClient


ORCH_INITIAL = {
    "thought": "Need route first; overnight prefs say max 5h and prefer full hookup — wait for corridor before POI",
    "day_legs": [],
    "tasks": [
        {
            "task_id": "route_1",
            "kind": "tool_call",
            "tool": "route_maps",
            "args": {},
            "depends_on": [],
            "priority": 100,
            "reason": "corridor",
        },
        {
            "task_id": "weather_1",
            "kind": "tool_call",
            "tool": "weather",
            "args": {},
            "depends_on": [],
            "priority": 90,
            "reason": "season risk",
        },
    ],
    "open_questions": [],
    "risk_notes": [],
}

ORCH_AFTER_ROUTE = {
    "thought": "Route ~3h; under max_hours so single day OK; search full hookup near destination",
    "day_legs": [
        {
            "day_index": 1,
            "from_label": "origin",
            "to_label": "destination area",
            "target_drive_hours": 3.2,
            "arrive_by_local": "17:00",
            "overnight_needed": True,
            "service_needs": ["full_hookup"],
            "search_hints": {"text_query_hint": "RV park full hookup"},
            "rationale": "Fits daily max hours; prefer full hookup per prefs",
        }
    ],
    "tasks": [
        {
            "task_id": "rv_day1",
            "kind": "tool_call",
            "tool": "places_search",
            "args": {
                "text_query": "RV park full hookup near Yosemite CA",
                "max_results": 5,
            },
            "depends_on": [],
            "priority": 80,
            "reason": "user asked full_hookup",
        }
    ],
    "open_questions": [],
    "risk_notes": ["destination camps may be seasonal"],
}


def test_planner_llm_orchestrates_without_hardcoded_stops():
    calls = {"n": 0}

    class SequencingMock(MockLLMClient):
        def chat(self, role, messages, *, images_b64=None):
            calls["n"] += 1
            # first orchestrate before route; later after route
            content = json.dumps(ORCH_INITIAL if calls["n"] == 1 else ORCH_AFTER_ROUTE)
            from rv_llm import LLMResponse

            return LLMResponse(content=content, provider="mock", model="mock")

    def weather_tool(name, args):
        return {"answers": {"summary": "mild"}, "field_status": {"summary": "found"}}

    def route_tool(name, args):
        return {
            "answers": {
                "provider": "mock",
                "routes": [
                    {
                        "route_index": 0,
                        "distance_m": 268000,
                        "duration_s": 11600,
                        "distance_km": 268.0,
                        "duration_hours": 3.2,
                        "overview_polyline": "_p~iF~ps|U_ulLnnqC_mqNvxq`@",
                        "legs": [],
                    }
                ],
                "selected_route_index": 0,
            },
            "field_status": {"route": "found"},
        }

    def places_tool(name, args):
        assert "text_query" in args
        assert "full hookup" in args["text_query"].lower() or "hookup" in args["text_query"].lower()
        return {
            "answers": {
                "places": [{"name": "Example RV Resort", "types": ["campground"]}],
                "count": 1,
            },
            "field_status": {"places": "found"},
        }

    planner = PlannerAgent(
        search=SearchAgent().run,
        tools={
            "route_maps": route_tool,
            "weather": weather_tool,
            "places_search": places_tool,
        },
        llm=SequencingMock(),
    )
    out = planner.plan(
        {
            "trip_id": "t_pref",
            "origin": {"place": "San Francisco, CA"},
            "destination": {"place": "Yosemite National Park, CA"},
            "overnight": {
                "daily_drive": {"max_hours": 5, "avoid_night_driving": True},
                "hookup": {"level": "full_hookup", "must_have": ["electric", "water", "sewer"]},
                "arrival_window": {"latest_local": "17:00", "hard": False},
            },
        }
    )
    assert out["route"] is not None
    assert out["day_legs"], "LLM replan after route should propose day_legs"
    assert any("rv_" in k or "places" in str(v.get("tool")) for k, v in out["capability_results"].items()) or any(
        (v.get("tool") == "places_search") for v in out["capability_results"].values()
    )
    # Ensure we did not bake a fixed campsite list in planner code path
    assert calls["n"] >= 2
