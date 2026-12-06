"""Traveler interests → corridor POI search queries, ranking, auto-select."""

from __future__ import annotations

import re
from typing import Any

# Canonical interest id → (zh labels, en labels, search needles, place-type hints)
_INTEREST_CATALOG: list[dict[str, Any]] = [
    {
        "id": "museum",
        "zh": ["博物馆", "历史", "文化", "文物"],
        "en": ["museum", "history", "heritage", "culture"],
        "query_zh": "博物馆 历史景点",
        "query_en": "museums historic sites",
        "types": ["museum", "tourist_attraction"],
        "name_needles": ("museum", "博物馆", "fort", "堡", "heritage", "historic", "历史"),
    },
    {
        "id": "park",
        "zh": ["公园", "绿地", "城市公园", "国家公园"],
        "en": ["park", "parks", "green space", "national park"],
        "query_zh": "公园 城市公园 国家公园 绿地",
        "query_en": "parks city parks national parks green space",
        "types": ["park", "national_park"],
        "name_needles": ("park", "公园", "national park", "conservation", "绿地"),
    },
    {
        "id": "nature",
        "zh": ["自然", "徒步", "户外", "风景", "山", "沙滩", "海滩", "步道"],
        "en": ["nature", "hiking", "outdoors", "trail", "scenic", "beach", "beaches"],
        "query_zh": "自然风光 沙滩 步道 徒步 观景点",
        "query_en": "nature beaches hiking trails scenic lookouts",
        "types": ["national_park", "hiking_area", "beach", "park"],
        "name_needles": (
            "trail",
            "步道",
            "beach",
            "沙滩",
            "海滩",
            "falls",
            "瀑布",
            "lookout",
            "nature",
            "forest",
            "conservation",
            "park",
            "公园",
        ),
    },
    {
        "id": "water",
        "zh": ["游船", "湖泊", "水上", "邮轮", "海", "河", "沙滩", "海滩"],
        "en": ["boat", "cruise", "lake", "waterfront", "sailing", "ferry", "beach"],
        "query_zh": "沙滩 海滩 湖岸 游船 码头",
        "query_en": "beaches lakeshore boat cruise marina waterfront",
        "types": ["beach", "marina", "tourist_attraction"],
        "name_needles": (
            "cruise",
            "boat",
            "游船",
            "岛",
            "island",
            "marina",
            "waterfront",
            "湖",
            "beach",
            "沙滩",
            "海滩",
        ),
    },
    {
        "id": "food",
        "zh": ["美食", "吃", "餐饮", "小吃", "米其林"],
        "en": ["food", "culinary", "restaurant", "dining", "gourmet"],
        "query_zh": "特色美食 网红餐厅",
        "query_en": "famous restaurants local food",
        "types": ["restaurant", "food"],
        "name_needles": ("restaurant", "cafe", "餐厅", "美食", "market", "market"),
    },
    {
        "id": "family",
        "zh": ["亲子", "儿童", "家庭", "动物园", "小朋友"],
        "en": ["family", "kids", "children", "zoo", "aquarium"],
        "query_zh": "亲子景点 动物园 水族馆",
        "query_en": "family kids zoo aquarium attractions",
        "types": ["zoo", "aquarium", "amusement_park"],
        "name_needles": ("zoo", "aquarium", "kids", "family", "儿童", "亲子", "science"),
    },
    {
        "id": "art",
        "zh": ["艺术", "美术", "画廊", "展览"],
        "en": ["art", "gallery", "exhibition", "sculpture"],
        "query_zh": "美术馆 艺术画廊",
        "query_en": "art galleries museums",
        "types": ["art_gallery", "museum"],
        "name_needles": ("gallery", "art", "美术", "艺术", "atelier"),
    },
    {
        "id": "photo",
        "zh": ["摄影", "拍照", "打卡", "网红"],
        "en": ["photo", "photography", "instagram", "viewpoint"],
        "query_zh": "拍照打卡 观景台 网红景点",
        "query_en": "scenic viewpoints photography spots",
        "types": ["tourist_attraction", "park"],
        "name_needles": ("lookout", "viewpoint", "tower", "塔", "bridge", "桥", "crystal", "photo"),
    },
    {
        "id": "shopping",
        "zh": ["购物", "市集", "outlet", "商场"],
        "en": ["shopping", "market", "mall", "boutique"],
        "query_zh": "购物 市集 特色商店",
        "query_en": "markets shopping districts",
        "types": ["shopping_mall", "market"],
        "name_needles": ("market", "mall", "distillery", "市集", "购物", "shop"),
    },
    {
        "id": "architecture",
        "zh": ["建筑", "城堡", "教堂", "古建"],
        "en": ["architecture", "castle", "church", "cathedral", "palace"],
        "query_zh": "古堡 教堂 地标建筑",
        "query_en": "castles churches landmark architecture",
        "types": ["church", "tourist_attraction"],
        "name_needles": ("castle", "church", "cathedral", "basilica", "堡", "教堂", "loma", "palace"),
    },
]


def interest_intent(text: str) -> bool:
    """True when the user is stating/changing trip hobbies (not just planning a route)."""
    raw = text or ""
    if re.search(
        r"爱好|兴趣|hobby|hobbies|interested\s+in|"
        r"改成?爱好|换成?爱好|更新爱好|清空爱好|"
        r"更想(去|玩|看)|这次想(去|玩|看)|只要.*(博物馆|自然|徒步|公园|沙滩|步道|游船|亲子|摄影)",
        raw,
        re.I,
    ):
        return True
    if re.search(
        r"(喜欢|爱去|想去|想看|想玩|prefer|into)\s*.{0,24}"
        r"(博物馆|自然|徒步|公园|沙滩|海滩|步道|游船|美食|亲子|艺术|摄影|购物|古建|"
        r"museum|hiking|park|beach|trail|cruise|food|family|photo|shopping|castle)",
        raw,
        re.I,
    ):
        return True
    return False


def parse_interests(text: str) -> list[str]:
    """Map free-text hobbies to canonical interest ids (may be empty)."""
    raw = (text or "").strip()
    if not raw:
        return []
    if re.search(r"清空爱好|清除爱好|不要爱好|clear\s+interests|no\s+hobbies", raw, re.I):
        return []
    low = raw.lower()
    found: list[str] = []
    for cat in _INTEREST_CATALOG:
        needles = list(cat["zh"]) + list(cat["en"])
        if any(n.lower() in low or n in raw for n in needles):
            if cat["id"] not in found:
                found.append(cat["id"])
    # Comma /顿号 split leftover tokens — keep free tags if nothing matched
    if not found:
        parts = re.split(r"[,，、;/|]+", raw)
        for p in parts:
            p = p.strip()
            if 1 < len(p) <= 20:
                # store as freeform slug
                slug = re.sub(r"\s+", "_", p.lower())[:24]
                if slug and slug not in found:
                    found.append(slug)
    return found[:8]


def interest_labels(interests: list[str] | None, *, lang: str = "zh") -> list[str]:
    """Human-readable hobby labels for UI / summary."""
    ids = list(interests or [])
    by_id = {c["id"]: c for c in _INTEREST_CATALOG}
    labels: list[str] = []
    for iid in ids:
        cat = by_id.get(iid)
        if cat:
            labels.append(cat["zh"][0] if lang == "zh" else cat["en"][0])
        else:
            labels.append(iid.replace("_", " "))
    return labels


def interest_catalog_options(*, lang: str = "zh") -> list[dict[str, str]]:
    """Chip options for editable hobby UI."""
    out: list[dict[str, str]] = []
    for cat in _INTEREST_CATALOG:
        out.append(
            {
                "id": cat["id"],
                "label": cat["zh"][0] if lang == "zh" else cat["en"][0],
            }
        )
    return out


def interest_search_queries(interests: list[str] | None, *, lang: str = "zh") -> list[str]:
    """Build Places text queries from interests (outdoor corridor POIs first)."""
    ids = list(interests or [])
    # Prefer parks / beaches / trails when present — these matter most along a drive.
    priority = (
        "park",
        "nature",
        "water",
        "photo",
        "museum",
        "family",
        "art",
        "architecture",
        "shopping",
        "food",
    )
    ordered_ids = [i for i in priority if i in ids] + [i for i in ids if i not in priority]
    out: list[str] = []
    by_id = {c["id"]: c for c in _INTEREST_CATALOG}
    for iid in ordered_ids:
        cat = by_id.get(iid)
        if not cat:
            continue
        q = cat["query_zh"] if lang == "zh" else cat["query_en"]
        if q not in out:
            out.append(q)
    known = {c["id"] for c in _INTEREST_CATALOG}
    for iid in ordered_ids:
        if iid not in known:
            label = iid.replace("_", " ")
            out.append(f"{label} 景点" if lang == "zh" else f"{label} attractions")
    if not out:
        # Default along-route set when profile has no hobbies yet
        out.append(
            "公园 沙滩 步道 观景点"
            if lang == "zh"
            else "parks beaches hiking trails scenic lookouts"
        )
    return out[:5]


def interest_place_types(interests: list[str] | None) -> list[str]:
    """Google Places includedTypes for Nearby Search along the route."""
    ids = set(interests or [])
    types: list[str] = []
    for cat in _INTEREST_CATALOG:
        if cat["id"] not in ids and ids:
            continue
        if not ids and cat["id"] not in ("park", "nature", "water"):
            continue
        for t in cat.get("types") or []:
            if t not in types:
                types.append(t)
    if not types:
        types = ["park", "tourist_attraction"]
    return types[:5]


def score_attraction_for_interests(
    item: dict[str, Any],
    interests: list[str] | None,
) -> float:
    """Higher = better match to traveler hobbies."""
    ids = set(interests or [])
    if not ids:
        # Mild prior: rating / known landmarks
        rating = float(item.get("rating") or 0)
        return rating * 0.2

    blob = " ".join(
        [
            str(item.get("name") or ""),
            str(item.get("name_zh") or ""),
            str(item.get("description") or ""),
            str(item.get("description_zh") or ""),
            str(item.get("category") or ""),
            " ".join(str(t) for t in (item.get("types") or [])),
        ]
    ).lower()

    score = 0.0
    for cat in _INTEREST_CATALOG:
        if cat["id"] not in ids:
            continue
        hit = False
        for n in cat["name_needles"]:
            if n.lower() in blob:
                score += 3.0
                hit = True
                break
        for t in cat.get("types") or []:
            if t.lower() in blob:
                score += 2.0
                hit = True
        if not hit:
            # soft miss — still slight boost so interest-driven sorts prefer related categories
            score += 0.15
    # Freeform interest tokens
    known = {c["id"] for c in _INTEREST_CATALOG}
    for iid in ids:
        if iid in known:
            continue
        token = iid.replace("_", " ").lower()
        if token and token in blob:
            score += 2.5
    rating = float(item.get("rating") or 0)
    score += rating * 0.25
    return round(score, 3)


def rank_attractions_by_interests(
    items: list[dict[str, Any]] | None,
    interests: list[str] | None,
) -> list[dict[str, Any]]:
    rows = [dict(x) for x in (items or [])]
    for r in rows:
        r["interest_score"] = score_attraction_for_interests(r, interests)
    rows.sort(
        key=lambda x: (
            -float(x.get("interest_score") or 0),
            -float(x.get("rating") or 0),
            str(x.get("name") or ""),
        )
    )
    return rows


def auto_select_attractions(
    items: list[dict[str, Any]] | None,
    interests: list[str] | None,
    *,
    max_select: int = 3,
    min_score: float = 1.5,
) -> list[dict[str, Any]]:
    """Rank by hobbies and auto-check top recommendations.

    Does not uncheck items already explicitly selected=True unless they were
    never user-touched (we only set selected on recommended ones; leave others False).
    """
    ranked = rank_attractions_by_interests(items, interests)
    selected = 0
    for r in ranked:
        already = bool(r.get("selected"))
        score = float(r.get("interest_score") or 0)
        if already:
            r["recommended"] = True
            selected += 1
            continue
        if selected < max_select and score >= min_score:
            r["selected"] = True
            r["recommended"] = True
            r["recommend_reason"] = "interest_match"
            selected += 1
        else:
            r.setdefault("selected", False)
            r["recommended"] = False
    # If nothing met min_score, still suggest the top 1–2 by score/rating
    if selected == 0 and ranked:
        for r in ranked[: min(2, max_select)]:
            r["selected"] = True
            r["recommended"] = True
            r["recommend_reason"] = "top_ranked"
    return ranked


def sample_points_on_corridor(
    coords: list[list[float]] | list[tuple[float, float]] | None,
    origin: dict[str, Any] | None,
    destination: dict[str, Any] | None,
    *,
    max_samples: int = 4,
) -> list[tuple[float, float]]:
    """Evenly sample lat/lng along the route segment for this day."""
    from rv_tools.drive_legs import progress_on_polyline

    if not coords or len(coords) < 2:
        # Fall back to linear interpolation origin→destination
        if (
            origin
            and destination
            and origin.get("lat") is not None
            and destination.get("lat") is not None
        ):
            pts: list[tuple[float, float]] = []
            for i in range(1, max_samples + 1):
                t = i / (max_samples + 1)
                pts.append(
                    (
                        float(origin["lat"]) + (float(destination["lat"]) - float(origin["lat"])) * t,
                        float(origin["lng"]) + (float(destination["lng"]) - float(origin["lng"])) * t,
                    )
                )
            return pts
        return []

    o_prog = 0.0
    d_prog = 1.0
    if origin and origin.get("lat") is not None:
        o_prog = progress_on_polyline(float(origin["lat"]), float(origin["lng"]), coords)
    if destination and destination.get("lat") is not None:
        d_prog = progress_on_polyline(
            float(destination["lat"]), float(destination["lng"]), coords
        )
    if d_prog < o_prog:
        o_prog, d_prog = d_prog, o_prog
    span = max(d_prog - o_prog, 1e-6)
    pts = []
    for i in range(1, max_samples + 1):
        target = o_prog + span * (i / (max_samples + 1))
        # nearest polyline vertex by progress
        best = None
        best_d = 1e9
        n = len(coords) - 1
        for j, c in enumerate(coords):
            p = j / max(n, 1)
            d = abs(p - target)
            if d < best_d:
                best_d = d
                best = (float(c[0]), float(c[1]))
        if best:
            pts.append(best)
    # Dedup near-identical
    cleaned: list[tuple[float, float]] = []
    for p in pts:
        if cleaned and abs(p[0] - cleaned[-1][0]) < 1e-3 and abs(p[1] - cleaned[-1][1]) < 1e-3:
            continue
        cleaned.append(p)
    return cleaned
