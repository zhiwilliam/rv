"""Food cuisine preferences parsed from chat and used for meal ranking."""

from __future__ import annotations

import re
from typing import Any

_FOOD_CATALOG: list[dict[str, Any]] = [
    {
        "id": "japanese",
        "zh": ["日料", "日本料理", "日本菜", "寿司", "拉面", "刺身", "居酒屋"],
        "en": ["japanese", "sushi", "ramen", "izakaya", "sashimi"],
        "query_zh": "日料 寿司 日本料理",
        "query_en": "japanese sushi ramen",
        "name_needles": ("sushi", "ramen", "japanese", "日料", "寿司", "拉面", "居酒屋"),
    },
    {
        "id": "chinese",
        "zh": ["中餐", "中菜", "中国菜", "川菜", "粤菜", "火锅", "面条"],
        "en": ["chinese", "szechuan", "cantonese", "dim sum", "hotpot"],
        "query_zh": "中餐 中国菜 川菜 粤菜",
        "query_en": "chinese restaurant dim sum",
        "name_needles": ("chinese", "中餐", "中菜", "川菜", "粤菜", "火锅", "dim sum"),
    },
    {
        "id": "korean",
        "zh": ["韩料", "韩国料理", "韩餐", "烤肉"],
        "en": ["korean", "bbq korean", "kimchi"],
        "query_zh": "韩料 韩国烤肉",
        "query_en": "korean barbecue",
        "name_needles": ("korean", "韩", "kimchi"),
    },
    {
        "id": "italian",
        "zh": ["意餐", "意大利", "披萨", "意面"],
        "en": ["italian", "pizza", "pasta", "trattoria"],
        "query_zh": "意大利餐 披萨 意面",
        "query_en": "italian pizza pasta",
        "name_needles": ("italian", "pizza", "pasta", "意", "披萨"),
    },
    {
        "id": "french",
        "zh": ["法餐", "法国菜", "法式"],
        "en": ["french", "bistro", "brasserie"],
        "query_zh": "法餐 法国菜",
        "query_en": "french bistro",
        "name_needles": ("french", "bistro", "法餐", "法式"),
    },
    {
        "id": "thai",
        "zh": ["泰餐", "泰国菜", "泰式"],
        "en": ["thai", "pad thai"],
        "query_zh": "泰餐 泰国菜",
        "query_en": "thai restaurant",
        "name_needles": ("thai", "泰"),
    },
    {
        "id": "indian",
        "zh": ["印度菜", "印餐", "咖喱"],
        "en": ["indian", "curry", "tandoori"],
        "query_zh": "印度菜 咖喱",
        "query_en": "indian curry",
        "name_needles": ("indian", "curry", "印度", "咖喱"),
    },
    {
        "id": "mexican",
        "zh": ["墨西哥", "墨餐", "taco"],
        "en": ["mexican", "taco", "burrito"],
        "query_zh": "墨西哥餐 taco",
        "query_en": "mexican tacos",
        "name_needles": ("mexican", "taco", "墨西哥"),
    },
    {
        "id": "seafood",
        "zh": ["海鲜", "鱼鲜", "龙虾"],
        "en": ["seafood", "lobster", "oyster"],
        "query_zh": "海鲜餐厅",
        "query_en": "seafood restaurant",
        "name_needles": ("seafood", "lobster", "海鲜", "蚝"),
    },
    {
        "id": "vegetarian",
        "zh": ["素食", "斋", "蔬食", "vegan"],
        "en": ["vegetarian", "vegan", "plant-based"],
        "query_zh": "素食 蔬食餐厅",
        "query_en": "vegetarian vegan restaurant",
        "name_needles": ("vegetarian", "vegan", "素食", "蔬"),
    },
    {
        "id": "cafe",
        "zh": ["咖啡", "咖啡馆", "早午餐", "brunch"],
        "en": ["cafe", "coffee", "brunch"],
        "query_zh": "咖啡馆 brunch",
        "query_en": "cafe brunch coffee",
        "name_needles": ("cafe", "coffee", "brunch", "咖啡"),
    },
    {
        "id": "steak",
        "zh": ["牛排", "西餐", "烧烤"],
        "en": ["steak", "steakhouse", "grill", "bbq"],
        "query_zh": "牛排 西餐",
        "query_en": "steakhouse grill",
        "name_needles": ("steak", "grill", "bbq", "牛排", "西餐"),
    },
]


def food_intent(text: str) -> bool:
    raw = text or ""
    return bool(
        re.search(
            r"想吃|要吃|改吃|换成|吃点|美食|口味|菜系|餐饮|餐厅|午饭|晚饭|"
            r"lunch|dinner|cuisine|want\s+to\s+eat|prefer.*food|food\s+pref",
            raw,
            re.I,
        )
        or any(
            any(n in raw or n.lower() in raw.lower() for n in (cat["zh"] + cat["en"]))
            for cat in _FOOD_CATALOG
        )
    )


def parse_food_preferences(text: str) -> list[str]:
    """Extract cuisine ids from free text (may be empty)."""
    raw = (text or "").strip()
    if not raw:
        return []
    low = raw.lower()
    found: list[str] = []
    for cat in _FOOD_CATALOG:
        needles = list(cat["zh"]) + list(cat["en"])
        if any(n.lower() in low or n in raw for n in needles):
            if cat["id"] not in found:
                found.append(cat["id"])
    return found[:8]


def food_search_queries(prefs: list[str] | None, *, lang: str = "zh") -> list[str]:
    ids = list(prefs or [])
    out: list[str] = []
    for cat in _FOOD_CATALOG:
        if cat["id"] in ids:
            q = cat["query_zh"] if lang == "zh" else cat["query_en"]
            if q not in out:
                out.append(q)
    return out[:4]


def food_labels(prefs: list[str] | None, *, lang: str = "zh") -> list[str]:
    """Human-readable labels for summary."""
    ids = list(prefs or [])
    labels: list[str] = []
    for cat in _FOOD_CATALOG:
        if cat["id"] in ids:
            labels.append(cat["zh"][0] if lang == "zh" else cat["id"])
    for iid in ids:
        if not any(c["id"] == iid for c in _FOOD_CATALOG):
            labels.append(iid)
    return labels


def score_meal_for_food(
    item: dict[str, Any],
    prefs: list[str] | None,
) -> float:
    if not prefs:
        return float(item.get("rating") or 0) * 0.2
    blob = " ".join(
        [
            str(item.get("name") or ""),
            str(item.get("description") or ""),
            str(item.get("category") or ""),
            " ".join(str(t) for t in (item.get("types") or [])),
            str(item.get("cuisine") or ""),
        ]
    ).lower()
    score = 0.0
    for cat in _FOOD_CATALOG:
        if cat["id"] not in prefs:
            continue
        if any(n.lower() in blob for n in cat["name_needles"]):
            score += 4.0
        else:
            score += 0.1
    score += float(item.get("rating") or 0) * 0.25
    return round(score, 3)
