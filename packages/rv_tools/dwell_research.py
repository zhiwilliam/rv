"""Research typical visit / dwell duration via web search snippets.

Example queries: "Casa Loma how long to visit", "卡萨罗马 游览需要多长时间".
Falls back to review text and category heuristics in dwell.apply_dwell_fields.
"""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import quote_plus

import httpx

from rv_tools.dwell import apply_dwell_fields, dwell_from_reviews

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

_DURATION_RE = re.compile(
    r"(?P<prefix>(?:at\s+least|最少|至少|allow|plan(?:\s+for)?|budget|recommend(?:ed)?|"
    r"建议|需要|大约|大概|约|typically|average|around|about|roughly)\s+)?"
    r"(?P<a>\d+(?:\.\d+)?)\s*(?:-|–|—|to|到|至|~|～)?\s*(?P<b>\d+(?:\.\d+)?)?\s*"
    r"(?P<plus>\+\s*)?"
    r"(?P<unit>hours?|hrs?|h|小时|個小時|个小时|mins?|minutes?|分钟|分鐘)"
    r"(?:\s*(?P<more>or\s+more|以上|起|\+))?",
    re.I,
)

# Soft priors when search is offline (minutes) — lean toward thorough first visit
_KNOWN_DWELL_MIN: dict[str, int] = {
    "casa loma": 105,
    "卡萨罗马": 105,
    "cn tower": 75,
    "cn塔": 75,
    "royal ontario museum": 240,
    "rom": 240,
    "皇家安大略": 240,
    "fort henry": 100,
    "亨利堡": 100,
    "distillery district": 90,
    "蒸馏厂": 90,
    "parliament hill": 75,
    "国会山": 75,
    "byward market": 75,
    "canadian museum of history": 180,
    "notre-dame": 60,
    "basilique": 60,
    "gananoque boat": 120,
    "1000 islands cruise": 120,
    "kingston 1000 islands": 90,
}


def _known_dwell_for_name(name: str | None) -> int | None:
    if not name:
        return None
    low = name.lower()
    for key, mins in _KNOWN_DWELL_MIN.items():
        if key in low or key in name:
            return mins
    return None


def _minutes_from_match(
    a: str,
    b: str | None,
    unit: str,
    *,
    prefer_high: bool = False,
    plus: bool = False,
) -> int | None:
    try:
        x = float(a)
        y = float(b) if b else x
    except (TypeError, ValueError):
        return None
    if prefer_high or plus:
        pick = max(x, y)
        if plus and b is None:
            # "4+ hours" / "4 hours or more" → treat as at least that long
            pick = x
    else:
        pick = (x + y) / 2.0
    u = (unit or "h").lower()
    if u.startswith("min") or u in ("分钟", "分鐘", "m"):
        mins = int(round(pick))
    else:
        mins = int(round(pick * 60))
    if 20 <= mins <= 8 * 60:
        return mins
    return None


def dwell_from_text_blob(text: str) -> int | None:
    """Extract a typical visit duration in minutes from search/review text.

    Prefers thorough-visit signals (at least / allow / 3–4h high end) over
    highlight-rush anecdotes, and ignores short guided-tour lengths when
    longer visit guidance is present.
    """
    if not text:
        return None
    floors: list[int] = []
    typical: list[int] = []
    for m in _DURATION_RE.finditer(text):
        prefix = (m.group("prefix") or "").lower()
        plus = bool(m.group("plus")) or bool(m.group("more"))
        prefer_high = plus or any(
            k in prefix
            for k in (
                "at least",
                "至少",
                "最少",
                "allow",
                "plan",
                "budget",
                "recommend",
                "建议",
            )
        )
        mins = _minutes_from_match(
            m.group("a"),
            m.group("b"),
            m.group("unit") or "h",
            prefer_high=prefer_high,
            plus=plus,
        )
        if not mins:
            continue
        if prefer_high or plus:
            floors.append(mins)
        else:
            typical.append(mins)
    review_hit = dwell_from_reviews([text])
    if review_hit:
        typical.append(review_hit)
    candidates = floors + typical
    if not candidates:
        return None
    # Drop short tour-length spikes when longer visit guidance exists
    longish = [c for c in candidates if c >= 90]
    pool = longish if longish else candidates
    if floors:
        # Thorough / "at least" guidance wins
        return max(floors)
    pool.sort()
    # Lean thorough: 75th percentile rather than median of mixed "2h highlights / 4h full"
    idx = min(len(pool) - 1, max(0, (len(pool) * 3) // 4))
    return pool[idx]


def _search_ddg_snippets(query: str, *, timeout: float = 8.0) -> list[str]:
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    headers = {"User-Agent": _BROWSER_UA}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(url, headers=headers)
            if r.status_code >= 400:
                return []
            html = r.text
    except Exception:  # noqa: BLE001
        return []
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
        if len(snippets) >= 8:
            break
    if not snippets:
        for m in re.finditer(r">([^<]{30,280})<", html):
            t = re.sub(r"\s+", " ", m.group(1)).strip()
            if dwell_from_text_blob(t):
                snippets.append(t)
            if len(snippets) >= 6:
                break
    return snippets


def _dwell_queries(name: str, lang: str) -> list[str]:
    zh = f"{name} 游览需要多长时间 建议逗留 几个小时"
    en = f"{name} how long to visit typical visit duration hours"
    if re.search(r"[A-Za-z]{3,}", name):
        return [en, zh]
    return [zh, en] if lang == "zh" else [en, zh]


def research_item_dwell(
    item: dict[str, Any],
    *,
    kind: str,
    lang: str = "zh",
    allow_web: bool = True,
) -> dict[str, Any]:
    """Attach researched dwell_min when possible, then normalize via apply_dwell_fields."""
    k = str(kind or item.get("kind") or "attraction")
    # Meals / overnight / timed events: category+clock heuristics are enough
    if k in ("lunch", "dinner", "overnight", "service"):
        return apply_dwell_fields(item, kind=k, lang=lang)
    if k == "event" and (item.get("start_time") or item.get("preferred_start_h")):
        return apply_dwell_fields(item, kind=k, lang=lang)

    names: list[str] = []
    for key in ("name", "name_en", "name_zh"):
        v = str(item.get(key) or "").strip()
        if v and v not in names:
            names.append(v)
    # Prefer Latin/English labels first so "how long to visit" hits TripAdvisor-style snippets
    names.sort(key=lambda s: (0 if re.search(r"[A-Za-z]", s) else 1, s))
    name = names[0] if names else ""
    researched: int | None = None
    source = None
    evidence = None

    known = _known_dwell_for_name(name) or next(
        (m for nm in names if (m := _known_dwell_for_name(nm))), None
    )

    # 1) Web search first — prefer English "how long" ; stop early on a solid hit
    if allow_web and names:
        all_snips: list[str] = []
        seen: set[str] = set()
        queries_left = 2
        for nm in names:
            if queries_left <= 0:
                break
            for q in _dwell_queries(nm, lang):
                if queries_left <= 0:
                    break
                for s in _search_ddg_snippets(q):
                    if s not in seen:
                        seen.add(s)
                        all_snips.append(s)
                queries_left -= 1
                time.sleep(0.08)
                hit = dwell_from_text_blob(" | ".join(all_snips)) if all_snips else None
                # Solid hit: skip more queries (avoid DDG rate limits)
                if hit and (known is None or hit >= int(known * 0.8) or hit >= 180):
                    researched = hit
                    source = "web_search"
                    evidence = " | ".join(all_snips)[:280]
                    queries_left = 0
                    break
        if researched is None and all_snips:
            hit = dwell_from_text_blob(" | ".join(all_snips))
            if hit:
                researched = hit
                source = "web_search"
                evidence = " | ".join(all_snips)[:280]

    # Chinese rush estimates (e.g. "预计 2 小时") often understate large museums —
    # keep web if it's in the ballpark of the catalog prior, else prefer catalog.
    if researched is not None and known is not None and researched < int(known * 0.8):
        researched = known
        source = "catalog"

    # 2) Known soft catalog (beats a single seed review when offline)
    if researched is None and known is not None:
        researched = known
        source = "catalog"

    # 3) Reviews already on the item
    if researched is None:
        researched = dwell_from_reviews(
            list(item.get("review_snippets") or [])
            + ([item.get("description")] if item.get("description") else [])
        )
        if researched:
            source = "reviews"

    # 4) Keep author-provided dwell_min as last soft prior (demo seeds)
    if researched is None and item.get("dwell_min"):
        try:
            researched = int(item["dwell_min"])
            source = "provided"
        except (TypeError, ValueError):
            pass

    out = dict(item)
    if researched is not None:
        out["dwell_min"] = int(researched)
        out["visit_duration_min"] = int(researched)
        out["dwell_source"] = source or "web_search"
        if evidence:
            out["dwell_evidence"] = evidence

    out = apply_dwell_fields(out, kind=k, lang=lang)
    # Preserve research source in the note when we have one
    if source in ("web_search", "catalog", "reviews") and out.get("dwell_min"):
        if lang == "zh":
            src_zh = {
                "web_search": "网络检索",
                "catalog": "常见参考",
                "reviews": "游客评价",
            }.get(source or "", source)
            out["dwell_note"] = (
                f"建议逗留约 {out['dwell_hours']:.1f} 小时（{out['dwell_min']} 分钟；来源：{src_zh}）"
            )
        else:
            out["dwell_note"] = (
                f"Suggested dwell ~{out['dwell_hours']:.1f} h "
                f"({out['dwell_min']} min; source: {source})"
            )
        out["dwell_source"] = source
    return out


def enrich_items_with_dwell(
    items: list[dict[str, Any]] | None,
    *,
    kind: str,
    lang: str = "zh",
    allow_web: bool = True,
    max_web: int = 6,
) -> list[dict[str, Any]]:
    if not items:
        return []
    out: list[dict[str, Any]] = []
    web_used = 0
    for it in items:
        use_web = allow_web and web_used < max_web
        enriched = research_item_dwell(it, kind=kind, lang=lang, allow_web=use_web)
        if enriched.get("dwell_source") == "web_search":
            web_used += 1
        out.append(enriched)
    return out


def enrich_day_plan_dwells(
    day: dict[str, Any],
    *,
    lang: str = "zh",
    allow_web: bool = True,
) -> dict[str, Any]:
    """Research visit durations for attractions / cruise-like events."""
    d = dict(day)
    d["attractions"] = enrich_items_with_dwell(
        d.get("attractions"), kind="attraction", lang=lang, allow_web=allow_web, max_web=5
    )
    d["events"] = enrich_items_with_dwell(
        d.get("events"), kind="event", lang=lang, allow_web=allow_web, max_web=3
    )
    return d
