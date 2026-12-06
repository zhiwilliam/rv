"""Research and normalize visit costs for itinerary decisions.

Covers museum admission, restaurant spend level, cruise tickets, and RV camp fees.
Uses Places priceLevel, review snippets, official websites, and lightweight web search.
"""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import quote_plus

import httpx

# Google Places New API enums (+ legacy 0–4 ints)
_PRICE_LEVEL_MAP: dict[str, int] = {
    "PRICE_LEVEL_FREE": 0,
    "FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
    "VERY_EXPENSIVE": 4,
}

_MONEY_RE = re.compile(
    r"(?:"
    r"(?:CA\$|C\$|CAD\s*\$?|US\$|USD\s*\$?|\$)\s*(\d{1,4}(?:[.,]\d{2})?)"
    r"|"
    r"(\d{1,4}(?:[.,]\d{2})?)\s*(?:CAD|USD|dollars?)"
    r")",
    re.I,
)
_RANGE_RE = re.compile(
    r"(?:CA\$|C\$|CAD\s*\$?|\$)\s*(\d{1,4})\s*[-–—至到~/]+\s*(?:CA\$|C\$|\$)?\s*(\d{1,4})",
    re.I,
)
_FEE_KEYWORDS = re.compile(
    r"(admission|ticket|tickets|adult|fee|fees|price|prices|rate|rates|"
    r"from\s*\$|starting\s*at|per\s*night|nightly|campsite|"
    r"门票|票价|成人|费用|人均|营地|每晚|船票)",
    re.I,
)

# Soft catalog for common eastern-Canada corridor stops (approx. public list prices).
# Used when live search is off/fails so users still see decision-grade numbers.
_KNOWN_FEES: dict[str, dict[str, str]] = {
    "cn tower": {
        "zh": "观景约 CA$43 起（定时票；含 EdgeWalk 另计）",
        "en": "Observation from ~CA$43 (timed; EdgeWalk extra)",
    },
    "royal ontario museum": {
        "zh": "成人约 CA$26（特展另计）",
        "en": "Adult ~CA$26 (special exhibits extra)",
    },
    "rom": {
        "zh": "成人约 CA$26（特展另计）",
        "en": "Adult ~CA$26 (special exhibits extra)",
    },
    "fort henry": {
        "zh": "成人约 CA$20（季节性）",
        "en": "Adult ~CA$20 (seasonal)",
    },
    "gananoque boat": {
        "zh": "观光船票约 CA$30–55（航线/时长而定）",
        "en": "Scenic cruise ~CA$30–55 (by route/length)",
    },
    "1000 islands cruise": {
        "zh": "千岛湖船票约 CA$30–55（成人，航线而定）",
        "en": "1000 Islands cruise ~CA$30–55 adult (by route)",
    },
    "thousand islands cruise": {
        "zh": "千岛湖船票约 CA$30–55（成人，航线而定）",
        "en": "Thousand Islands cruise ~CA$30–55 adult (by route)",
    },
    "kingston 1000 islands": {
        "zh": "金斯顿千岛湖船票约 CA$32–48（成人）",
        "en": "Kingston 1000 Islands cruise ~CA$32–48 adult",
    },
    "boldt castle": {
        "zh": "游船+城堡套票常见约 CA$40–60+",
        "en": "Cruise+Boldt Castle packages often ~CA$40–60+",
    },
    "canadian museum of history": {
        "zh": "成人约 CA$24",
        "en": "Adult ~CA$24",
    },
    "notre-dame basilica": {
        "zh": "参观约 CA$16（弥撒时段可能免费）",
        "en": "Visit ~CA$16 (mass times may be free)",
    },
    "rideau acres": {
        "zh": "RV 营地约 CA$45–75 / 晚（水电档位而定）",
        "en": "RV site ~CA$45–75 / night (by hookups)",
    },
}


def price_level_to_int(level: Any) -> int | None:
    if level is None or level == "":
        return None
    if isinstance(level, (int, float)):
        return max(0, min(4, int(level)))
    s = str(level).strip().upper().replace(" ", "_")
    if s in _PRICE_LEVEL_MAP:
        return _PRICE_LEVEL_MAP[s]
    # Bare digits in string
    if s.isdigit():
        return max(0, min(4, int(s)))
    # PRICE_LEVEL_UNSPECIFIED etc.
    return None


def format_price_level(level: Any, *, lang: str = "zh", kind: str = "attraction") -> str | None:
    """Map Places priceLevel to a human spend hint."""
    n = price_level_to_int(level)
    if n is None:
        return None
    mealish = kind in ("lunch", "dinner", "restaurant", "meal")
    if lang == "zh":
        if n == 0:
            return "免费 / 无消费档"
        if mealish:
            labels = {
                1: "消费偏低（约 $ / 人均偏平价）",
                2: "中等消费（约 $$ / 人均适中）",
                3: "偏贵（约 $$$）",
                4: "高档（约 $$$$）",
            }
        else:
            labels = {
                1: "费用偏低",
                2: "中等费用",
                3: "偏贵",
                4: "高价",
            }
        return labels.get(n, "费用不详")
    if n == 0:
        return "Free / no charge band"
    if mealish:
        labels = {
            1: "Inexpensive (~$)",
            2: "Moderate (~~$$)",
            3: "Expensive ($$$)",
            4: "Very expensive ($$$$)",
        }
    else:
        labels = {1: "Low cost", 2: "Moderate", 3: "Expensive", 4: "Very expensive"}
    return labels.get(n)


def format_fee_fields(raw: dict[str, Any], *, lang: str = "zh", kind: str = "attraction") -> str | None:
    """Normalize fee/price/cost/admission/price_level into one display string."""
    for key in ("fee", "price", "cost", "admission", "price_text", "ticket_price"):
        val = raw.get(key)
        if val is None or val == "":
            continue
        if isinstance(val, (int, float)):
            return f"约 CA${val:g}" if lang == "zh" else f"~CA${val:g}"
        text = str(val).strip()
        if text and text.lower() not in ("unknown", "n/a", "none", "null"):
            # Skip useless placeholders that invite research
            low = text.lower()
            if any(
                p in low
                for p in (
                    "视档位",
                    "varies",
                    "另计",
                    "extra",
                    "check",
                    "tbd",
                    "see website",
                )
            ) and not _MONEY_RE.search(text):
                continue
            return text
    level_txt = format_price_level(
        raw.get("price_level") or raw.get("priceLevel"), lang=lang, kind=kind
    )
    if level_txt:
        return level_txt
    return None


def _known_fee_for_name(name: str | None, lang: str) -> str | None:
    if not name:
        return None
    low = name.lower()
    for key, pair in _KNOWN_FEES.items():
        if key in low:
            return pair.get("zh" if lang == "zh" else "en") or pair.get("en")
    return None


def _extract_money_phrases(text: str, *, limit: int = 3) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    for m in _RANGE_RE.finditer(text):
        a, b = m.group(1), m.group(2)
        phrase = f"CA${a}–{b}"
        if phrase not in found:
            found.append(phrase)
        if len(found) >= limit:
            return found
    for m in _MONEY_RE.finditer(text):
        amt = m.group(1) or m.group(2)
        if not amt:
            continue
        # Prefer currency as written nearby
        start = max(0, m.start() - 4)
        chunk = text[start : m.end() + 2]
        if "CA" in chunk.upper() or "C$" in chunk:
            phrase = f"CA${amt.replace(',', '')}"
        else:
            phrase = f"${amt.replace(',', '')}"
        if phrase not in found:
            found.append(phrase)
        if len(found) >= limit:
            break
    return found


def _fee_from_reviews(item: dict[str, Any], *, lang: str) -> str | None:
    snippets = item.get("review_snippets") or []
    blob = " ".join(str(s) for s in snippets[:8])
    if not blob or not _FEE_KEYWORDS.search(blob):
        # Still try money patterns
        pass
    amounts = _extract_money_phrases(blob)
    if not amounts:
        return None
    joined = "、".join(amounts[:3])
    return (
        f"游客提及约 {joined}（评价摘录，请以官网为准）"
        if lang == "zh"
        else f"Reviews mention ~{joined} (verify on official site)"
    )


def _category_query(name: str, kind: str, category: str | None, lang: str) -> str:
    cat = (category or "").lower()
    k = (kind or "").lower()
    if k in ("lunch", "dinner") or "restaurant" in cat or "food" in cat:
        tip = "menu prices average cost per person CAD" if lang == "en" else "人均消费 价格 菜单"
    elif k == "overnight" or any(x in cat for x in ("camp", "rv", "park")):
        tip = "RV campsite nightly rate fee CAD" if lang == "en" else "RV营地 每晚 费用 水电"
    elif any(x in cat for x in ("cruise", "boat", "ferry")) or "cruise" in name.lower() or "boat" in name.lower():
        tip = "cruise ticket price adult CAD" if lang == "en" else "游船 船票 成人票价"
    elif any(x in cat for x in ("museum", "historic", "gallery", "castle", "fort")):
        tip = "admission ticket adult price CAD" if lang == "en" else "门票 成人 票价"
    elif k == "event":
        tip = "ticket price CAD" if lang == "en" else "门票 票价"
    else:
        tip = "admission ticket fee price CAD" if lang == "en" else "门票 费用 价格"
    return f"{name} {tip}"


def _search_ddg_snippets(query: str, *, timeout: float = 8.0) -> list[str]:
    """Lightweight DuckDuckGo HTML search; returns snippet-like strings."""
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(url, headers=headers)
            if r.status_code >= 400:
                return []
            html = r.text
    except Exception:  # noqa: BLE001
        return []
    # result snippets
    snippets: list[str] = []
    for m in re.finditer(
        r'class="result__snippet"[^>]*>(.*?)</(?:a|td|div)>',
        html,
        re.I | re.S,
    ):
        raw = re.sub(r"<[^>]+>", " ", m.group(1))
        raw = re.sub(r"\s+", " ", raw).strip()
        if raw:
            snippets.append(raw)
        if len(snippets) >= 6:
            break
    if not snippets:
        # fallback: any money-bearing lines
        for m in re.finditer(r">([^<]{20,220})<", html):
            t = re.sub(r"\s+", " ", m.group(1)).strip()
            if _MONEY_RE.search(t) and _FEE_KEYWORDS.search(t):
                snippets.append(t)
            if len(snippets) >= 6:
                break
    return snippets


def _fetch_website_fee_text(url: str, *, timeout: float = 8.0) -> str | None:
    if not url or not str(url).startswith("http"):
        return None
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; RVTripPlanner/1.0)",
        "Accept": "text/html,application/xhtml+xml",
    }
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(url, headers=headers)
            if r.status_code >= 400:
                return None
            text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", r.text)
            text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text)
    except Exception:  # noqa: BLE001
        return None
    # Prefer sentences with fee keywords + money
    chunks: list[str] = []
    for sent in re.split(r"(?<=[。.!?;])\s+", text):
        if _FEE_KEYWORDS.search(sent) and _MONEY_RE.search(sent):
            chunks.append(sent.strip()[:240])
        if len(chunks) >= 4:
            break
    if not chunks:
        amounts = _extract_money_phrases(text[:8000])
        if amounts:
            return " / ".join(amounts[:3])
        return None
    return " ".join(chunks)[:400]


def research_item_fee(
    item: dict[str, Any],
    *,
    kind: str,
    lang: str = "zh",
    allow_web: bool = True,
) -> dict[str, Any]:
    """Fill fee/price on a copy of item when missing actionable pricing."""
    out = dict(item)
    existing = format_fee_fields(out, lang=lang, kind=kind)
    if existing and _MONEY_RE.search(existing):
        out["fee"] = existing
        out.setdefault("price", existing)
        out.setdefault("fee_source", out.get("fee_source") or "provided")
        return out
    if existing and kind in ("lunch", "dinner") and ("$" in existing or "消费" in existing or "Inexpensive" in existing or "Moderate" in existing):
        out["fee"] = existing
        out.setdefault("fee_source", "price_level")
        return out

    name = str(out.get("name") or "")
    category = str(out.get("category") or "")

    # 1) Places price level
    level_txt = format_price_level(
        out.get("price_level") or out.get("priceLevel"), lang=lang, kind=kind
    )
    # 2) Review snippets
    review_fee = _fee_from_reviews(out, lang=lang)
    # 3) Known catalog
    known = _known_fee_for_name(name, lang)
    # 4) Website
    web_fee = None
    web_raw = None
    if allow_web and out.get("website"):
        web_raw = _fetch_website_fee_text(str(out["website"]))
        if web_raw:
            amounts = _extract_money_phrases(web_raw)
            if amounts:
                web_fee = (
                    f"官网约 { '、'.join(amounts[:3]) }"
                    if lang == "zh"
                    else f"Official site ~{' / '.join(amounts[:3])}"
                )
            elif _FEE_KEYWORDS.search(web_raw):
                web_fee = web_raw[:160]
    # 5) DuckDuckGo
    search_fee = None
    if allow_web and not web_fee and not (existing and _MONEY_RE.search(str(existing or ""))):
        q = _category_query(name, kind, category, lang)
        snippets = _search_ddg_snippets(q)
        blob = " | ".join(snippets)
        amounts = _extract_money_phrases(blob)
        if amounts:
            search_fee = (
                f"检索约 { '、'.join(amounts[:3]) }（请核对官网）"
                if lang == "zh"
                else f"Search ~{' / '.join(amounts[:3])} (verify official)"
            )
        time.sleep(0.15)  # be polite across batch calls

    # Prefer concrete money over vague level
    chosen = None
    source = None
    for candidate, src in (
        (web_fee, "website"),
        (search_fee, "web_search"),
        (review_fee, "reviews"),
        (known, "catalog"),
        (level_txt, "price_level"),
        (existing, "provided"),
    ):
        if candidate:
            chosen = candidate
            source = src
            break

    if not chosen:
        # Kind-specific soft prompt so UI never looks empty for cost-sensitive picks
        if kind in ("lunch", "dinner"):
            chosen = "消费水平待确认（建议打开菜单/官网）" if lang == "zh" else "Spend level TBD — check menu"
            source = "placeholder"
        elif kind == "overnight":
            chosen = "营地费待确认（常见 CA$40–80/晚）" if lang == "zh" else "Camp fee TBD (often CA$40–80/night)"
            source = "placeholder"
        elif any(x in category.lower() for x in ("cruise", "boat")) or "cruise" in name.lower():
            chosen = "船票待确认（常见 CA$30–55）" if lang == "zh" else "Cruise ticket TBD (often CA$30–55)"
            source = "placeholder"
        else:
            chosen = "门票/费用待确认" if lang == "zh" else "Admission/fee TBD"
            source = "placeholder"

    out["fee"] = chosen
    if _MONEY_RE.search(chosen) or source in ("website", "web_search", "catalog", "reviews"):
        out["price"] = chosen
    if level_txt and source != "price_level":
        out["price_level_label"] = level_txt
    out["fee_source"] = source
    if web_raw and source == "website":
        out["fee_evidence"] = web_raw[:280]
    return out


def enrich_items_with_fees(
    items: list[dict[str, Any]] | None,
    *,
    kind: str,
    lang: str = "zh",
    allow_web: bool = True,
    max_web: int = 6,
) -> list[dict[str, Any]]:
    """Enrich a list of itinerary items with fee fields."""
    if not items:
        return []
    out: list[dict[str, Any]] = []
    web_used = 0
    for it in items:
        use_web = allow_web and web_used < max_web
        enriched = research_item_fee(it, kind=kind, lang=lang, allow_web=use_web)
        if enriched.get("fee_source") in ("website", "web_search"):
            web_used += 1
        out.append(enriched)
    return out


def enrich_day_plan_fees(
    day: dict[str, Any],
    *,
    lang: str = "zh",
    allow_web: bool = True,
) -> dict[str, Any]:
    """Enrich one day_plan's attractions / meals / overnight / events with fees."""
    d = dict(day)
    d["attractions"] = enrich_items_with_fees(
        d.get("attractions"), kind="attraction", lang=lang, allow_web=allow_web, max_web=5
    )
    d["events"] = enrich_items_with_fees(
        d.get("events"), kind="event", lang=lang, allow_web=allow_web, max_web=3
    )
    meals = dict(d.get("meals") or {})
    meals["lunch"] = enrich_items_with_fees(
        meals.get("lunch"), kind="lunch", lang=lang, allow_web=allow_web, max_web=3
    )
    meals["dinner"] = enrich_items_with_fees(
        meals.get("dinner"), kind="dinner", lang=lang, allow_web=allow_web, max_web=3
    )
    d["meals"] = meals
    d["overnight"] = enrich_items_with_fees(
        d.get("overnight"), kind="overnight", lang=lang, allow_web=allow_web, max_web=3
    )
    return d
