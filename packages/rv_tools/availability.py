"""Booking requirement + availability for attractions / cruises / campgrounds.

Policy: recommend
  - places that do NOT require booking, and
  - places that require booking AND currently show as available.
Exclude only bookable places that are unavailable for the visit date.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

import httpx

_BOOKING_CATS = (
    "museum",
    "gallery",
    "historic",
    "castle",
    "fort",
    "cruise",
    "boat",
    "ferry",
    "tour",
    "campground",
    "rv_park",
    "park",
)
_BOOKING_NAME_HINTS = re.compile(
    r"cruise|boat\s*line|museum|castle|fort|gallery|campground|rv\s*park|"
    r"游船|船票|博物馆|城堡|营地|露营",
    re.I,
)
_NO_BOOKING_HINTS = re.compile(
    r"overlook|viewpoint|lookout|free\s*to\s*browse|street\s*market|"
    r"观景|免费|散步|街景|market\s*stroll",
    re.I,
)
_AVAIL_POS = re.compile(
    r"available|availability|tickets?\s*available|book\s*now|reserve\s*now|"
    r"in\s*stock|spaces?\s*available|sites?\s*available|"
    r"有票|可订|可预订|尚有空位|有空位",
    re.I,
)
_AVAIL_NEG = re.compile(
    r"sold\s*out|unavailable|no\s*availability|fully\s*booked|no\s*sites|"
    r"closed|not\s*available|"
    r"售罄|满房|无空位|不可订|已满|暂停预订",
    re.I,
)


def _visit_date(item: dict[str, Any], fallback: str | None) -> str | None:
    for key in ("visit_date", "day_date", "date", "window_start"):
        val = item.get(key)
        if val:
            s = str(val)[:10]
            try:
                datetime.strptime(s, "%Y-%m-%d")
                return s
            except ValueError:
                pass
    if fallback:
        try:
            datetime.strptime(str(fallback)[:10], "%Y-%m-%d")
            return str(fallback)[:10]
        except ValueError:
            return None
    return None


def booking_required(item: dict[str, Any], *, kind: str) -> bool:
    """Whether this stop typically needs advance tickets / site reservation."""
    if item.get("booking_required") is True:
        return True
    if item.get("booking_required") is False:
        return False
    if kind == "overnight":
        return True
    if kind in ("lunch", "dinner", "service"):
        # Walk-in by default; famous reserve-hard restaurants still optional
        if item.get("requires_reservation") or item.get("booking_required"):
            return True
        return False

    cat = str(item.get("category") or "").lower()
    name = str(item.get("name") or "")
    desc = str(item.get("description") or "") + " " + str(item.get("dwell_note") or "")
    blob = f"{cat} {name} {desc}"

    if _NO_BOOKING_HINTS.search(blob) and not _BOOKING_NAME_HINTS.search(name):
        # Scenic free overlooks / markets
        if kind == "event" and any(x in cat for x in ("cruise", "boat")):
            return True
        if "park" in cat and "national" in blob.lower():
            return True  # park day pass often needed
        return False

    if any(c in cat for c in _BOOKING_CATS):
        # National/park day-use may need pass; treat as booking-ish for availability
        return True
    if _BOOKING_NAME_HINTS.search(name):
        return True
    if re.search(r"timed\s*ticket|reserve|reservation|预订|预约|船票|门票", blob, re.I):
        return True
    if kind == "event" and any(x in cat for x in ("cruise", "festival", "concert", "show")):
        return True
    return False


def _demo_available(name: str, visit_date: str) -> bool:
    """Deterministic demo availability (~80% open) so UI is testable."""
    key = f"{name}|{visit_date}".encode("utf-8")
    n = int(hashlib.sha1(key).hexdigest()[:8], 16)
    # A few well-known corridor stops stay available in demo
    low = name.lower()
    if any(
        k in low
        for k in (
            "fort henry",
            "rideau acres",
            "1000 islands cruise",
            "kingston 1000",
            "gananoque boat",
            "cn tower",
            "royal ontario",
        )
    ):
        return True
    return (n % 5) != 0


def _search_availability_snippets(query: str, *, timeout: float = 7.0) -> list[str]:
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
    out: list[str] = []
    for m in re.finditer(r'class="result__snippet"[^>]*>(.*?)</(?:a|td|div)>', html, re.I | re.S):
        raw = re.sub(r"<[^>]+>", " ", m.group(1))
        raw = re.sub(r"\s+", " ", raw).strip()
        if raw:
            out.append(raw)
        if len(out) >= 5:
            break
    return out


def check_availability(
    item: dict[str, Any],
    *,
    kind: str,
    visit_date: str | None,
    lang: str = "zh",
    allow_web: bool = False,
) -> dict[str, Any]:
    """Return availability metadata for one item."""
    needs = booking_required(item, kind=kind)
    name = str(item.get("name") or "place")
    day = _visit_date(item, visit_date) or date.today().isoformat()

    if not needs:
        note = "无需预订，可直接到访" if lang == "zh" else "No booking required"
        return {
            "booking_required": False,
            "available": True,
            "status": "not_required",
            "visit_date": day,
            "note": note,
            "source": "policy",
        }

    # Explicit flags from upstream providers
    if item.get("available") is False or str(item.get("availability_status") or "").lower() in (
        "sold_out",
        "unavailable",
        "full",
    ):
        return {
            "booking_required": True,
            "available": False,
            "status": "unavailable",
            "visit_date": day,
            "note": "该日不可订/已满" if lang == "zh" else "Unavailable / sold out for date",
            "source": "provider",
        }
    if item.get("available") is True:
        return {
            "booking_required": True,
            "available": True,
            "status": "available",
            "visit_date": day,
            "note": "可预订" if lang == "zh" else "Available to book",
            "source": "provider",
        }

    source = "demo"
    available = _demo_available(name, day)
    evidence = ""

    if allow_web:
        q = f"{name} {day} tickets availability" if kind != "overnight" else f"{name} {day} RV campsite availability"
        if lang == "zh":
            q = (
                f"{name} {day} 门票 可订"
                if kind != "overnight"
                else f"{name} {day} RV营地 空位"
            )
        snippets = _search_availability_snippets(q)
        blob = " | ".join(snippets)
        if blob:
            evidence = blob[:240]
            if _AVAIL_NEG.search(blob) and not _AVAIL_POS.search(blob):
                available = False
                source = "web_search"
            elif _AVAIL_POS.search(blob):
                available = True
                source = "web_search"
            else:
                source = "web_search_uncertain"
                # keep demo prior when uncertain

    if available:
        note = (
            f"需预订 · {day} 有空位/可订"
            if lang == "zh"
            else f"Booking required · available on {day}"
        )
        status = "available"
    else:
        note = (
            f"需预订 · {day} 暂无空位（已排除）"
            if lang == "zh"
            else f"Booking required · unavailable on {day} (excluded)"
        )
        status = "unavailable"

    return {
        "booking_required": True,
        "available": available,
        "status": status,
        "visit_date": day,
        "note": note,
        "source": source,
        "evidence": evidence or None,
    }


def annotate_and_filter(
    items: list[dict[str, Any]] | None,
    *,
    kind: str,
    visit_date: str | None,
    lang: str = "zh",
    allow_web: bool = False,
    max_web: int = 4,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Annotate items with availability; keep no-booking + bookable-available.
    Returns (kept, excluded).
    """
    if not items:
        return [], []
    kept: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    web_used = 0
    for it in items:
        use_web = allow_web and web_used < max_web
        info = check_availability(
            it, kind=kind, visit_date=visit_date, lang=lang, allow_web=use_web
        )
        if info.get("source") in ("web_search", "web_search_uncertain"):
            web_used += 1
        row = dict(it)
        row["booking_required"] = info["booking_required"]
        row["available"] = info["available"]
        row["availability"] = info
        row["availability_note"] = info.get("note")
        if (not info["booking_required"]) or info["available"]:
            kept.append(row)
        else:
            excluded.append(row)
    return kept, excluded


def filter_day_plan_availability(
    day: dict[str, Any],
    *,
    lang: str = "zh",
    allow_web: bool = False,
    trip_start: str | None = None,
) -> dict[str, Any]:
    """Filter one day_plan to recommendable stops only."""
    d = dict(day)
    day_date = str(d.get("date") or trip_start or "")[:10] or None
    excluded_all: list[dict[str, Any]] = []

    attrs, ex = annotate_and_filter(
        d.get("attractions"), kind="attraction", visit_date=day_date, lang=lang, allow_web=allow_web
    )
    d["attractions"] = attrs
    excluded_all.extend(ex)

    events, ex = annotate_and_filter(
        d.get("events"), kind="event", visit_date=day_date, lang=lang, allow_web=allow_web, max_web=2
    )
    d["events"] = events
    excluded_all.extend(ex)

    meals = dict(d.get("meals") or {})
    for mk in ("lunch", "dinner"):
        kept, ex = annotate_and_filter(
            meals.get(mk), kind=mk, visit_date=day_date, lang=lang, allow_web=False
        )
        meals[mk] = kept
        excluded_all.extend(ex)
    d["meals"] = meals

    overnight, ex = annotate_and_filter(
        d.get("overnight"), kind="overnight", visit_date=day_date, lang=lang, allow_web=allow_web, max_web=3
    )
    d["overnight"] = overnight
    excluded_all.extend(ex)

    d["availability_excluded"] = [
        {
            "id": x.get("id"),
            "name": x.get("name"),
            "kind": x.get("kind"),
            "note": (x.get("availability") or {}).get("note"),
            "visit_date": (x.get("availability") or {}).get("visit_date"),
        }
        for x in excluded_all
    ]
    return d


def night_date_for_day(trip_start: str, day_index: int) -> str:
    """Overnight date for day_index (1-based): start + (day_index - 1)."""
    start = datetime.strptime(trip_start[:10], "%Y-%m-%d").date()
    return (start + timedelta(days=max(0, day_index - 1))).isoformat()
