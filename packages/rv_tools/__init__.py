"""Host-side / shared tools."""

from rv_tools.canvas_annotate import apply_canvas_annotation, filter_pois_outside_avoids
from rv_tools.capability_registry import (
    CapabilityRegistry,
    default_registry,
    scaffold_plugin,
)
from rv_tools.compliance import health_insurance_tool, immigration_stay_tool
from rv_tools.corridor_trip import plan_corridor_trip
from rv_tools.env import *  # noqa: F403
from rv_tools.events import local_events_tool
from rv_tools.i18n import normalize_lang, t, ui_bundle
from rv_tools.ioverlander import ioverlander_search_tool
from rv_tools.ioverlander_live import ioverlander_live_search_tool, make_ioverlander_live_tool
from rv_tools.maps import (
    decode_polyline,
    encode_polyline,
    polyline_to_gpx,
    route_maps_tool,
    sample_polyline,
)
from rv_tools.official_web import official_web_lookup_tool
from rv_tools.overnight import overnight_candidates_tool
from rv_tools.overnight_llm import llm_rerank_overnight
from rv_tools.places import places_search_tool
from rv_tools.ridb import ridb_search_tool
from rv_tools.route_replan import route_replan_tool
from rv_tools.rv_services import rv_services_tool
from rv_tools.tank_plan import plan_must_stops, simulate_day_legs
from rv_tools.trip_export import coords_to_geojson, coords_to_gpx, write_trip_exports
from rv_tools.weather import weather_forecast_tool

__all__ = [
    "weather_forecast_tool",
    "route_maps_tool",
    "route_replan_tool",
    "places_search_tool",
    "ioverlander_search_tool",
    "ioverlander_live_search_tool",
    "make_ioverlander_live_tool",
    "ridb_search_tool",
    "overnight_candidates_tool",
    "llm_rerank_overnight",
    "rv_services_tool",
    "plan_must_stops",
    "simulate_day_legs",
    "local_events_tool",
    "immigration_stay_tool",
    "health_insurance_tool",
    "official_web_lookup_tool",
    "plan_corridor_trip",
    "normalize_lang",
    "t",
    "ui_bundle",
    "CapabilityRegistry",
    "default_registry",
    "scaffold_plugin",
    "apply_canvas_annotation",
    "filter_pois_outside_avoids",
    "polyline_to_gpx",
    "coords_to_gpx",
    "coords_to_geojson",
    "write_trip_exports",
    "decode_polyline",
    "encode_polyline",
    "sample_polyline",
]
