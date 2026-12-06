from __future__ import annotations

import httpx

from rv_agent_search import SearchAgent
from rv_contracts.browse import BrowseResult, BrowseTask
from rv_contracts.search import SearchTask
from rv_tools.compliance import immigration_stay_tool
from rv_tools.official_web import (
    classify_source_url,
    filter_official_urls,
    is_official_url,
    official_web_lookup_tool,
    pick_seed_urls,
)


def test_whitelist_accepts_gov_rejects_ugc():
    assert is_official_url("https://www.canada.ca/en/immigration.html")
    assert is_official_url("https://travel.gc.ca/travelling/health-safety/insurance")
    assert not is_official_url("https://www.reddit.com/r/visas")
    assert classify_source_url("https://www.cbp.gov/travel") == "official"
    assert classify_source_url("https://example.com/blog") == "ugc"
    allowed, rejected = filter_official_urls(
        ["https://www.cbsa-asfc.gc.ca/x", "https://tripadvisor.com/y"]
    )
    assert allowed == ["https://www.cbsa-asfc.gc.ca/x"]
    assert rejected == ["https://tripadvisor.com/y"]


def test_pick_seed_us_ca_land():
    seeds = pick_seed_urls(
        capability="immigration_stay",
        from_country="US",
        to_country="CA",
        mode="land",
        max_urls=2,
    )
    assert seeds
    assert all(is_official_url(s["url"]) for s in seeds)


def test_official_web_lookup_demo_no_network():
    out = official_web_lookup_tool(
        "official_web_lookup",
        {
            "capability": "immigration_stay",
            "from_country": "US",
            "to_country": "CA",
            "mode": "land",
            "demo": True,
        },
    )
    assert out["field_status"]["official_web"] == "found"
    assert out["answers"]["pages"]
    assert out["answers"]["browse_hints"]["seed_url"]
    assert "canada.ca" in " ".join(out["answers"]["browse_hints"]["allowed_domains"]) or any(
        "gc.ca" in d or "canada.ca" in d for d in out["answers"]["browse_hints"]["allowed_domains"]
    )


def test_official_web_rejects_extra_ugc_urls():
    out = official_web_lookup_tool(
        "official_web_lookup",
        {
            "capability": "health_insurance",
            "to_country": "CA",
            "demo": True,
            "urls": ["https://www.reddit.com/r/insurance", "https://travel.gc.ca/travelling/health-safety/insurance"],
        },
    )
    assert "https://www.reddit.com/r/insurance" in (out["answers"].get("rejected_urls") or [])
    urls = [p["url"] for p in out["answers"]["pages"]]
    assert all(is_official_url(u) for u in urls)


def test_fetch_official_page_mocked(monkeypatch):
    html = "<html><head><title>Visit Canada</title><meta name=\"description\" content=\"Official visit info.\"></head><body></body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        assert "canada.ca" in str(request.url)
        return httpx.Response(200, text=html)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr("rv_tools.official_web.httpx.Client", client_factory)
    out = official_web_lookup_tool(
        "official_web_lookup",
        {
            "capability": "immigration_stay",
            "from_country": "CN",
            "to_country": "CA",
            "mode": "air",
            "fetch": True,
            "max_urls": 1,
        },
    )
    page = out["answers"]["pages"][0]
    assert page["ok"] is True
    assert page["title"] == "Visit Canada"
    assert "Official" in (page.get("excerpt") or "")


def test_immigration_auto_fallback_when_unknown_corridor():
    out = immigration_stay_tool(
        "immigration_stay",
        {
            "from_country": "MX",
            "to_country": "CA",
            "mode": "land",
            "demo_official": True,
            "confirm_human": False,
        },
    )
    assert out["answers"]["rule_id"] is None
    assert out["field_status"].get("official_web") == "found"
    assert out["answers"].get("browse_hints", {}).get("seed_url") or out["answers"].get("sources")


def test_search_legal_cap_injects_whitelist_browse():
    seen: dict = {}

    def browse(task: BrowseTask) -> BrowseResult:
        seen["url"] = task.start_url
        seen["domains"] = list(task.allowed_domains)
        return BrowseResult(
            browse_id=task.browse_id,
            status="ok",
            extracted={"entry_documents": ["passport"]},
            final_url=task.start_url,
        )

    agent = SearchAgent(
        browse=browse,
        tools={
            "immigration_stay": lambda _n, a: immigration_stay_tool(
                "immigration_stay",
                {**a, "demo_official": True, "fetch_official": True, "traveler_status": "us_citizen"},
            )
        },
    )
    result = agent.run(
        SearchTask(
            task_id="imm1",
            capability="immigration_stay",
            objective="confirm US land entry to Canada docs",
            required_fields=["entry_documents"],
            context={"from_country": "US", "to_country": "CA", "mode": "land", "traveler_status": "us_citizen"},
            budget={"allow_web": True, "max_browse_tasks": 2},
        )
    )
    assert seen.get("url")
    assert is_official_url(seen["url"])
    assert seen.get("domains")
    assert any("canada.ca" in d or "gc.ca" in d or "cbp.gov" in d for d in seen["domains"])
    assert result.answers.get("entry_documents") or result.field_status.get("entry_documents") == "found"
