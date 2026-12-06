"""Corridor multi-day trip planner (attractions + events + overnight + services).

Deterministic day anchors so Toronto→Montreal (and similar) work without relying
solely on LLM orchestration. Live tools used when keys/network allow; demos otherwise.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Callable

from rv_tools.i18n import normalize_lang, t
from rv_tools.events import local_events_tool
from rv_tools.maps import polyline_to_gpx, route_maps_tool, sample_polyline
from rv_tools.overnight import overnight_candidates_tool
from rv_tools.pdf_text import write_text_pdf
from rv_tools.places import places_search_tool
from rv_tools.rv_services import rv_services_tool
from rv_tools.trip_export import write_trip_exports
from rv_tools.weather import weather_forecast_tool

ToolRunner = Callable[[str, dict[str, Any]], dict[str, Any]]

# Default demo: 2-day Toronto → Thousand Islands (千岛湖 / Gananoque)
_THOUSAND_ISLANDS_ANCHORS: list[dict[str, Any]] = [
    {
        "day_index": 1,
        "label": {"zh": "多伦多", "en": "Toronto, ON"},
        "place": "Toronto, ON",
        "lat": 43.6532,
        "lng": -79.3832,
        "role": "explore",
        "drive_from_prev_km": 0,
        "drive_hours": 0,
        "attraction_query": {
            "zh": "多伦多景点 博物馆 公园",
            "en": "Toronto tourist attractions museums parks",
        },
    },
    {
        "day_index": 2,
        "label": {"zh": "千岛湖", "en": "Thousand Islands, ON"},
        "place": "Thousand Islands, ON",
        "lat": 44.3301,
        "lng": -76.1622,
        "role": "drive_explore",
        "drive_from_prev_km": 280,
        "drive_hours": 3.0,
        "attraction_query": {
            "zh": "千岛湖 甘纳诺克 游船 景点",
            "en": "Thousand Islands Gananoque boat cruise attractions",
        },
    },
]

# Leisurely 5-day Toronto → Montreal via Kingston + Ottawa
_MONTREAL_ANCHORS: list[dict[str, Any]] = [
    {
        "day_index": 1,
        "label": {"zh": "多伦多", "en": "Toronto, ON"},
        "place": "Toronto, ON",
        "lat": 43.6532,
        "lng": -79.3832,
        "role": "explore",
        "drive_from_prev_km": 0,
        "drive_hours": 0,
        "attraction_query": {
            "zh": "多伦多景点 博物馆 公园",
            "en": "Toronto tourist attractions museums parks",
        },
    },
    {
        "day_index": 2,
        "label": {"zh": "金斯顿", "en": "Kingston, ON"},
        "place": "Kingston, ON",
        "lat": 44.2312,
        "lng": -76.4860,
        "role": "drive_explore",
        "drive_from_prev_km": 260,
        "drive_hours": 2.8,
        "attraction_query": {
            "zh": "金斯顿城堡 千岛湖景点",
            "en": "Kingston Fort Henry Thousand Islands attractions",
        },
    },
    {
        "day_index": 3,
        "label": {"zh": "渥太华", "en": "Ottawa, ON"},
        "place": "Ottawa, ON",
        "lat": 45.4215,
        "lng": -75.6972,
        "role": "drive_explore",
        "drive_from_prev_km": 195,
        "drive_hours": 2.2,
        "attraction_query": {
            "zh": "渥太华国会山 博物馆 运河",
            "en": "Ottawa Parliament Hill museums Rideau Canal",
        },
    },
    {
        "day_index": 4,
        "label": {"zh": "蒙特利尔（抵达）", "en": "Montreal, QC (arrive)"},
        "place": "Montreal, QC",
        "lat": 45.5017,
        "lng": -73.5673,
        "role": "drive_arrive",
        "drive_from_prev_km": 200,
        "drive_hours": 2.3,
        "attraction_query": {
            "zh": "蒙特利尔老港 圣母大教堂 景点",
            "en": "Montreal Old Port Notre-Dame Basilica attractions",
        },
    },
    {
        "day_index": 5,
        "label": {"zh": "蒙特利尔（探索）", "en": "Montreal, QC (explore)"},
        "place": "Montreal, QC",
        "lat": 45.5017,
        "lng": -73.5673,
        "role": "explore",
        "drive_from_prev_km": 0,
        "drive_hours": 0,
        "attraction_query": {
            "zh": "蒙特利尔博物馆 公园 夜景",
            "en": "Montreal museums parks nightlife viewpoints",
        },
    },
]

# Back-compat alias
_DEFAULT_ANCHORS = _THOUSAND_ISLANDS_ANCHORS

_KNOWN_COORDS: dict[str, tuple[float, float, dict[str, str]]] = {
    "Toronto, ON": (43.6532, -79.3832, {"zh": "多伦多", "en": "Toronto, ON"}),
    "Kingston, ON": (44.2312, -76.4860, {"zh": "金斯顿", "en": "Kingston, ON"}),
    "Ottawa, ON": (45.4215, -75.6972, {"zh": "渥太华", "en": "Ottawa, ON"}),
    "Montreal, QC": (45.5017, -73.5673, {"zh": "蒙特利尔", "en": "Montreal, QC"}),
    "Thousand Islands, ON": (44.3301, -76.1622, {"zh": "千岛湖", "en": "Thousand Islands, ON"}),
    "Niagara Falls, ON": (43.0896, -79.0849, {"zh": "尼亚加拉瀑布", "en": "Niagara Falls, ON"}),
    "Quebec City, QC": (46.8139, -71.2080, {"zh": "魁北克城", "en": "Quebec City, QC"}),
}


def _anchor_at(
    place: str,
    *,
    day_index: int,
    role: str,
    drive_km: float = 0,
    drive_hours: float = 0,
    query_zh: str | None = None,
    query_en: str | None = None,
) -> dict[str, Any]:
    lat, lng = 0.0, 0.0
    label = {"zh": place, "en": place}
    if place in _KNOWN_COORDS:
        lat, lng, label = _KNOWN_COORDS[place]
    else:
        try:
            from rv_tools.weather import geocode_place

            geo = geocode_place(place)
            if geo:
                lat, lng = float(geo["lat"]), float(geo["lng"])
                if geo.get("name"):
                    label = {"zh": str(geo["name"]), "en": str(geo["name"])}
        except Exception:  # noqa: BLE001
            pass
    return {
        "day_index": day_index,
        "label": label,
        "place": place,
        "lat": lat,
        "lng": lng,
        "role": role,
        "drive_from_prev_km": drive_km,
        "drive_hours": drive_hours,
        "attraction_query": {
            "zh": query_zh or f"{label.get('zh') or place} 景点",
            "en": query_en or f"{place} tourist attractions",
        },
    }


def _build_day_anchors(
    origin: str,
    destination: str,
    days: int,
) -> list[dict[str, Any]]:
    """Pick day hubs for known corridors; otherwise origin→…→destination."""
    dest_l = destination.lower()
    origin_l = origin.lower()
    is_ti = any(
        k in destination or k in dest_l
        for k in ("千岛", "Thousand", "thousand", "Gananoque", "gananoque")
    )
    is_montreal = any(
        k in destination or k in dest_l for k in ("Montreal", "montreal", "蒙特利尔")
    )
    from_toronto = any(k in origin or k in origin_l for k in ("Toronto", "toronto", "多伦多"))

    def _chain_anchors(places: list[str]) -> list[dict[str, Any]]:
        drive_hint = {
            ("Toronto, ON", "Kingston, ON"): (260, 2.8),
            ("Kingston, ON", "Montreal, QC"): (290, 3.2),
            ("Kingston, ON", "Ottawa, ON"): (195, 2.2),
            ("Ottawa, ON", "Montreal, QC"): (200, 2.3),
            ("Toronto, ON", "Montreal, QC"): (540, 5.5),
            ("Toronto, ON", "Thousand Islands, ON"): (280, 3.0),
        }
        out: list[dict[str, Any]] = []
        for i, place in enumerate(places):
            prev = places[i - 1] if i else None
            km, hrs = drive_hint.get((prev, place), (0 if i == 0 else 200, 0 if i == 0 else 2.5))
            out.append(
                _anchor_at(
                    place,
                    day_index=i + 1,
                    role="explore"
                    if i == 0
                    else ("drive_arrive" if i == len(places) - 1 else "drive_explore"),
                    drive_km=km,
                    drive_hours=hrs,
                )
            )
        return out

    if is_ti and from_toronto:
        if days <= 2:
            return _chain_anchors(["Toronto, ON", "Thousand Islands, ON"])
        # Spread hubs along 401; extra days stay exploring the destination (0 drive)
        hubs = [
            "Toronto, ON",
            "Oshawa, ON",
            "Port Hope, ON",
            "Cobourg, ON",
            "Belleville, ON",
            "Kingston, ON",
            "Gananoque, ON",
            "Thousand Islands, ON",
        ]
        travel_days = min(days, len(hubs))
        idxs = [0]
        if travel_days > 2:
            for j in range(1, travel_days - 1):
                idxs.append(round(j * (len(hubs) - 1) / (travel_days - 1)))
        idxs.append(len(hubs) - 1)
        seen_i: set[int] = set()
        picked: list[str] = []
        for i in idxs:
            if i not in seen_i:
                seen_i.add(i)
                picked.append(hubs[i])
        while len(picked) < travel_days:
            picked.insert(-1, hubs[min(len(hubs) - 2, max(1, len(picked) - 1))])
        anchors = _chain_anchors(picked[:travel_days])
        while len(anchors) < days:
            extra = dict(anchors[-1])
            extra["day_index"] = len(anchors) + 1
            extra["role"] = "explore"
            extra["drive_from_prev_km"] = 0
            extra["drive_hours"] = 0
            anchors.append(extra)
        for i, a in enumerate(anchors):
            a["day_index"] = i + 1
        return anchors
    elif is_montreal and from_toronto:
        if days <= 2:
            return _chain_anchors(["Toronto, ON", "Montreal, QC"])
        if days == 3:
            return _chain_anchors(["Toronto, ON", "Kingston, ON", "Montreal, QC"])
        if days == 4:
            return _chain_anchors(
                ["Toronto, ON", "Kingston, ON", "Ottawa, ON", "Montreal, QC"]
            )
        anchors = [dict(a) for a in _MONTREAL_ANCHORS]
    else:
        if days <= 2:
            return _chain_anchors([origin, destination])
        places = [origin]
        for mid in ("Kingston, ON", "Ottawa, ON"):
            if len(places) >= days - 1:
                break
            if mid not in (origin, destination):
                places.append(mid)
        while len(places) < days - 1:
            places.append(places[-1])
        places.append(destination)
        return _chain_anchors(places[:days])

    if len(anchors) != days:
        if days < len(anchors):
            anchors = anchors[: days - 1] + [dict(anchors[-1])]
        else:
            while len(anchors) < days:
                extra = dict(anchors[-1])
                anchors.append(extra)
        for i, a in enumerate(anchors):
            a["day_index"] = i + 1

    # Refresh endpoints so lat/lng match the requested corridor
    if from_toronto:
        anchors[0] = {
            **anchors[0],
            **_anchor_at("Toronto, ON", day_index=1, role="explore"),
        }
    else:
        anchors[0] = {
            **anchors[0],
            **_anchor_at(origin, day_index=1, role="explore"),
        }
    end_place = (
        "Thousand Islands, ON"
        if is_ti
        else "Montreal, QC"
        if is_montreal
        else destination
    )
    anchors[-1] = {
        **anchors[-1],
        **_anchor_at(
            end_place,
            day_index=days,
            role=str(anchors[-1].get("role") or "drive_arrive"),
            drive_km=float(anchors[-1].get("drive_from_prev_km") or 200),
            drive_hours=float(anchors[-1].get("drive_hours") or 2.5),
        ),
    }
    return anchors

_DEMO_ATTRACTIONS: dict[str, list[dict[str, Any]]] = {
    "Toronto, ON": [
        {
            "name": "CN Tower",
            "name_zh": "加拿大国家电视塔",
            "category": "landmark",
            "website": "https://www.cntower.ca/",
            "description": "Iconic observation tower with city views; timed tickets recommended.",
            "description_zh": "标志性观景塔，建议提前预约时段票。",
            "parking": "paid garage nearby / 附近付费车库",
            "address": "290 Bremner Blvd, Toronto",
            "lat": 43.6426,
            "lng": -79.3871,
            "fee": "观景约 CA$43 起 / from CA$43",
            "dwell_min": 75,
            "review_snippets": ["Observation decks take about an hour with security lines."],
        },
        {
            "name": "Royal Ontario Museum",
            "name_zh": "皇家安大略博物馆",
            "category": "museum",
            "website": "https://www.rom.on.ca/",
            "description": "Natural history & world cultures museum. Plan at least 3–4 hours for a first visit.",
            "description_zh": "自然历史与世界文化博物馆。首次参观建议至少预留 3–4 小时。",
            "parking": "paid museum lot / 馆方付费停车场",
            "address": "100 Queens Park, Toronto",
            "lat": 43.6677,
            "lng": -79.3948,
            "fee": "成人约 CA$26 / adult ~CA$26",
            "dwell_min": 240,
            "review_snippets": [
                "Allow 3–4 hours: the collection is enormous.",
                "Plan for at least 3–4 hours on a first visit.",
            ],
        },
        {
            "name": "Distillery District",
            "name_zh": "酿酒厂区",
            "category": "neighborhood",
            "website": "https://www.thedistillerydistrict.com/",
            "description": "Pedestrian historic district with galleries and cafes.",
            "description_zh": "步行历史街区，画廊与咖啡馆。",
            "parking": "paid lots on periphery / 外围付费停车场",
            "address": "55 Mill St, Toronto",
            "lat": 43.6503,
            "lng": -79.3596,
            "fee": "街区免费；商户另计 / district free",
            "dwell_min": 90,
        },
    ],
    "Kingston, ON": [
        {
            "name": "Fort Henry",
            "name_zh": "亨利堡",
            "category": "historic",
            "website": "https://www.forthenry.com/",
            "description": "19th-century fort with seasonal living-history programs.",
            "description_zh": "19世纪要塞，季节性历史演绎。",
            "parking": "on-site lot / 现场停车场",
            "lat": 44.2305,
            "lng": -76.4593,
            "fee": "约 CA$20 / ~CA$20",
        },
        {
            "name": "Kingston 1000 Islands Cruises",
            "name_zh": "金斯顿千岛湖游船",
            "category": "cruise",
            "website": "https://www.1000islandscruises.ca/",
            "description": "Kingston harbour scenic cruises on the St. Lawrence.",
            "description_zh": "金斯顿港出发的圣劳伦斯河观光游船。",
            "parking": "harbour / downtown lots",
            "lat": 44.2295,
            "lng": -76.4805,
            "fee": "成人船票约 CA$32–48（航线而定） / adult ~CA$32–48",
            "dwell_min": 75,
        },
        {
            "name": "Thousand Islands viewpoints",
            "name_zh": "千岛湖观景点",
            "category": "scenic",
            "description": "River overlooks and cruise docks.",
            "description_zh": "河畔观景与游船码头。",
            "parking": "street / lot near waterfront",
            "lat": 44.2290,
            "lng": -76.4800,
            "fee": "观景免费；游船另计 / overlook free",
        },
    ],
    "Thousand Islands, ON": [
        {
            "name": "Gananoque Boat Line / Boldt Castle cruise docks",
            "name_zh": "甘纳诺克游船码头",
            "category": "scenic",
            "website": "https://www.ganboatline.com/",
            "description": "Thousand Islands scenic cruises; check seasonal schedules.",
            "description_zh": "千岛湖观光游船；注意季节班次。",
            "parking": "paid lot near docks / 码头附近付费停车",
            "lat": 44.3301,
            "lng": -76.1622,
            "fee": "观光船票约 CA$30–55（航线/时长而定） / scenic cruise ~CA$30–55",
        },
        {
            "name": "Thousand Islands National Park viewpoints",
            "name_zh": "千岛湖国家公园观景点",
            "category": "park",
            "website": "https://parks.canada.ca/pn-np/on/1000",
            "description": "Island parklands and river overlooks.",
            "description_zh": "岛屿公园与河畔观景。",
            "parking": "day-use lots where signed",
            "lat": 44.3520,
            "lng": -75.9650,
            "fee": "公园日票约 CA$9–13 / park day pass ~CA$9–13",
        },
        {
            "name": "Ivy Lea / riverside lookouts",
            "name_zh": "常春藤岬河景",
            "category": "scenic",
            "description": "St. Lawrence River overlooks along the corridor.",
            "description_zh": "圣劳伦斯河沿岸观景。",
            "parking": "pull-offs / small lots",
            "lat": 44.3700,
            "lng": -75.9800,
            "fee": "观景免费 / overlook free",
        },
    ],
    "Ottawa, ON": [
        {
            "name": "Parliament Hill",
            "name_zh": "国会山",
            "category": "landmark",
            "website": "https://www.parl.ca/",
            "description": "Parliament buildings and grounds; security screening for tours.",
            "description_zh": "国会建筑与草坪；参观需安检。",
            "parking": "limited; use nearby paid garages",
            "lat": 45.4236,
            "lng": -75.7009,
            "fee": "草坪免费；内部导览可能收费 / grounds free",
        },
        {
            "name": "ByWard Market",
            "name_zh": "拜沃德市场",
            "category": "market",
            "website": "https://byward-market.com/",
            "description": "Market stalls, restaurants, nightlife.",
            "description_zh": "市集摊位、餐厅与夜生活。",
            "parking": "paid street / garages",
            "lat": 45.4285,
            "lng": -75.6910,
            "fee": "逛市场免费 / free to browse",
        },
        {
            "name": "Canadian Museum of History",
            "name_zh": "加拿大历史博物馆",
            "category": "museum",
            "website": "https://www.historymuseum.ca/",
            "description": "National history museum across the river in Gatineau.",
            "description_zh": "加蒂诺河对岸的国家历史博物馆。",
            "parking": "paid on-site",
            "lat": 45.4295,
            "lng": -75.7090,
            "fee": "成人约 CA$24 / adult ~CA$24",
        },
    ],
    "Montreal, QC": [
        {
            "name": "Old Montreal / Old Port",
            "name_zh": "老蒙特利尔 / 老港",
            "category": "historic",
            "website": "https://www.vieux.montreal.qc.ca/",
            "description": "Cobblestone historic quarter; watch RV height/parking limits.",
            "description_zh": "鹅卵石老城区；注意 RV 限高与停车。",
            "parking": "paid lots; limited street",
            "lat": 45.5075,
            "lng": -73.5544,
            "fee": "街区免费 / district free",
        },
        {
            "name": "Notre-Dame Basilica",
            "name_zh": "圣母大教堂",
            "category": "landmark",
            "website": "https://www.basiliquenotredame.ca/",
            "description": "Gothic Revival basilica; timed entry common in peak season.",
            "description_zh": "哥特复兴大教堂；旺季常需分时入场。",
            "parking": "nearby paid lots",
            "lat": 45.5046,
            "lng": -73.5561,
            "fee": "约 CA$16 / ~CA$16",
        },
        {
            "name": "Mount Royal Park",
            "name_zh": "皇家山公园",
            "category": "park",
            "website": "https://www.lemontroyal.qc.ca/",
            "description": "Hilltop park with overlooks of the city.",
            "description_zh": "山顶公园，可俯瞰市区。",
            "parking": "park lots / limited",
            "lat": 45.5048,
            "lng": -73.5878,
            "fee": "公园免费 / park free",
        },
    ],
}

_DEMO_RESTAURANTS: dict[str, dict[str, list[dict[str, Any]]]] = {
    "Toronto, ON": {
        "lunch": [
            {
                "name": "St. Lawrence Market food stalls",
                "name_zh": "圣劳伦斯市场美食档",
                "website": "https://www.stlawrencemarket.com/",
                "description": "Casual market lunches; try peameal bacon sandwich.",
                "description_zh": "市场简餐；可试烟肉三明治。",
                "parking": "paid lot under/near market",
                "address": "93 Front St E, Toronto",
                "lat": 43.6487,
                "lng": -79.3715,
            },
            {
                "name": "Terroni Queen",
                "name_zh": "Terroni Queen 意式",
                "website": "https://www.terroni.com/",
                "description": "Italian plates, busy at midday.",
                "description_zh": "意式简餐，午间较忙。",
                "parking": "street / nearby lots",
                "lat": 43.6479,
                "lng": -79.3965,
            },
        ],
        "dinner": [
            {
                "name": "The Broadview Hotel rooftop",
                "name_zh": "Broadview 酒店天台",
                "website": "https://www.thebroadviewhotel.ca/",
                "description": "Skyline dinner; reservations recommended.",
                "description_zh": "天际线晚餐；建议预约。",
                "parking": "hotel valet / nearby",
                "lat": 43.6592,
                "lng": -79.3505,
            },
            {
                "name": "Pai Northern Thai Kitchen",
                "name_zh": "Pai 北泰厨房",
                "website": "https://paitoronto.com/",
                "description": "Popular Thai; expect a wait without reservation.",
                "description_zh": "人气泰餐；未预约可能排队。",
                "parking": "paid street / lots",
                "landmark_restaurant": True,
                "lat": 43.6476,
                "lng": -79.4018,
                "fee": "人均约 CA$25–40 / ~CA$25–40 pp",
            },
        ],
    },
    "Kingston, ON": {
        "lunch": [
            {
                "name": "Pan Chancho Bakery",
                "name_zh": "Pan Chancho 烘焙",
                "website": "https://panchancho.com/",
                "description": "Bakery cafe near downtown.",
                "description_zh": "市中心附近烘焙咖啡店。",
                "parking": "street",
                "lat": 44.2307,
                "lng": -76.4860,
            }
        ],
        "dinner": [
            {
                "name": "Atomica Piazza",
                "name_zh": "Atomica 披萨",
                "website": "https://www.atomica.ca/",
                "description": "Wood-fired pizza downtown.",
                "description_zh": "市中心柴火披萨。",
                "parking": "street / lots",
                "lat": 44.2314,
                "lng": -76.4865,
            }
        ],
    },
    "Thousand Islands, ON": {
        "lunch": [
            {
                "name": "Gananoque waterfront cafe",
                "name_zh": "甘纳诺克水岸咖啡",
                "description": "Casual lunch near the boat docks.",
                "description_zh": "游船码头附近简餐。",
                "parking": "lot / street",
                "lat": 44.3295,
                "lng": -76.1630,
            },
            {
                "name": "Town bakery lunch",
                "name_zh": "镇上面包店午餐",
                "description": "Quick sandwiches before afternoon cruise.",
                "description_zh": "游船前的快餐三明治。",
                "parking": "street",
                "lat": 44.3310,
                "lng": -76.1650,
            },
        ],
        "dinner": [
            {
                "name": "Riverside inn dining",
                "name_zh": "河畔旅馆晚餐",
                "description": "Dinner with St. Lawrence views; reserve in season.",
                "description_zh": "圣劳伦斯河景晚餐；旺季建议预订。",
                "parking": "on-site",
                "lat": 44.3280,
                "lng": -76.1600,
            },
            {
                "name": "Gananoque pub dinner",
                "name_zh": "甘纳诺克酒吧晚餐",
                "description": "Casual local dinner option.",
                "description_zh": "当地休闲晚餐选择。",
                "parking": "street / lot",
                "lat": 44.3320,
                "lng": -76.1640,
            },
        ],
    },
    "Ottawa, ON": {
        "lunch": [
            {
                "name": "ByWard Market food hall picks",
                "name_zh": "拜沃德市场美食",
                "website": "https://byward-market.com/",
                "description": "Casual market lunch options.",
                "description_zh": "市场内多种简餐。",
                "parking": "paid garages",
                "lat": 45.4285,
                "lng": -75.6910,
            }
        ],
        "dinner": [
            {
                "name": "Beckta Dining & Wine",
                "name_zh": "Beckta 餐厅",
                "website": "https://www.beckta.com/",
                "description": "Fine dining; book ahead.",
                "description_zh": "精致晚餐；需提前预订。",
                "parking": "nearby paid",
                "landmark_restaurant": True,
                "lat": 45.4165,
                "lng": -75.6955,
            }
        ],
    },
    "Montreal, QC": {
        "lunch": [
            {
                "name": "Schwartz's Deli",
                "name_zh": "Schwartz's 熏肉店",
                "website": "https://schwartzsdeli.com/",
                "description": "Classic smoked meat; often a line.",
                "description_zh": "经典熏肉；常需排队。可当景点打卡。",
                "parking": "limited street",
                "landmark_restaurant": True,
                "as_attraction": True,
                "lat": 45.5231,
                "lng": -73.5948,
                "fee": "人均约 CA$20 / ~CA$20 pp",
            },
            {
                "name": "Olive + Gourmando",
                "name_zh": "Olive + Gourmando",
                "website": "https://oliveetgourmando.com/",
                "description": "Old Montreal cafe sandwiches.",
                "description_zh": "老城咖啡馆三明治。",
                "parking": "paid lots nearby",
                "lat": 45.5012,
                "lng": -73.5565,
                "fee": "人均约 CA$18 / ~CA$18 pp",
            },
        ],
        "dinner": [
            {
                "name": "Joe Beef",
                "name_zh": "Joe Beef",
                "website": "https://www.joebeef.ca/",
                "description": "Iconic Montreal dinner; hard reservations.",
                "description_zh": "蒙特利尔标志晚餐；难订位。著名餐馆可当景点。",
                "parking": "street / lots",
                "landmark_restaurant": True,
                "as_attraction": True,
                "lat": 45.4815,
                "lng": -73.5754,
                "fee": "人均约 CA$80+ / ~CA$80+ pp",
            },
            {
                "name": "L'Express",
                "name_zh": "L'Express 法式小馆",
                "website": "https://restaurantlexpress.ca/",
                "description": "Classic French bistro on St-Denis.",
                "description_zh": "圣丹尼大街经典法式小馆。",
                "parking": "street",
                "lat": 45.5234,
                "lng": -73.5812,
            },
        ],
    },
}


def _label(anchor: dict[str, Any], lang: str) -> str:
    lab = anchor.get("label")
    if isinstance(lab, dict):
        return str(lab.get(lang) or lab.get("en") or lab.get("zh") or anchor.get("place"))
    return str(lab or anchor.get("place"))


def _safe_tool(fn: ToolRunner | None, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if not fn:
        return {"answers": {}, "field_status": {}}
    try:
        return fn(name, args)
    except Exception as exc:  # noqa: BLE001
        return {"answers": {"error": str(exc)}, "field_status": {name: "uncertain"}}


def _enrich_item(
    raw: dict[str, Any],
    *,
    kind: str,
    day_index: int,
    idx: int,
    lang: str,
    fallback_lat: float | None = None,
    fallback_lng: float | None = None,
) -> dict[str, Any]:
    """Normalize a place/event/meal into a UI-friendly detail card with dwell window."""
    from rv_tools.dwell import apply_dwell_fields

    name = raw.get("name")
    if lang == "zh" and raw.get("name_zh"):
        name = raw.get("name_zh")
    desc = raw.get("description")
    if lang == "zh" and raw.get("description_zh"):
        desc = raw.get("description_zh")
    item_id = raw.get("id") or f"{kind}_{day_index}_{idx}"
    base = {
        "id": item_id,
        "name": name,
        "kind": kind,
        "day_index": day_index,
        "category": raw.get("category"),
        "types": raw.get("types") or [],
        "address": raw.get("address"),
        "rating": raw.get("rating"),
        "ratings_count": raw.get("ratings_count") or raw.get("userRatingCount"),
        "lat": raw.get("lat") if raw.get("lat") is not None else fallback_lat,
        "lng": raw.get("lng") if raw.get("lng") is not None else fallback_lng,
        "maps_uri": raw.get("maps_uri"),
        "website": raw.get("website"),
        "description": desc or raw.get("note"),
        "parking": raw.get("parking"),
        "provider": raw.get("provider") or ("demo" if raw.get("name_zh") else None),
        "source": raw.get("source"),
        "along_town": raw.get("along_town"),
        "route_distance_km": raw.get("route_distance_km"),
        "window_start": raw.get("window_start"),
        "window_end": raw.get("window_end"),
        "start_time": raw.get("start_time") or raw.get("local_start"),
        "end_time": raw.get("end_time") or raw.get("local_end"),
        "overnight_impact": raw.get("overnight_impact"),
        "distance_km": raw.get("distance_km"),
        "service_types": raw.get("service_types"),
        "score": raw.get("score"),
        "selected": bool(raw.get("selected", False)),
        "landmark_restaurant": bool(raw.get("landmark_restaurant") or raw.get("as_attraction")),
        "as_attraction": bool(raw.get("as_attraction") or raw.get("landmark_restaurant")),
        "fee": raw.get("fee") or raw.get("price") or raw.get("cost") or _format_fee(raw, lang, kind=kind),
        "price": raw.get("price") or raw.get("fee"),
        "price_level": raw.get("price_level") or raw.get("priceLevel"),
        "fee_source": raw.get("fee_source"),
        "review_snippets": list(raw.get("review_snippets") or []),
        "dwell_min": raw.get("dwell_min") or raw.get("visit_duration_min"),
        "opening_hours": raw.get("opening_hours") or raw.get("regular_opening_hours"),
    }
    return apply_dwell_fields(base, kind=kind, lang=lang)


def _format_fee(raw: dict[str, Any], lang: str, *, kind: str = "attraction") -> str | None:
    """Normalize assorted price fields into a short display string."""
    from rv_tools.fee_research import format_fee_fields

    return format_fee_fields(raw, lang=lang, kind=kind)


def _places_along_corridor(
    places_fn: ToolRunner | None,
    *,
    coords: list[list[float]] | list[tuple[float, float]] | None,
    corridor_from: dict[str, Any],
    corridor_to: dict[str, Any],
    interests: list[str] | None,
    lang: str,
    day_index: int,
    demo: bool,
    existing_names: set[str],
    max_per_point: int = 4,
    max_total: int = 18,
    origin_label: str | None = None,
    destination_label: str | None = None,
    think: Callable[..., None] | None = None,
    towns: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Primary POI source: resolve towns on the Google route, then Places by town + hobbies.

    Flow: route polyline → reverse-geocode towns (Oshawa, Cobourg, Kingston…) →
    search ``"{town} {hobby query}"`` so mid-corridor small towns are not skipped.
    Pass ``towns=`` to reuse a trip-level cache (avoid reverse-geocoding every day).
    """
    from rv_tools.drive_legs import distance_to_polyline_km
    from rv_tools.interests import interest_place_types, interest_search_queries
    from rv_tools.route_towns import (
        demo_towns_for_corridor,
        resolve_towns_along_route,
        sample_points_by_distance,
    )

    queries = interest_search_queries(interests, lang=lang)
    found: list[dict[str, Any]] = []
    seen = set(n.lower() for n in existing_names)
    max_off_route_km = 40.0
    max_towns_search = 5

    def _accept(
        p: dict[str, Any],
        *,
        lat: float,
        lng: float,
        provider: str,
        town: str | None = None,
    ) -> bool:
        nm = str(p.get("name") or "").strip()
        if not nm or nm.lower() in seen:
            return False
        row = dict(p)
        plat = row.get("lat")
        plng = row.get("lng")
        if plat is not None and plng is not None and coords:
            d = distance_to_polyline_km(float(plat), float(plng), coords)
            if d is not None and d > max_off_route_km:
                return False
            if d is not None:
                row["route_distance_km"] = round(d, 2)
        if town:
            row["along_town"] = town
            desc = row.get("description") or ""
            if town not in str(desc):
                row["description"] = (
                    f"{desc} · {town}".strip(" ·")
                    if desc
                    else (f"途经 {town}" if lang == "zh" else f"Along route near {town}")
                )
        seen.add(nm.lower())
        found.append(
            _enrich_item(
                {**row, "provider": provider, "source": "along_route"},
                kind="attraction",
                day_index=day_index,
                idx=200 + len(found),
                lang=lang,
                fallback_lat=lat,
                fallback_lng=lng,
            )
        )
        return True

    # 1) Identify towns / localities along this day's corridor segment
    if towns is None:
        towns = []
        if demo or places_fn is None:
            towns = demo_towns_for_corridor(origin_label, destination_label)
            if not towns:
                samples = sample_points_by_distance(coords, max_samples=4, min_spacing_km=40)
                for i, (lat, lng) in enumerate(samples):
                    towns.append(
                        {
                            "name": (
                                f"沿途站点 {i + 1}" if lang == "zh" else f"Route stop {i + 1}"
                            ),
                            "lat": lat,
                            "lng": lng,
                            "provider": "demo_sample",
                        }
                    )
        else:
            towns = resolve_towns_along_route(
                coords, language=lang, max_towns=8, min_spacing_km=28.0
            )
            if not towns:
                towns = demo_towns_for_corridor(origin_label, destination_label)
    towns = list(towns or [])[:max_towns_search]

    if think and towns:
        names = "、".join(t["name"] for t in towns[:8])
        if lang == "zh":
            think(
                f"第 {day_index} 天途经城镇",
                f"已沿路线识别：{names}。将按城镇名称检索爱好相关景点。",
                kind="tool",
            )
        else:
            think(
                f"Day {day_index} towns along route",
                f"Resolved: {names}. Searching attractions by town + hobbies.",
                kind="tool",
            )
    try:
        from rv_tools.plan_log import plog

        plog(
            "day %s along-towns (%d): %s",
            day_index,
            len(towns),
            [t.get("name") for t in towns],
        )
    except Exception:  # noqa: BLE001
        pass

    if not towns:
        return found

    if demo or places_fn is None:
        interest_hint = (interests or ["park", "nature"])[0]
        for i, town in enumerate(towns[:5]):
            tname = str(town.get("name") or f"town{i}")
            lat = float(town.get("lat") or 0)
            lng = float(town.get("lng") or 0)
            label = (
                f"{tname} · 公园/景点"
                if lang == "zh"
                else f"{tname} park / sights"
            )
            if label.lower() in seen:
                continue
            found.append(
                _enrich_item(
                    {
                        "name": label,
                        "category": interest_hint,
                        "description": f"Demo stop in {tname}",
                        "description_zh": f"途经 {tname} 的演示景点（按城镇检索）",
                        "lat": lat,
                        "lng": lng,
                        "rating": 4.4,
                        "provider": "demo_town",
                        "source": "along_route",
                        "along_town": tname,
                        "types": [interest_hint, "park", "tourist_attraction"],
                    },
                    kind="attraction",
                    day_index=day_index,
                    idx=100 + i,
                    lang=lang,
                    fallback_lat=lat,
                    fallback_lng=lng,
                )
            )
            seen.add(label.lower())
        return found

    # 2) PRIMARY: Places text search scoped to each town + hobby query (1 query/town)
    primary_q = queries[0] if queries else ("公园" if lang == "zh" else "parks")
    for town in towns:
        tname = str(town.get("name") or "").strip()
        if not tname:
            continue
        tlat = float(town.get("lat") or corridor_from.get("lat") or 0)
        tlng = float(town.get("lng") or corridor_from.get("lng") or 0)
        detail_q = (
            f"{primary_q} in {tname} attractions"
            if lang == "en"
            else f"{tname} {primary_q} 景点"
        )
        out = _safe_tool(
            places_fn,
            "places_search",
            {
                "text_query": detail_q,
                "lat": tlat,
                "lng": tlng,
                "radius_m": 18000,
                "max_results": min(max_per_point, 3),
                "language": "zh" if lang == "zh" else "en",
            },
        )
        for p in (out.get("answers") or {}).get("places") or []:
            _accept(
                p,
                lat=tlat,
                lng=tlng,
                provider="google_places_town",
                town=tname,
            )
            if len(found) >= max_total:
                return found

    # 3) SECONDARY: Nearby Search on a few town centers only
    types = interest_place_types(interests)
    for town in towns[::2][:2]:
        tname = str(town.get("name") or "")
        tlat = float(town.get("lat") or 0)
        tlng = float(town.get("lng") or 0)
        out = _safe_tool(
            places_fn,
            "places_search",
            {
                "lat": tlat,
                "lng": tlng,
                "radius_m": 15000,
                "included_types": types,
                "max_results": 2,
                "language": "zh" if lang == "zh" else "en",
            },
        )
        for p in (out.get("answers") or {}).get("places") or []:
            _accept(
                p,
                lat=tlat,
                lng=tlng,
                provider="google_places_nearby_town",
                town=tname,
            )
            if len(found) >= max_total:
                return found
    return found


def _places_for_day(
    places_fn: ToolRunner | None,
    anchor: dict[str, Any],
    lang: str,
    *,
    demo: bool,
    day_index: int = 1,
    interests: list[str] | None = None,
) -> list[dict[str, Any]]:
    place = str(anchor.get("place") or "")
    if demo or places_fn is None:
        rows = _DEMO_ATTRACTIONS.get(place) or []
        return [
            _enrich_item(
                {**r, "provider": "demo"},
                kind="attraction",
                day_index=day_index,
                idx=i,
                lang=lang,
                fallback_lat=r.get("lat") if r.get("lat") is not None else anchor.get("lat"),
                fallback_lng=r.get("lng") if r.get("lng") is not None else anchor.get("lng"),
            )
            for i, r in enumerate(rows)
        ]

    from rv_tools.interests import interest_search_queries

    q = anchor.get("attraction_query") or {}
    query = q.get(lang) if isinstance(q, dict) else q
    interest_qs = interest_search_queries(interests, lang=lang)
    if interest_qs and interests:
        # Bias city search with hobbies, still anchored at day place
        tip = interest_qs[0]
        query = f"{place} {tip}" if place else tip
    if not query:
        query = f"{place} attractions"
    # Keep queries local — bare “nature parks” retrieves Zion NP via soft bias
    if place and place not in str(query):
        query = f"{place} {query}"
    # Ask for detail-rich results (hours, typical visit length show up in reviews/summaries)
    detail_q = (
        f"{query} opening hours typical visit duration admission ticket prices reviews"
        if lang == "en"
        else f"{query} 开放时间 建议游览时长 门票价格 游客评价"
    )
    out = _safe_tool(
        places_fn,
        "places_search",
        {
            "text_query": detail_q,
            "lat": anchor.get("lat"),
            "lng": anchor.get("lng"),
            "radius_m": 20000,
            "max_results": 5,
            "language": "zh" if lang == "zh" else "en",
        },
    )
    places = (out.get("answers") or {}).get("places") or []
    if not places:
        return _places_for_day(
            None, anchor, lang, demo=True, day_index=day_index, interests=interests
        )
    return [
        _enrich_item(
            {**p, "provider": "google_places", "source": "city_hub"},
            kind="attraction",
            day_index=day_index,
            idx=i,
            lang=lang,
            fallback_lat=anchor.get("lat"),
            fallback_lng=anchor.get("lng"),
        )
        for i, p in enumerate(places[:4])
    ]


def _fallback_meals(anchor: dict[str, Any], lang: str, day_index: int) -> dict[str, list[dict[str, Any]]]:
    """Guarantee lunch/dinner choices even when city-specific demo/live data is empty."""
    place = str(anchor.get("place") or anchor.get("label") or "local")
    lat, lng = anchor.get("lat"), anchor.get("lng")
    if lang == "zh":
        lunch_raw = [
            {
                "name": f"{place} 附近轻食简餐 A",
                "description": "当日锚点附近的午餐备选（演示/回退）。",
                "parking": "路边或商场停车",
                "fee": "人均约 CA$15–25",
                "lat": lat,
                "lng": lng,
            },
            {
                "name": f"{place} 附近咖啡馆 B",
                "description": "咖啡 + 简单午餐。",
                "parking": "街边停车",
                "fee": "人均约 CA$12–20",
                "lat": (float(lat) + 0.008) if lat is not None else None,
                "lng": (float(lng) + 0.006) if lng is not None else None,
            },
        ]
        dinner_raw = [
            {
                "name": f"{place} 当地特色餐厅 C",
                "description": "晚餐主选；建议预约。",
                "parking": "餐厅附近停车",
                "fee": "人均约 CA$30–50",
                "lat": (float(lat) - 0.005) if lat is not None else None,
                "lng": (float(lng) + 0.004) if lng is not None else None,
            },
            {
                "name": f"{place} 休闲晚餐 D",
                "description": "较轻松的晚餐备选。",
                "parking": "街边/停车场",
                "fee": "人均约 CA$25–40",
                "lat": (float(lat) + 0.004) if lat is not None else None,
                "lng": (float(lng) - 0.007) if lng is not None else None,
            },
        ]
    else:
        lunch_raw = [
            {
                "name": f"Lunch spot A near {place}",
                "description": "Fallback lunch option near today's anchor.",
                "parking": "street / lot",
                "fee": "~CA$15–25 pp",
                "lat": lat,
                "lng": lng,
            },
            {
                "name": f"Cafe B near {place}",
                "description": "Coffee and light lunch.",
                "parking": "street",
                "fee": "~CA$12–20 pp",
                "lat": (float(lat) + 0.008) if lat is not None else None,
                "lng": (float(lng) + 0.006) if lng is not None else None,
            },
        ]
        dinner_raw = [
            {
                "name": f"Dinner house C near {place}",
                "description": "Primary dinner pick; reserve if busy.",
                "parking": "nearby lot",
                "fee": "~CA$30–50 pp",
                "lat": (float(lat) - 0.005) if lat is not None else None,
                "lng": (float(lng) + 0.004) if lng is not None else None,
            },
            {
                "name": f"Casual dinner D near {place}",
                "description": "Relaxed dinner alternative.",
                "parking": "street / lot",
                "fee": "~CA$25–40 pp",
                "lat": (float(lat) + 0.004) if lat is not None else None,
                "lng": (float(lng) - 0.007) if lng is not None else None,
            },
        ]

    def _pack(rows: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
        return [
            _enrich_item(
                {**r, "provider": "fallback"},
                kind=kind,
                day_index=day_index,
                idx=i,
                lang=lang,
                fallback_lat=lat,
                fallback_lng=lng,
            )
            for i, r in enumerate(rows)
        ]

    return {"lunch": _pack(lunch_raw, "lunch"), "dinner": _pack(dinner_raw, "dinner")}


def _meals_for_day(
    places_fn: ToolRunner | None,
    anchor: dict[str, Any],
    lang: str,
    *,
    demo: bool,
    day_index: int,
    food_preferences: list[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    place = str(anchor.get("place") or "")
    fallback = _fallback_meals(anchor, lang, day_index)
    food_prefs = list(food_preferences or [])

    if demo or places_fn is None:
        demo_meals = _DEMO_RESTAURANTS.get(place) or {"lunch": [], "dinner": []}
        lunch = [
            _enrich_item(
                {
                    **r,
                    "provider": "demo",
                    "landmark_restaurant": r.get("landmark_restaurant"),
                    "as_attraction": r.get("as_attraction"),
                },
                kind="lunch",
                day_index=day_index,
                idx=i,
                lang=lang,
                fallback_lat=r.get("lat") if r.get("lat") is not None else anchor.get("lat"),
                fallback_lng=r.get("lng") if r.get("lng") is not None else anchor.get("lng"),
            )
            for i, r in enumerate(demo_meals.get("lunch") or [])
        ]
        dinner = [
            _enrich_item(
                {
                    **r,
                    "provider": "demo",
                    "landmark_restaurant": r.get("landmark_restaurant"),
                    "as_attraction": r.get("as_attraction"),
                },
                kind="dinner",
                day_index=day_index,
                idx=i,
                lang=lang,
                fallback_lat=r.get("lat") if r.get("lat") is not None else anchor.get("lat"),
                fallback_lng=r.get("lng") if r.get("lng") is not None else anchor.get("lng"),
            )
            for i, r in enumerate(demo_meals.get("dinner") or [])
        ]
        if not lunch:
            lunch = fallback["lunch"]
        if not dinner:
            dinner = fallback["dinner"]
        if food_prefs:
            from rv_tools.food_prefs import score_meal_for_food

            lunch = sorted(lunch, key=lambda m: -score_meal_for_food(m, food_prefs))
            dinner = sorted(dinner, key=lambda m: -score_meal_for_food(m, food_prefs))
        return {"lunch": lunch, "dinner": dinner}

    def _search(meal: str, query: str) -> list[dict[str, Any]]:
        out = _safe_tool(
            places_fn,
            "places_search",
            {
                "text_query": query,
                "lat": anchor.get("lat"),
                "lng": anchor.get("lng"),
                "radius_m": 8000,
                "max_results": 3,
                "language": "zh" if lang == "zh" else "en",
                "included_types": ["restaurant"],
            },
        )
        places = (out.get("answers") or {}).get("places") or []
        if not places:
            demo_hit = _meals_for_day(
                None,
                anchor,
                lang,
                demo=True,
                day_index=day_index,
                food_preferences=food_prefs,
            ).get(meal) or []
            return demo_hit or fallback.get(meal) or []
        return [
            _enrich_item(
                {**p, "provider": "google_places"},
                kind=meal,
                day_index=day_index,
                idx=i,
                lang=lang,
                fallback_lat=anchor.get("lat"),
                fallback_lng=anchor.get("lng"),
            )
            for i, p in enumerate(places[:3])
        ]

    from rv_tools.food_prefs import food_search_queries, score_meal_for_food

    cuisine_qs = food_search_queries(food_prefs, lang=lang)
    if cuisine_qs:
        cuisine_blob = " ".join(cuisine_qs[:2])
        lunch_q = (
            f"{cuisine_blob} lunch near {place}"
            if lang == "en"
            else f"{place} 附近 {cuisine_blob} 午餐"
        )
        dinner_q = (
            f"{cuisine_blob} dinner near {place}"
            if lang == "en"
            else f"{place} 附近 {cuisine_blob} 晚餐"
        )
    else:
        lunch_q = f"best lunch restaurants near {place}" if lang == "en" else f"{place} 附近午餐 餐厅"
        dinner_q = f"best dinner restaurants near {place}" if lang == "en" else f"{place} 附近晚餐 餐厅"
    lunch = _search("lunch", lunch_q)
    dinner = _search("dinner", dinner_q)
    if not lunch:
        lunch = fallback["lunch"]
    if not dinner:
        dinner = fallback["dinner"]
    if food_prefs:
        lunch = sorted(lunch, key=lambda m: -score_meal_for_food(m, food_prefs))
        dinner = sorted(dinner, key=lambda m: -score_meal_for_food(m, food_prefs))
    return {"lunch": lunch, "dinner": dinner}


def plan_corridor_trip(
    *,
    origin: str = "Toronto, ON",
    destination: str = "Thousand Islands, ON",
    days: int = 2,
    language: str = "zh",
    start_date: str | None = None,
    traveler_profile: dict[str, Any] | None = None,
    demo: bool | None = None,
    tools: dict[str, ToolRunner] | None = None,
    trip_id: str = "trip_corridor",
    export_dir: str | None = None,
    on_board_publish: Callable[[dict[str, Any]], None] | None = None,
    search: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """
    Build a multi-day corridor itinerary with attractions, events, overnight, services.
    Publishes a hierarchical task_board for Web orchestration visibility.
    """
    from rv_tools.specialists import run_corridor_specialists
    from rv_tools.task_board import TaskBoardBuilder
    from rv_tools.traveler_profile import normalize_profile

    lang = normalize_lang(language)
    tools = tools or {}
    days = max(2, min(int(days), 10))
    profile = normalize_profile(traveler_profile)
    if not start_date and profile.get("trip_start_date"):
        start_date = str(profile["trip_start_date"])

    dest_l = destination.lower()
    origin_l = origin.lower()
    is_ti = any(
        k in destination or k in dest_l
        for k in ("千岛", "Thousand", "thousand", "Gananoque", "gananoque")
    )
    is_montreal = any(
        k in destination or k in dest_l for k in ("Montreal", "montreal", "蒙特利尔")
    )
    anchors = _build_day_anchors(origin, destination, days)

    use_demo = demo
    if use_demo is None:
        import os

        use_demo = not bool(os.environ.get("GOOGLE_MAPS_API_KEY", "").strip())

    route_fn = tools.get("route_maps") or route_maps_tool
    places_fn = tools.get("places_search") or places_search_tool
    events_fn = tools.get("local_events") or local_events_tool
    overnight_fn = tools.get("overnight_candidates") or overnight_candidates_tool
    services_fn = tools.get("rv_services") or rv_services_tool
    weather_fn = tools.get("weather") or weather_forecast_tool

    # Ensure specialist tools are available even if caller only passed a subset
    tool_bag: dict[str, ToolRunner] = {
        "route_maps": route_fn,
        "weather": weather_fn,
        "immigration_stay": tools.get("immigration_stay") or __import__(
            "rv_tools.compliance", fromlist=["immigration_stay_tool"]
        ).immigration_stay_tool,
        "places_search": places_fn,
        "local_events": events_fn,
        "overnight_candidates": overnight_fn,
        "rv_services": services_fn,
    }
    tool_bag.update(tools)

    board = TaskBoardBuilder(
        graph_id=f"g_orch_{trip_id}",
        agent="orchestrator",
        label="编排 AI（走廊行程）" if lang == "zh" else "Orchestrator (corridor trip)",
        on_publish=on_board_publish,
    )
    board.add(
        "intent",
        title="理解需求" if lang == "zh" else "Understand request",
        kind="intent",
        status="running",
        detail=f"{days} 日 · {origin} → {destination}" if lang == "zh" else f"{days}d · {origin} → {destination}",
    )
    board.add(
        "specialists",
        title="派发专家代理" if lang == "zh" else "Dispatch specialists",
        kind="orchestrate",
        status="pending",
        depends_on=["intent"],
        detail="道路 / 天气 / 签证" if lang == "zh" else "roads / weather / visa",
    )
    board.add(
        "days",
        title="按日检索景点·活动·过夜" if lang == "zh" else "Day-by-day attractions · events · overnight",
        kind="plan",
        status="pending",
        depends_on=["specialists"],
    )
    board.add(
        "synthesize",
        title="汇总行程与导出" if lang == "zh" else "Synthesize itinerary & exports",
        kind="synthesize",
        status="pending",
        depends_on=["days"],
    )

    thinking_steps: list[dict[str, Any]] = []

    def _think(title: str, detail: str, *, kind: str = "step") -> None:
        thinking_steps.append({"kind": kind, "title": title, "detail": detail})
        try:
            from rv_tools.plan_log import plog

            plog("[%s] %s — %s", kind, title, detail)
        except Exception:  # noqa: BLE001
            pass

    from rv_tools.plan_log import ensure_planner_logging, plog, plog_section

    ensure_planner_logging()
    plog_section(f"plan_corridor_trip {origin} → {destination} days={days} demo={use_demo}")
    plog(
        "profile: wake=%s sleep=%s interests=%s food=%s transport=%s",
        profile.get("wake_time"),
        profile.get("sleep_time"),
        profile.get("interests"),
        profile.get("food_preferences"),
        profile.get("primary_transport") or profile.get("transport_modes"),
    )
    plog(
        "anchors: %s",
        [(a.get("day_index"), a.get("place"), a.get("drive_hours")) for a in anchors],
    )

    if lang == "zh":
        _think(
            "理解需求",
            f"用户要 {days} 日休闲行程：{origin} → {destination}，需覆盖景点、游行/活动、过夜与补给。",
            kind="intent",
        )
        from rv_tools.interests import interest_labels

        hobby = "、".join(interest_labels(profile.get("interests"), lang="zh")) or "公园/自然等"
        if is_ti:
            strategy = (
                "先取 Google 路线，再反查途经小镇（如奥沙瓦、Cobourg、金斯顿等），"
                f"按城镇名 + 爱好（{hobby}）检索景点；控制驾驶时长，留足游船与观景。"
            )
        elif is_montreal:
            strategy = (
                "先取 Google 主路线并识别途经城镇，再按城镇检索兴趣点；"
                "途经金斯顿（→渥太华）→蒙特利尔，避免单日超长驾驶。"
            )
        else:
            strategy = (
                f"先取 Google 路线 {origin} → {destination}，识别途经小镇/地区，"
                f"再按城镇名 + 爱好（{hobby}）检索；城市锚点仅作补充。"
            )
        _think("路线策略", strategy, kind="strategy")
    else:
        _think(
            "Understand request",
            f"{days}-day leisure trip {origin} → {destination} with attractions, events, overnight and RV services.",
            kind="intent",
        )
        from rv_tools.interests import interest_labels

        hobby_en = ", ".join(interest_labels(profile.get("interests"), lang="en")) or "parks/nature"
        if is_ti:
            strategy = (
                "Google route → reverse-geocode towns (Oshawa, Cobourg, Kingston…) → "
                f"search by town + hobbies ({hobby_en}); leave time for cruises."
            )
        elif is_montreal:
            strategy = (
                f"Google route → towns along corridor → Places by town + hobbies ({hobby_en}) "
                "via Kingston/Ottawa to Montreal."
            )
        else:
            strategy = (
                f"Google route {origin} → {destination} → identify towns along the way → "
                f"search attractions by town + hobbies ({hobby_en})."
            )
        _think("Routing strategy", strategy, kind="strategy")
    board.set_ok("intent")

    # --- Specialist dispatch (roads / weather / visa) ---
    board.set_running(
        "specialists",
        detail="正在派发道路、天气、签证专家…" if lang == "zh" else "Dispatching roads, weather, visa…",
    )
    specialist_children: dict[str, dict[str, Any]] = {}

    def _attach_spec(cap: str, child: dict[str, Any]) -> None:
        specialist_children[cap] = child
        board.update(
            "specialists",
            children={
                "graph_id": f"g_specs_{trip_id}",
                "agent": "specialists",
                "label": "专家代理" if lang == "zh" else "Specialists",
                "revision": board.revision,
                "nodes": [
                    {
                        "task_id": k,
                        "kind": "specialist",
                        "status": "running"
                        if (v.get("summary") or {}).get("running")
                        else (
                            "failed"
                            if (v.get("summary") or {}).get("failed")
                            else "ok"
                            if (v.get("summary") or {}).get("ok")
                            else "pending"
                        ),
                        "title": v.get("label") or k,
                        "children": v,
                    }
                    for k, v in specialist_children.items()
                ],
            },
        )

    _trip_end = None
    if start_date:
        try:
            _trip_end = (
                date.fromisoformat(str(start_date)[:10]) + timedelta(days=days - 1)
            ).isoformat()
        except ValueError:
            _trip_end = None
    spec_results = run_corridor_specialists(
        origin=origin,
        destination=destination,
        lang=lang,
        tools=tool_bag,
        search=search,
        use_demo=bool(use_demo),
        on_publish=on_board_publish,
        board_attach=_attach_spec,
        traveler_profile=profile,
        trip_end_date=_trip_end,
    )
    # Prefer roads specialist route answers when available
    roads_ans = (spec_results.get("route_maps") or {}).get("answers") or {}
    weather_ans = (spec_results.get("weather") or {}).get("answers") or {}
    visa_ans = (spec_results.get("immigration_stay") or {}).get("answers") or {}

    spec_nodes = []
    for cap, res in spec_results.items():
        spec_nodes.append(
            {
                "task_id": cap,
                "kind": "specialist",
                "status": res.get("status") or "ok",
                "title": res.get("title") or cap,
                "detail": res.get("followups_suggested") and res["followups_suggested"][0] or "",
                "children": res.get("task_board"),
            }
        )
    board.set_ok(
        "specialists",
        detail="专家任务完成" if lang == "zh" else "Specialists done",
        children={
            "graph_id": f"g_specs_{trip_id}",
            "agent": "specialists",
            "label": "专家代理" if lang == "zh" else "Specialists",
            "revision": 1,
            "nodes": spec_nodes,
        },
    )
    if lang == "zh":
        _think("派发专家", "已派发道路 / 天气 / 签证专家；签证专家在需要时可再派网络浏览代理。", kind="orchestrate")
    else:
        _think(
            "Dispatch specialists",
            "Dispatched roads / weather / visa specialists; visa may further dispatch the web browse agent.",
            kind="orchestrate",
        )

    # Route: use specialist answers if present, else direct tool (legacy path)
    route_out = {"answers": roads_ans} if roads_ans.get("routes") else _safe_tool(
        route_fn,
        "route_maps",
        {
            "origin": {"place": origin},
            "destination": {"place": destination},
            "intermediates": [
                {"location": {"latLng": {"latitude": a["lat"], "longitude": a["lng"]}}}
                for a in anchors[1:-1][:3]
            ]
            if not use_demo
            else [],
        },
    )
    # maps tool may fail without key — synthesize polyline from anchors
    routes = (route_out.get("answers") or {}).get("routes") or []
    if routes:
        rtmp = routes[0]
        n_coords = len(rtmp.get("overview_coords") or [])
        if lang == "zh":
            _think(
                "拉取主路线",
                f"已取得 Google 走廊路线约 {rtmp.get('distance_km')} km / {rtmp.get('duration_hours')} h"
                f"（{rtmp.get('summary') or rtmp.get('mode') or 'route'}，折线点 {n_coords}）。"
                "下一步反查途经小镇/地区，再按城镇名检索爱好相关景点。",
                kind="tool",
            )
        else:
            _think(
                "Fetch corridor route",
                f"Got Google route ~{rtmp.get('distance_km')} km / {rtmp.get('duration_hours')} h"
                f" ({rtmp.get('summary') or rtmp.get('mode') or 'route'}, {n_coords} polyline pts). "
                "Next: resolve towns along the route, then search attractions by town.",
                kind="tool",
            )
    if not routes:
        coords = [[a["lat"], a["lng"]] for a in anchors]
        # dedupe consecutive
        dedup = [coords[0]]
        for c in coords[1:]:
            if c != dedup[-1]:
                dedup.append(c)
        routes = [
            {
                "summary": f"{origin} → {destination}",
                "distance_km": round(
                    sum(
                        _haversine(dedup[i][0], dedup[i][1], dedup[i + 1][0], dedup[i + 1][1])
                        for i in range(len(dedup) - 1)
                    ),
                    1,
                ),
                "duration_hours": round(sum(float(a.get("drive_hours") or 0) for a in anchors), 1),
                "overview_coords": dedup,
                "mode": "anchor_fallback",
            }
        ]
        route_out = {
            "answers": {"routes": routes, "mode": "anchor_fallback"},
            "field_status": {"route": "found"},
        }
        if lang == "zh":
            _think("路线回退", "无可用 Maps 结果，改用锚点几何拼接走廊。", kind="tool")
        else:
            _think("Route fallback", "No Maps route; using anchor geometry.", kind="tool")

    r0 = routes[0]
    coords = r0.get("overview_coords") or []
    if not coords and r0.get("overview_polyline"):
        from rv_tools.maps import decode_polyline

        coords = [list(p) for p in decode_polyline(r0["overview_polyline"])]

    # Resolve towns ONCE for the whole corridor (reused by each day — was the hang cause)
    from rv_tools.route_towns import demo_towns_for_corridor, resolve_towns_along_route

    trip_towns: list[dict[str, Any]] = []
    if use_demo:
        trip_towns = demo_towns_for_corridor(origin, destination)
    else:
        trip_towns = resolve_towns_along_route(
            coords, language=lang, max_towns=10, min_spacing_km=26.0
        )
        if not trip_towns:
            trip_towns = demo_towns_for_corridor(origin, destination)
    if trip_towns:
        names = "、".join(t["name"] for t in trip_towns[:10])
        if lang == "zh":
            _think(
                "途经城镇",
                f"整段走廊识别到 {len(trip_towns)} 个地区：{names}。各日将分摊检索，避免重复卡死。",
                kind="tool",
            )
        else:
            _think(
                "Towns along route",
                f"Resolved {len(trip_towns)} localities: {names}. Days share this list (no re-geocode).",
                kind="tool",
            )
        try:
            from rv_tools.plan_log import plog

            plog("trip towns (%d): %s", len(trip_towns), [t.get("name") for t in trip_towns])
        except Exception:  # noqa: BLE001
            pass

    start = date.fromisoformat(start_date) if start_date else date.today() + timedelta(days=7)
    end = start + timedelta(days=days - 1)

    day_plans: list[dict[str, Any]] = []
    all_waypoints: list[dict[str, Any]] = []
    day_child_nodes: list[dict[str, Any]] = []

    board.set_running(
        "days",
        detail="按日检索景点 / 活动 / 过夜…" if lang == "zh" else "Day-by-day search…",
    )

    day_anchors = list(anchors[:days])
    for ai, anchor in enumerate(day_anchors):
        di = int(anchor["day_index"])
        label = _label(anchor, lang)
        day_tid = f"day_{di}"
        board.add(
            day_tid,
            title=(f"第 {di} 天 · {label}" if lang == "zh" else f"Day {di} · {label}"),
            kind="day",
            status="running",
            depends_on=["days"],
        )
        day_date = (start + timedelta(days=di - 1)).isoformat()
        interests = list(profile.get("interests") or [])

        # Attractions: deferred until Google route samples are ready (along-route primary).
        meals = _meals_for_day(
            places_fn if not use_demo else None,
            anchor,
            lang,
            demo=use_demo,
            day_index=di,
            food_preferences=list(profile.get("food_preferences") or []),
        )

        ev = _safe_tool(
            events_fn,
            "local_events",
            {
                "lat": anchor["lat"],
                "lng": anchor["lng"],
                "radius_km": 80,
                "start_date": day_date,
                "end_date": (start + timedelta(days=di + 2)).isoformat(),
                "demo": True if use_demo else None,
                "max_results": 5,
            },
        )
        events = (ev.get("answers") or {}).get("events") or []
        # If live empty, still try demo fixtures near this lat
        if not events:
            ev2 = local_events_tool(
                "local_events",
                {
                    "lat": anchor["lat"],
                    "lng": anchor["lng"],
                    "radius_km": 500,  # fixtures are CA-west; widen then filter lightly
                    "demo": True,
                    "max_results": 3,
                },
            )
            # Prefer inventing local demo event labels for eastern corridor
            events = _local_demo_events(anchor, lang, day_date)

        if use_demo:
            camps = [
                {
                    "name": f"{label} RV Park (suggested)" if lang == "en" else f"{label} RV 营地（建议检索）",
                    "lat": anchor["lat"],
                    "lng": anchor["lng"],
                    "score": 50,
                    "provider": "placeholder",
                    "overnight_eligible": True,
                }
            ]
        else:
            ov = _safe_tool(
                overnight_fn,
                "overnight_candidates",
                {
                    "lat": anchor["lat"],
                    "lng": anchor["lng"],
                    "radius_m": 35000,
                    "max_results": 5,
                    "overnight": {
                        "hookup": {"level": "full_hookup", "must_have": ["electric", "water"]},
                        "site_style": {
                            "allow_private_campground": True,
                            "allow_boondock": False,
                        },
                    },
                },
            )
            camps = (ov.get("answers") or {}).get("candidates") or []
            if not camps:
                camps = [
                    {
                        "name": f"{label} RV Park (suggested)",
                        "name_zh": f"{label} RV 营地（建议检索）",
                        "lat": anchor["lat"],
                        "lng": anchor["lng"],
                        "score": 50,
                        "provider": "placeholder",
                        "overnight_eligible": True,
                    }
                ]
        camp_preview = []
        for i, c in enumerate(camps[:3]):
            nm = c.get("name")
            if lang == "zh" and c.get("name_zh"):
                nm = c["name_zh"]
            camp_preview.append(
                _enrich_item(
                    {
                        "id": c.get("id") or f"overnight_{di}_{i}",
                        "name": nm,
                        "score": c.get("score"),
                        "provider": c.get("provider"),
                        "lat": c.get("lat"),
                        "lng": c.get("lng"),
                        "distance_km": c.get("distance_km"),
                        "address": c.get("address") or c.get("description"),
                        "website": c.get("website") or c.get("url"),
                        "description": c.get("description") or c.get("reason"),
                        "parking": c.get("parking")
                        or ("RV site / campground parking" if lang == "en" else "营地停车位"),
                        "category": c.get("category"),
                        "price": c.get("price"),
                        "price_level": c.get("price_level") or c.get("priceLevel"),
                        "fee": c.get("fee") or c.get("price"),
                    },
                    kind="overnight",
                    day_index=di,
                    idx=i,
                    lang=lang,
                    fallback_lat=anchor.get("lat"),
                    fallback_lng=anchor.get("lng"),
                )
            )

        svc = _safe_tool(
            services_fn,
            "rv_services",
            {
                "lat": anchor["lat"],
                "lng": anchor["lng"],
                "demo": True,
                "corridor_km": 40,
                "service_types": ["dump_station", "fresh_water", "propane", "fuel"],
                "max_results": 5,
            },
        )
        services = (svc.get("answers") or {}).get("services") or []
        # California demo fixtures won't match eastern corridor — supplement via Places
        if not services and not use_demo:
            for q, stype in (
                ("RV dump station", "dump_station"),
                ("propane fill", "propane"),
                ("gas station diesel", "fuel"),
            ):
                pout = _safe_tool(
                    places_fn,
                    "places_search",
                    {
                        "text_query": q,
                        "lat": anchor["lat"],
                        "lng": anchor["lng"],
                        "radius_m": 20000,
                        "max_results": 2,
                        "language": "en",
                    },
                )
                for p in (pout.get("answers") or {}).get("places") or []:
                    services.append(
                        {
                            "name": p.get("name"),
                            "service_types": [stype],
                            "distance_km": p.get("distance_km"),
                            "lat": p.get("lat"),
                            "lng": p.get("lng"),
                            "provider": "google_places",
                        }
                    )
        elif use_demo and not services:
            services = [
                {
                    "name": f"{label} dump / water (search locally)",
                    "service_types": ["dump_station", "fresh_water"],
                    "provider": "placeholder",
                }
            ]

        if use_demo:
            weather = {
                "place": anchor.get("place"),
                "note": "demo weather" if lang == "en" else "演示天气（未请求实况）",
            }
        else:
            wx = _safe_tool(
                weather_fn,
                "weather",
                {"place": anchor.get("place"), "origin": {"place": anchor.get("place")}},
            )
            weather = _weather_brief(wx, lang)

        enriched_events = [
            _enrich_item(
                {
                    **e,
                    "description": e.get("description")
                    or (
                        f"{e.get('category') or 'event'}; impact={e.get('overnight_impact')}"
                        if e.get("category")
                        else None
                    ),
                    "parking": e.get("parking")
                    or ("check venue parking" if lang == "en" else "请确认场馆停车"),
                    "website": e.get("website") or e.get("url") or e.get("info_url"),
                },
                kind="event",
                day_index=di,
                idx=i,
                lang=lang,
                fallback_lat=anchor.get("lat"),
                fallback_lng=anchor.get("lng"),
            )
            for i, e in enumerate(events[:4])
        ]
        enriched_services = [
            _enrich_item(
                {
                    **s,
                    "description": ",".join(s.get("service_types") or []) or s.get("name"),
                    "parking": s.get("parking")
                    or ("service site access" if lang == "en" else "补给点停车"),
                },
                kind="service",
                day_index=di,
                idx=i,
                lang=lang,
                fallback_lat=anchor.get("lat"),
                fallback_lng=anchor.get("lng"),
            )
            for i, s in enumerate(services[:4])
        ]

        # Corridor axis for this day: prev overnight/anchor → next overnight/anchor
        from rv_tools.drive_legs import distance_to_polyline_km, order_along_corridor
        from rv_tools.itinerary_select import _merge_landmark_restaurants

        prev_a = day_anchors[ai - 1] if ai > 0 else day_anchors[0]
        next_a = day_anchors[ai + 1] if ai + 1 < len(day_anchors) else day_anchors[-1]
        corridor_from = {"lat": float(prev_a["lat"]), "lng": float(prev_a["lng"])}
        corridor_to = {"lat": float(next_a["lat"]), "lng": float(next_a["lng"])}
        # Prefer overnight camp as day's end when available
        if camp_preview and camp_preview[0].get("lat") is not None:
            corridor_to = {
                "lat": float(camp_preview[0]["lat"]),
                "lng": float(camp_preview[0]["lng"]),
            }

        # 1) PRIMARY: Google route waypoints → Places for parks/beaches/trails/…
        # Slice trip towns for this day so days differ and we don't re-hit the same Places
        day_towns: list[dict[str, Any]] = []
        if trip_towns:
            n_t = len(trip_towns)
            if days <= 1 or n_t <= 1:
                day_towns = list(trip_towns)
            else:
                start_i = int(ai * n_t / days)
                end_i = int((ai + 1) * n_t / days)
                if end_i <= start_i:
                    end_i = min(n_t, start_i + 1)
                day_towns = trip_towns[start_i:end_i]
                if not day_towns:
                    day_towns = [trip_towns[min(ai, n_t - 1)]]

        along = _places_along_corridor(
            places_fn if not use_demo else None,
            coords=coords if coords else None,
            corridor_from=corridor_from,
            corridor_to=corridor_to,
            interests=interests,
            lang=lang,
            day_index=di,
            demo=use_demo,
            existing_names=set(),
            origin_label=str(origin),
            destination_label=str(destination),
            think=_think,
            towns=day_towns,
        )

        # 2) SECONDARY: day-anchor city hub (keep only if near the driving corridor)
        city_hub = _places_for_day(
            places_fn if not use_demo else None,
            anchor,
            lang,
            demo=use_demo,
            day_index=di,
            interests=interests,
        )
        existing = {str(a.get("name") or "").lower() for a in along}
        city_near: list[dict[str, Any]] = []
        for p in city_hub:
            nm = str(p.get("name") or "").lower()
            if not nm or nm in existing:
                continue
            if coords and p.get("lat") is not None and p.get("lng") is not None:
                d = distance_to_polyline_km(float(p["lat"]), float(p["lng"]), coords)
                if d is not None and d > 40.0:
                    continue
                p = {**p, "route_distance_km": round(d, 2) if d is not None else None}
            p = {**p, "source": p.get("source") or "city_hub"}
            city_near.append(p)
            existing.add(nm)

        attractions = list(along) + city_near[:4]
        meal_pool = {
            "lunch": list(meals.get("lunch") or []),
            "dinner": list(meals.get("dinner") or []),
        }
        attractions = _merge_landmark_restaurants(
            attractions, meal_pool, di, {}, lang=lang
        )
        attractions = order_along_corridor(
            attractions,
            origin=(corridor_from["lat"], corridor_from["lng"]),
            destination=(corridor_to["lat"], corridor_to["lng"]),
            route_coords=coords if coords else None,
        )

        if lang == "zh":
            _think(
                f"第 {di} 天 · {label}",
                (
                    f"角色={anchor.get('role')}；沿途兴趣点 {len(along)}、城市补充 {len(city_near)}；"
                    f"活动 {len(events)}、过夜候选 {len(camps)}、补给 {len(services)}。"
                    + (
                        f" 驾驶约 {anchor.get('drive_hours')} h / {anchor.get('drive_from_prev_km')} km。"
                        if anchor.get("drive_from_prev_km")
                        else ""
                    )
                ),
                kind="day",
            )
        else:
            _think(
                f"Day {di} · {label}",
                (
                    f"role={anchor.get('role')}; along-route={len(along)}, city-hub={len(city_near)}; "
                    f"events={len(events)}, overnight={len(camps)}, services={len(services)}."
                ),
                kind="day",
            )

        day_detail = (
            f"沿途 {len(along)} · 景点合计 {len(attractions)} · 活动 {len(events)} · "
            f"餐饮 {len(meals.get('lunch') or [])}+{len(meals.get('dinner') or [])} · 过夜 {len(camps)}"
            if lang == "zh"
            else (
                f"along-route {len(along)} · attractions {len(attractions)} · "
                f"events {len(events)} · meals · overnight {len(camps)}"
            )
        )
        board.set_ok(day_tid, detail=day_detail)
        day_child_nodes.append(
            {
                "task_id": day_tid,
                "kind": "day",
                "status": "ok",
                "title": f"第 {di} 天 · {label}" if lang == "zh" else f"Day {di} · {label}",
                "detail": day_detail,
            }
        )

        # Lunch nearer morning/start of day axis; dinner nearer overnight end
        lunch_list = order_along_corridor(
            list(meals.get("lunch") or []),
            origin=(corridor_from["lat"], corridor_from["lng"]),
            destination=(corridor_to["lat"], corridor_to["lng"]),
        )
        dinner_sorted = order_along_corridor(
            list(meals.get("dinner") or []),
            origin=(corridor_from["lat"], corridor_from["lng"]),
            destination=(corridor_to["lat"], corridor_to["lng"]),
        )
        # Prefer dinner options closer to day's end first in the list
        dinner_list = list(reversed(dinner_sorted)) if dinner_sorted else dinner_sorted
        meals = {**meals, "lunch": lunch_list, "dinner": dinner_list}

        # Research museum tickets / restaurant spend / cruise fares / RV camp fees
        from rv_tools.dwell_research import enrich_day_plan_dwells
        from rv_tools.fee_research import enrich_day_plan_fees

        # Catalog dwells/fees only on initial search — web scrapes were hanging 10-day plans
        # for many minutes per day (client timed out mid-run). Apply can re-enrich later.
        dwell_enriched = enrich_day_plan_dwells(
            {
                "attractions": attractions,
                "events": enriched_events,
            },
            lang=lang,
            allow_web=False,
        )
        attractions = dwell_enriched.get("attractions") or attractions
        enriched_events = dwell_enriched.get("events") or enriched_events

        fee_enriched = enrich_day_plan_fees(
            {
                "attractions": attractions,
                "events": enriched_events,
                "meals": meals,
                "overnight": camp_preview,
            },
            lang=lang,
            allow_web=False,
        )
        attractions = fee_enriched.get("attractions") or attractions
        enriched_events = fee_enriched.get("events") or enriched_events
        meals = fee_enriched.get("meals") or meals
        camp_preview = fee_enriched.get("overnight") or camp_preview
        meal_pool = {
            "lunch": list(meals.get("lunch") or []),
            "dinner": list(meals.get("dinner") or []),
        }

        # Keep: no-booking places + bookable places that are available
        from rv_tools.availability import filter_day_plan_availability

        avail = filter_day_plan_availability(
            {
                "date": day_date,
                "attractions": attractions,
                "events": enriched_events,
                "meals": meals,
                "overnight": camp_preview,
            },
            lang=lang,
            allow_web=False,
            trip_start=start.isoformat(),
        )
        attractions = avail.get("attractions") or attractions
        enriched_events = avail.get("events") or enriched_events
        meals = avail.get("meals") or meals
        camp_preview = avail.get("overnight") or camp_preview

        # Agent policy: 1 lunch, 1 dinner, 1 overnight; attractions only if time fits
        from rv_tools.day_select import apply_day_selection_policy

        drive_h = anchor.get("drive_hours")
        try:
            drive_h = float(drive_h) if drive_h is not None else None
        except (TypeError, ValueError):
            drive_h = None
        selected = apply_day_selection_policy(
            attractions=attractions,
            events=enriched_events,
            meals=meals,
            overnight=camp_preview,
            profile=profile,
            interests=list(profile.get("interests") or []),
            drive_hours=drive_h,
        )
        attractions = selected["attractions"]
        enriched_events = selected["events"]
        meals = selected["meals"]
        camp_preview = selected["overnight"]
        try:
            from rv_tools.plan_log import plog

            sel_a = [a.get("name") for a in attractions if a.get("selected")]
            plog(
                "day %s %s | along_route=%d city_hub=%d pool_attr=%d | selected=%s | policy=%s",
                di,
                label,
                len(along) if along else 0,
                len(city_near) if city_near else 0,
                len(attractions),
                sel_a,
                selected.get("selection_policy"),
            )
            for a in attractions:
                if not a.get("selected"):
                    continue
                plog(
                    "  pick %s | dwell_min=%s source=%s score=%s",
                    a.get("name"),
                    a.get("dwell_min"),
                    a.get("dwell_source"),
                    a.get("interest_score"),
                )
        except Exception:  # noqa: BLE001
            pass
        meal_pool = {
            "lunch": list(meals.get("lunch") or []),
            "dinner": list(meals.get("dinner") or []),
        }
        availability_excluded = avail.get("availability_excluded") or []

        day_plans.append(
            {
                "day_index": di,
                "date": day_date,
                "label": label,
                "place": anchor.get("place"),
                "lat": anchor["lat"],
                "lng": anchor["lng"],
                "role": anchor.get("role"),
                "corridor": {"from": corridor_from, "to": corridor_to},
                "drive": {
                    "hours": anchor.get("drive_hours"),
                    "km": anchor.get("drive_from_prev_km"),
                },
                "attractions": attractions,
                "events": enriched_events,
                "meals": meals,
                "meal_pool": meal_pool,
                "overnight": camp_preview,
                "services": enriched_services,
                "availability_excluded": availability_excluded,
                "selection_policy": selected.get("selection_policy"),
                "weather": weather,
                "schedule": {
                    "blocks": [],
                    "summary": (
                        "已搜景点并预勾选推荐；请确认勾选后点「按勾选重新安排」再生成时刻表"
                        if lang == "zh"
                        else "Sights ready with recommendations — confirm checkboxes, then Apply to build the timeline"
                    ),
                    "mode": "await_selection",
                },
            }
        )
        all_waypoints.append(
            {
                "name": label,
                "lat": anchor["lat"],
                "lng": anchor["lng"],
                "kind": "day_stop",
            }
        )
        for c in camp_preview[:1]:
            if c.get("lat") is not None:
                all_waypoints.append(
                    {
                        "name": c.get("name"),
                        "lat": c["lat"],
                        "lng": c["lng"],
                        "kind": "overnight",
                    }
                )

    board.set_ok(
        "days",
        detail=f"{len(day_plans)} 日完成" if lang == "zh" else f"{len(day_plans)} days done",
        children={
            "graph_id": f"g_days_{trip_id}",
            "agent": "day_planner",
            "label": "按日任务" if lang == "zh" else "Day tasks",
            "revision": 1,
            "nodes": day_child_nodes,
        },
    )
    # Remove per-day nodes from top-level board (they live under days.children)
    for n in list(board._order):
        if n.startswith("day_"):
            board._nodes.pop(n, None)
            board._order = [x for x in board._order if x != n]

    # Do NOT build a clock schedule yet — wait until the user confirms checkbox
    # selections via /api/itinerary/select (apply_itinerary_selections).
    if lang == "zh":
        _think(
            "待用户勾选",
            "已沿途检索景点/活动/餐饮/过夜并预勾选推荐项；请在行程面板勾选确认后，再点「按勾选重新安排」生成时刻表。",
            kind="schedule",
        )
    else:
        _think(
            "Await selection",
            "Corridor sights/events/meals/overnight are ready with recommendations; confirm checkboxes, then Apply to build the timeline.",
            kind="schedule",
        )

    risks = [
        t("disclaimer_legal", lang),
    ]
    if lang == "zh":
        if is_montreal:
            risks.append("安大略→魁北克注意双语标识；蒙特利尔老城停车/限高请现场确认。")
        else:
            risks.append("千岛湖游船旺季班次紧张；河岸停车场限高/过夜规则请现场确认。")
        if visa_ans:
            note = visa_ans.get("summary") or visa_ans.get("note") or visa_ans.get("guidance")
            if note:
                risks.append(f"签证专家：{note}")
        if weather_ans:
            risks.append("天气专家已核查走廊天气（详见任务板）。")
    else:
        if is_montreal:
            risks.append("ON→QC: expect bilingual signage; verify Old Montreal parking/height limits.")
        else:
            risks.append("Thousand Islands cruises get busy in season; check riverside parking/overnight rules.")
        if visa_ans:
            note = visa_ans.get("summary") or visa_ans.get("note") or visa_ans.get("guidance")
            if note:
                risks.append(f"Visa specialist: {note}")
        if weather_ans:
            risks.append("Weather specialist reviewed corridor conditions (see task board).")
    if lang == "zh":
        risks.append("节庆日营地可能满员，建议提前预订（尤其夏末周末）。")
    else:
        risks.append("Festival weekends fill RV parks — book early in peak season.")

    board.set_running("synthesize")
    narrative = format_itinerary_text(
        origin=origin,
        destination=destination,
        days=days,
        day_plans=day_plans,
        route=r0,
        risks=risks,
        lang=lang,
    )

    if lang == "zh":
        _think("汇总输出", "已生成按日行程文案，并导出 PDF / GPX / GeoJSON。", kind="synthesize")
    else:
        _think("Synthesize", "Day-by-day narrative ready; PDF / GPX / GeoJSON exported.", kind="synthesize")

    exports: dict[str, str] = {}
    route_coords = coords or [[a["lat"], a["lng"]] for a in anchors]
    if export_dir and route_coords:
        from pathlib import Path

        export_root = Path(export_dir)
        exports = write_trip_exports(
            export_root,
            route_coords if isinstance(route_coords[0], list) else [[c[0], c[1]] for c in route_coords],
            stem=trip_id,
            name=f"{origin} → {destination}",
            waypoints=all_waypoints,
        )
        if r0.get("overview_polyline"):
            gpx_alt = export_root / f"{trip_id}_polyline.gpx"
            gpx_alt.write_text(
                polyline_to_gpx(r0["overview_polyline"], name=trip_id),
                encoding="utf-8",
            )
            exports["gpx_polyline"] = str(gpx_alt.resolve())

        # Markdown (canonical Chinese/English narrative) + PDF summary
        md_path = export_root / "itinerary.md"
        md_path.write_text(narrative, encoding="utf-8")
        exports["markdown"] = str(md_path.resolve())

        pdf_lines = [
            f"RV Itinerary: {origin} -> {destination}",
            f"Days: {days}  |  Lang: {lang}  |  Mode: {'demo' if use_demo else 'live'}",
            f"Route: ~{r0.get('distance_km')} km / {r0.get('duration_hours')} h",
            "",
        ]
        for d in day_plans:
            pdf_lines.append(f"Day {d['day_index']}: {d.get('label')}")
            for a in (d.get("attractions") or [])[:3]:
                pdf_lines.append(f"  - Attraction: {a.get('name')}")
            for e in (d.get("events") or [])[:2]:
                pdf_lines.append(f"  - Event: {e.get('name')}")
            for c in (d.get("overnight") or [])[:1]:
                pdf_lines.append(f"  - Overnight: {c.get('name')}")
            pdf_lines.append("")
        pdf_lines.append("Full narrative (UTF-8): see itinerary.md next to this PDF.")
        for risk in risks:
            pdf_lines.append(f"Risk: {risk}")
        exports["pdf"] = write_text_pdf(
            export_root / "itinerary.pdf",
            "RV Trip Itinerary",
            "\n".join(pdf_lines),
        )

    pois = []
    for w in all_waypoints:
        role = "overnight" if w.get("kind") == "overnight" else "day_stop"
        pois.append(
            {
                "name": w["name"],
                "lat": w["lat"],
                "lng": w["lng"],
                "kind": w.get("kind"),
                "role": role,
                "category": w.get("kind") or "stop",
            }
        )

    map_payload = {
        "route": route_coords,
        "overview_coords": route_coords,  # back-compat
        "pois": pois,
        "avoid_polygons": [],
        "preferred_overnight": pois[0] if pois else None,
        "via_waypoints": [],
        "route_meta": {
            "distance_km": r0.get("distance_km"),
            "duration_hours": r0.get("duration_hours"),
            "summary": r0.get("summary"),
            "mode": r0.get("mode") or ("demo" if use_demo else "live"),
            "replanned": False,
        },
        "origin": {"place": origin, "lat": anchors[0]["lat"], "lng": anchors[0]["lng"]},
        "destination": {
            "place": destination,
            "lat": anchors[-1]["lat"],
            "lng": anchors[-1]["lng"],
        },
    }

    board.set_ok("synthesize", detail="完成" if lang == "zh" else "Done")
    task_board = board.snapshot()

    result = {
        "trip_id": trip_id,
        "status": "feasible",
        "language": lang,
        "origin": {"place": origin},
        "destination": {"place": destination},
        "days": days,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "traveler_profile": {
            "passport_identity": profile.get("passport_identity"),
            "nationality": profile.get("nationality"),
            "traveler_status": profile.get("traveler_status"),
            "is_local_resident": profile.get("is_local_resident"),
            "entry_date": profile.get("entry_date"),
            "trip_start_date": profile.get("trip_start_date") or start.isoformat(),
        },
        "route": r0,
        "day_plans": day_plans,
        "risks": risks,
        "narrative": narrative,
        "thinking": {
            "label": "思考过程" if lang == "zh" else "Thinking",
            "steps": thinking_steps,
        },
        "exports": exports,
        "map": map_payload,
        "mode": "demo" if use_demo else "live",
        "demo": bool(use_demo),
        "specialist_results": {
            k: {
                "status": v.get("status"),
                "title": v.get("title"),
                "specialist": v.get("specialist"),
                "answers_preview": list((v.get("answers") or {}).keys())[:12],
            }
            for k, v in spec_results.items()
        },
        "task_board": task_board,
    }
    try:
        from rv_tools.plan_log import plog_trip_summary

        plog_trip_summary(result)
    except Exception:  # noqa: BLE001
        pass
    return result


def _haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _local_demo_events(anchor: dict[str, Any], lang: str, day_date: str) -> list[dict[str, Any]]:
    place = str(anchor.get("place") or "")
    catalog = {
        "Toronto, ON": [
            {
                "name": "Toronto waterfront festival (seasonal)",
                "name_zh": "多伦多湖滨季节性节庆",
                "category": "festival",
                "overnight_impact": 0.45,
                "start_time": "14:00",
                "end_time": "16:30",
                "description": "Afternoon waterfront block — not an all-day hold.",
                "description_zh": "下午湖滨活动时段，非整日占用。",
            }
        ],
        "Kingston, ON": [
            {
                "name": "Kingston busker / harbour events",
                "name_zh": "金斯顿港湾街头表演季",
                "category": "festival",
                "overnight_impact": 0.35,
                "start_time": "15:00",
                "end_time": "17:00",
            }
        ],
        "Thousand Islands, ON": [
            {
                "name": "Thousand Islands cruise / harbour events",
                "name_zh": "千岛湖游船 / 港湾活动",
                "category": "cruise",
                "overnight_impact": 0.4,
                "start_time": "13:30",
                "end_time": "15:30",
                "dwell_min": 120,
                "description": "Scenic cruise slot ~2 hours.",
                "description_zh": "观光游船约 2 小时时段。",
                "fee": "船票约 CA$30–55（成人，航线而定）",
            },
            {
                "name": "Gananoque waterfront evening",
                "name_zh": "甘纳诺克水岸夜景活动",
                "category": "local",
                "overnight_impact": 0.3,
                "start_time": "19:00",
                "end_time": "20:30",
                "fee": "水岸散步免费；餐饮另计",
            },
        ],
        "Ottawa, ON": [
            {
                "name": "Parliament / ByWard seasonal events",
                "name_zh": "国会山 / 拜沃德季节活动",
                "category": "civic",
                "overnight_impact": 0.4,
                "start_time": "10:30",
                "end_time": "12:00",
            }
        ],
        "Montreal, QC": [
            {
                "name": "Old Port / festival corridor",
                "name_zh": "老港节庆走廊活动",
                "category": "festival",
                "overnight_impact": 0.55,
                "start_time": "14:00",
                "end_time": "16:00",
            },
            {
                "name": "Parade / street event window",
                "name_zh": "市区游行 / 街庆窗口",
                "category": "parade",
                "overnight_impact": 0.5,
                "start_time": "10:00",
                "end_time": "11:30",
            },
        ],
    }
    rows = catalog.get(place) or [
        {
            "name": f"Local events near {place}",
            "name_zh": f"{place} 附近当地活动",
            "category": "local",
            "overnight_impact": 0.3,
        }
    ]
    out = []
    for r in rows:
        name = r["name_zh"] if lang == "zh" and r.get("name_zh") else r["name"]
        out.append(
            {
                "name": name,
                "category": r.get("category"),
                "overnight_impact": r.get("overnight_impact"),
                "window_start": day_date,
                "window_end": day_date,
                "distance_km": 5.0,
                "provider": "corridor_demo",
                "lat": anchor.get("lat"),
                "lng": anchor.get("lng"),
            }
        )
    return out


def _weather_brief(wx: dict[str, Any], lang: str) -> dict[str, Any]:
    answers = wx.get("answers") or {}
    summary = answers.get("summary")
    if isinstance(summary, list) and summary:
        block = summary[0]
        highs = block.get("temp_max_c") or []
        lows = block.get("temp_min_c") or []
        return {
            "place": block.get("place"),
            "temp_max_c": highs[:3],
            "temp_min_c": lows[:3],
            "note": (
                f"最高约 {highs[0]}°C" if lang == "zh" and highs else (
                    f"High ~{highs[0]}°C" if highs else None
                )
            ),
        }
    return {"note": t("no_data", lang)}


def format_itinerary_text(
    *,
    origin: str,
    destination: str,
    days: int,
    day_plans: list[dict[str, Any]],
    route: dict[str, Any],
    risks: list[str],
    lang: str,
) -> str:
    lang = normalize_lang(lang)
    lines = [
        t("trip_title", lang, days=days, origin=origin, destination=destination),
        "",
    ]
    if route.get("distance_km") or route.get("duration_hours"):
        lines.append(
            t(
                "drive",
                lang,
                hours=route.get("duration_hours") or "?",
                km=route.get("distance_km") or "?",
            )
        )
        lines.append("")

    for d in day_plans:
        lines.append(t("day_header", lang, n=d["day_index"], label=d["label"]))
        drive = d.get("drive") or {}
        if drive.get("km"):
            lines.append(
                "  · "
                + t(
                    "drive",
                    lang,
                    hours=drive.get("hours") or "?",
                    km=drive.get("km") or "?",
                )
            )
        lines.append(f"  · {t('attractions', lang)}")
        attrs = d.get("attractions") or []
        if not attrs:
            lines.append(f"      {t('no_data', lang)}")
        for a in attrs[:4]:
            extra = f" ★{a['rating']}" if a.get("rating") else ""
            dwell = ""
            if a.get("dwell_note"):
                dwell = f" · {a['dwell_note']}"
            elif a.get("dwell_min"):
                dwell = (
                    f" · 逗留约 {round(float(a['dwell_min'])/60, 1)}h"
                    if lang == "zh"
                    else f" · dwell ~{round(float(a['dwell_min'])/60, 1)}h"
                )
            lines.append(f"      - {a.get('name')}{extra}{dwell}")
        lines.append(f"  · {t('events', lang)}")
        evs = d.get("events") or []
        if not evs:
            lines.append(f"      {t('no_data', lang)}")
        for e in evs[:3]:
            slot = ""
            if e.get("start_time") and e.get("end_time"):
                slot = f"{e['start_time']}–{e['end_time']}"
            elif e.get("dwell_note"):
                slot = str(e["dwell_note"])
            else:
                slot = f"{e.get('category') or 'event'}"
            lines.append(f"      - {e.get('name')} ({slot})")
        sched = d.get("schedule") or {}
        if sched.get("blocks"):
            lines.append(f"  · {t('schedule_title', lang)}")
            for b in sched["blocks"][:12]:
                dur = f" · {b['duration_min']}min" if b.get("duration_min") else ""
                lines.append(
                    f"      - {b.get('start')}–{b.get('end')} {b.get('label') or b.get('name') or ''}{dur}"
                )
        meals = d.get("meals") or {}
        lunch = meals.get("lunch") or []
        dinner = meals.get("dinner") or []
        if lunch or dinner:
            lines.append(f"  · {t('meals', lang)}")
            if lunch:
                names = "、".join(str(x.get("name")) for x in lunch[:3])
                lines.append(f"      - {t('lunch', lang)}: {names} (1–1.5h)")
            if dinner:
                names = "、".join(str(x.get("name")) for x in dinner[:3])
                lines.append(f"      - {t('dinner', lang)}: {names} (1–1.5h)")
        lines.append(f"  · {t('overnight', lang)}")
        for c in (d.get("overnight") or [])[:2]:
            lines.append(f"      - {c.get('name')} [{c.get('provider')}]")
        lines.append(f"  · {t('services', lang)}")
        for s in (d.get("services") or [])[:2]:
            types = ",".join(s.get("service_types") or [])
            lines.append(f"      - {s.get('name')} ({types})")
        wx = d.get("weather") or {}
        if wx.get("note"):
            lines.append(f"  · {t('weather', lang)}: {wx.get('note')}")
        lines.append("")

    lines.append(t("risks", lang))
    for r in risks:
        lines.append(f"  - {r}")
    return "\n".join(lines)
