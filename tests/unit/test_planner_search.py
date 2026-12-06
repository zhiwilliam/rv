from rv_agent_planner import PlannerAgent
from rv_agent_search import SearchAgent
from rv_llm import MockLLMClient
import json


def test_planner_search_vertical_mock():
    orch = {
        "thought": "mock fanout",
        "day_legs": [],
        "tasks": [
            {
                "task_id": "route_1",
                "kind": "tool_call",
                "tool": "route_maps",
                "args": {},
                "priority": 100,
                "reason": "x",
            },
            {
                "task_id": "weather_1",
                "kind": "tool_call",
                "tool": "weather",
                "args": {},
                "priority": 90,
                "reason": "y",
            },
        ],
        "open_questions": [],
        "risk_notes": [],
    }
    # After route, return empty refine to avoid extra tasks
    orch2 = {
        "thought": "short trip",
        "day_legs": [
            {
                "day_index": 1,
                "from_label": "A",
                "to_label": "B",
                "overnight_needed": False,
                "service_needs": [],
                "rationale": "under max hours",
            }
        ],
        "tasks": [],
        "open_questions": [],
        "risk_notes": [],
    }
    n = {"c": 0}

    class Seq(MockLLMClient):
        def chat(self, role, messages, *, images_b64=None):
            from rv_llm import LLMResponse

            n["c"] += 1
            return LLMResponse(
                content=json.dumps(orch if n["c"] == 1 else orch2),
                provider="mock",
                model="mock",
            )

    def weather_tool(name, args):
        return {"answers": {"summary": "ok"}, "field_status": {"summary": "found"}}

    def route_tool(name, args):
        return {
            "answers": {
                "provider": "mock",
                "routes": [
                    {
                        "route_index": 0,
                        "distance_m": 1000,
                        "duration_s": 600,
                        "distance_km": 1.0,
                        "duration_hours": 0.17,
                        "overview_polyline": "_p~iF~ps|U_ulLnnqC_mqNvxq`@",
                        "legs": [],
                    }
                ],
                "selected_route_index": 0,
            },
            "field_status": {"route": "found"},
        }

    search = SearchAgent(tools={"weather": weather_tool})
    planner = PlannerAgent(
        search=search.run,
        tools={"weather": weather_tool, "route_maps": route_tool},
        llm=Seq(),
    )
    out = planner.plan(
        {
            "trip_id": "t1",
            "origin": {"place": "A"},
            "destination": {"place": "B"},
            "overnight": {"daily_drive": {"max_hours": 5}},
        }
    )
    assert out["capability_results"]["weather_1"]["status"] == "ok"
    assert out["capability_results"]["route_1"]["status"] == "ok"
    assert out["status"] in ("feasible", "needs_user_input", "draft")
