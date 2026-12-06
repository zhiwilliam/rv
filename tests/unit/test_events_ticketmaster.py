from __future__ import annotations

import httpx

from rv_tools.events import _map_ticketmaster_event, local_events_tool


def test_local_events_demo_near_yosemite():
    out = local_events_tool(
        "local_events",
        {"lat": 37.75, "lng": -119.59, "radius_km": 100, "demo": True},
    )
    assert out["field_status"]["local_events"] == "found"
    events = out["answers"]["events"]
    assert events
    assert events[0]["overnight_impact"] >= 0.3
    assert "window_start" in events[0]


def test_map_ticketmaster_event_sports():
    raw = {
        "id": "Z7r9jZ1A",
        "name": "Giants vs Dodgers",
        "url": "https://example.com/e/1",
        "dates": {"start": {"localDate": "2026-09-30"}, "end": {"localDate": "2026-09-30"}},
        "classifications": [
            {
                "segment": {"name": "Sports"},
                "genre": {"name": "Baseball"},
            }
        ],
        "_embedded": {
            "venues": [
                {
                    "name": "Oracle Park",
                    "city": {"name": "San Francisco"},
                    "state": {"stateCode": "CA"},
                    "location": {"latitude": "37.7786", "longitude": "-122.3893"},
                }
            ]
        },
    }
    mapped = _map_ticketmaster_event(raw, 37.78, -122.39)
    assert mapped is not None
    assert mapped["id"] == "tm:Z7r9jZ1A"
    assert mapped["provider"] == "ticketmaster"
    assert mapped["overnight_impact"] >= 0.7
    assert mapped["window_start"] == "2026-09-30"
    assert "Oracle Park" in (mapped.get("venue") or "")


def test_ticketmaster_live_mocked(monkeypatch):
    payload = {
        "_embedded": {
            "events": [
                {
                    "id": "evt1",
                    "name": "Bay Area Music Fest",
                    "url": "https://example.com/fest",
                    "dates": {"start": {"localDate": "2026-10-01"}},
                    "classifications": [
                        {"segment": {"name": "Music"}, "genre": {"name": "Festival"}}
                    ],
                    "_embedded": {
                        "venues": [
                            {
                                "name": "Golden Gate Park",
                                "city": {"name": "San Francisco"},
                                "state": {"stateCode": "CA"},
                                "location": {
                                    "latitude": "37.7694",
                                    "longitude": "-122.4862",
                                },
                            }
                        ]
                    },
                }
            ]
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert "apikey" in request.url.params
        assert "latlong" in request.url.params
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setenv("TICKETMASTER_API_KEY", "test-key-not-real")
    monkeypatch.setattr("rv_tools.events.httpx.Client", client_factory)

    out = local_events_tool(
        "local_events",
        {
            "lat": 37.77,
            "lng": -122.42,
            "radius_km": 50,
            "demo": False,
            "start_date": "2026-09-25",
            "end_date": "2026-10-10",
        },
    )
    assert out["answers"]["mode"] == "ticketmaster"
    assert out["field_status"]["local_events"] == "found"
    ev = out["answers"]["events"][0]
    assert ev["name"] == "Bay Area Music Fest"
    assert ev["overnight_impact"] >= 0.55


def test_live_without_key_returns_hint(monkeypatch):
    monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
    monkeypatch.delenv("TM_API_KEY", raising=False)
    out = local_events_tool(
        "local_events",
        {"lat": 37.75, "lng": -119.59, "demo": False},
    )
    assert out["answers"]["mode"] == "live_unconfigured"
    assert "TICKETMASTER_API_KEY" in (out["answers"].get("error") or "")
    assert out["field_status"]["local_events"] == "unknown"


def test_auto_demo_when_no_key(monkeypatch):
    monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
    monkeypatch.delenv("TM_API_KEY", raising=False)
    out = local_events_tool("local_events", {"lat": 37.75, "lng": -119.59})
    assert out["answers"]["mode"] == "demo"
    assert out["answers"]["events"]
