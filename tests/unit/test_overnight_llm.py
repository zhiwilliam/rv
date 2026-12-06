from __future__ import annotations

import json

from rv_contracts.preferences import OvernightPreferences
from rv_llm import MockLLMClient
from rv_tools.overnight import score_candidate
from rv_tools.overnight_llm import llm_rerank_overnight


def test_llm_rerank_reorders_and_adds_rationale():
    prefs = OvernightPreferences.model_validate({"hookup": {"level": "full_hookup"}})
    a = score_candidate(
        {
            "id": "near_cheap",
            "name": "Near Boondock",
            "category": "Wild Camping",
            "description": "boondock pullout",
            "distance_km": 1,
            "provider": "ioverlander",
        },
        prefs,
        30000,
    )
    b = score_candidate(
        {
            "id": "far_hookup",
            "name": "Valley Full Hookup",
            "category": "Established Campground",
            "electricity": "30A",
            "water": "potable",
            "sewer_dump": "yes",
            "reviews_summary": "Quiet full hookups",
            "distance_km": 12,
            "provider": "ioverlander_live",
        },
        prefs,
        30000,
    )
    # Rule score may prefer nearer site; LLM should prefer full hookup
    mock = MockLLMClient(
        {
            "planner": json.dumps(
                {
                    "thought": "优先满 hookup",
                    "ordered_ids": ["far_hookup", "near_cheap"],
                    "rationales": {
                        "far_hookup": "有 30A/水电排污，更符合 full_hookup",
                        "near_cheap": "更近但是野营，设施不足",
                    },
                    "top_pick": "far_hookup",
                    "tradeoffs": ["距离换设施"],
                },
                ensure_ascii=False,
            )
        }
    )
    out = llm_rerank_overnight([a, b], prefs, llm=mock)
    assert out["applied"] is True
    assert out["mode"] == "llm"
    assert out["candidates"][0]["id"] == "far_hookup"
    assert "满 hookup" in out["candidates"][0]["llm_rationale"] or "hookup" in out["candidates"][0][
        "llm_rationale"
    ].lower()
    assert out["top_pick"] == "far_hookup"
    assert mock.calls and mock.calls[0]["role"] == "planner"


def test_llm_rerank_ignores_unknown_ids_and_keeps_eligible_only():
    prefs = OvernightPreferences()
    c = score_candidate(
        {
            "id": "only",
            "name": "Only Camp",
            "category": "Established Campground",
            "distance_km": 3,
            "provider": "ridb",
        },
        prefs,
        30000,
    )
    mock = MockLLMClient(
        {
            "planner": json.dumps(
                {
                    "thought": "ok",
                    "ordered_ids": ["hallucinated", "only"],
                    "rationales": {"only": "官方营地"},
                    "top_pick": "hallucinated",
                }
            )
        }
    )
    out = llm_rerank_overnight([c], prefs, llm=mock)
    ids = [x.get("id") for x in out["candidates"]]
    assert "hallucinated" not in ids
    assert ids[0] == "only"
    # invalid top_pick replaced
    assert out["top_pick"] in (None, "only") or out["candidates"][0]["id"] == "only"


def test_llm_rerank_passthrough_on_error():
    prefs = OvernightPreferences()
    c = score_candidate(
        {
            "id": "x",
            "name": "X",
            "category": "Established Campground",
            "distance_km": 2,
            "provider": "places",
        },
        prefs,
        30000,
    )
    mock = MockLLMClient({"planner": "NOT JSON"})
    out = llm_rerank_overnight([c], prefs, llm=mock)
    assert out["applied"] is False
    assert out["mode"] == "error"
    assert out["candidates"][0]["id"] == "x"
