"""Estimate per-stop dwell / visit windows (start–end), not all-day blobs.

Heuristics:
  - museums / galleries: longer (typically 2–3.5 h)
  - meals: 1.0–1.5 h
  - events: concrete local clock window (never “all day”)
  - optional review text can nudge duration when uncertain
"""

from __future__ import annotations

import re
from typing import Any

# Default dwell minutes by coarse category / kind
_CATEGORY_DWELL_MIN: dict[str, int] = {
    "museum": 180,  # 3 h default; large museums override via research/catalog
    "gallery": 120,
    "historic": 90,
    "landmark": 75,
    "park": 90,
    "scenic": 60,
    "market": 75,
    "cruise": 120,
    "boat": 120,
    "festival": 120,
    "parade": 90,
    "concert": 150,
    "sports": 180,
    "fair": 150,
    "civic": 90,
    "local": 90,
    "tourism_surge": 90,
    "landmark_restaurant": 90,
}

_KIND_DWELL_MIN: dict[str, int] = {
    "attraction": 90,
    "event": 120,
    "lunch": 75,  # 1.25 h mid of 1–1.5
    "dinner": 75,
    "overnight": 30,
    "service": 40,
}

# Review phrases → suggested minutes
_REVIEW_DURATION_RE = re.compile(
    r"(?:spent|spend|took|takes|need(?:s)?|allow|plan(?:\s+for)?|大约|建议|需要|逛了|待了)\s*"
    r"(?:about|around|roughly|at\s+least|至少|大概|约)?\s*"
    r"(\d+(?:\.\d+)?)\s*(?:-|–|to|到|至)?\s*(\d+(?:\.\d+)?)?\s*"
    r"(hours?|hrs?|h|小时|個小時|个小时)",
    re.I,
)


def parse_hhmm(text: Any) -> float | None:
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    # Accept "14:00", "2:30 PM", "14"
    m = re.match(r"^(\d{1,2}):(\d{2})\s*(am|pm)?$", s, re.I)
    if m:
        h = int(m.group(1))
        mi = int(m.group(2))
        ap = (m.group(3) or "").lower()
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        return h + mi / 60.0
    m2 = re.match(r"^(\d{1,2})$", s)
    if m2:
        return float(m2.group(1))
    return None


def fmt_hhmm(hours: float) -> str:
    h = int(hours) % 24
    m = int(round((hours - int(hours)) * 60)) % 60
    return f"{h:02d}:{m:02d}"


def dwell_from_reviews(texts: list[str] | None) -> int | None:
    """Parse visitor-review duration hints; return minutes or None."""
    if not texts:
        return None
    found: list[int] = []
    for raw in texts:
        if not raw:
            continue
        for m in _REVIEW_DURATION_RE.finditer(str(raw)):
            a = float(m.group(1))
            b = float(m.group(2)) if m.group(2) else a
            mid_h = (a + b) / 2.0
            mins = int(round(mid_h * 60))
            if 20 <= mins <= 8 * 60:
                found.append(mins)
    if not found:
        return None
    found.sort()
    return found[len(found) // 2]


def default_dwell_minutes(item: dict[str, Any], *, kind: str | None = None) -> int:
    k = str(kind or item.get("kind") or "attraction").lower()
    if k in ("lunch", "dinner"):
        # Meals: prefer 1–1.5 h; use item override if present
        explicit = item.get("dwell_min") or item.get("visit_duration_min")
        if explicit:
            return max(60, min(int(explicit), 90))
        return 75

    cat = str(item.get("category") or "").lower()
    types = [str(t).lower() for t in (item.get("types") or [])]

    for key, mins in _CATEGORY_DWELL_MIN.items():
        if key in cat or any(key in t for t in types):
            return mins

    # Places type hints
    joined = " ".join(types + [cat])
    if "museum" in joined:
        return _CATEGORY_DWELL_MIN["museum"]
    if "art_gallery" in joined or "gallery" in joined:
        return _CATEGORY_DWELL_MIN["gallery"]
    if "park" in joined:
        return _CATEGORY_DWELL_MIN["park"]
    if "restaurant" in joined or "food" in joined:
        return 75

    return _KIND_DWELL_MIN.get(k, 90)


def event_clock_window(item: dict[str, Any]) -> tuple[float, float] | None:
    """
    Concrete event local-time window. Never treat multi-day date range as all-day activity.
    Priority: start_time/end_time → window_start/window_end if clock-like → category default slot.
    """
    start = parse_hhmm(item.get("start_time") or item.get("local_start") or item.get("begins"))
    end = parse_hhmm(item.get("end_time") or item.get("local_end") or item.get("ends"))
    if start is not None and end is not None and end > start:
        # Cap single visit block to ≤3.5 h even if feed says longer
        if end - start > 3.5:
            end = start + 3.5
        return start, end
    if start is not None:
        dur_h = default_dwell_minutes(item, kind="event") / 60.0
        return start, start + dur_h

    # Date-only window_start/end must NOT become all-day — pick a midday slot by category
    cat = str(item.get("category") or "").lower()
    if "parade" in cat:
        return 10.0, 11.5
    if "concert" in cat or "music" in cat:
        return 19.0, 21.5
    if "sports" in cat:
        return 13.0, 16.0
    if "festival" in cat or "fair" in cat:
        return 14.0, 16.5
    # Generic local event: afternoon block
    return 15.0, 17.0


def apply_dwell_fields(item: dict[str, Any], *, kind: str | None = None, lang: str = "zh") -> dict[str, Any]:
    """Mutate/return item with dwell_min, dwell_hours, dwell_note, optional preferred clock window."""
    out = dict(item)
    k = str(kind or out.get("kind") or "attraction")
    out["kind"] = k

    # Prefer already-researched web/catalog minutes over hard category defaults
    prior_source = str(out.get("dwell_source") or "")
    researched = None
    if prior_source in ("web_search", "catalog", "reviews", "explicit") and out.get("dwell_min"):
        try:
            researched = int(out["dwell_min"])
        except (TypeError, ValueError):
            researched = None
    # Explicit planner/UI minutes (e.g. corridor research) even without a source tag
    if researched is None:
        for key in ("dwell_min", "visit_duration_min"):
            if out.get(key) is None:
                continue
            try:
                explicit = int(float(out[key]))
            except (TypeError, ValueError):
                continue
            if 30 <= explicit <= 8 * 60:
                researched = explicit
                out["dwell_source"] = prior_source or "explicit"
                break
    if researched is None and out.get("dwell_hours") is not None:
        try:
            explicit_h = float(out["dwell_hours"])
            mins = int(round(explicit_h * 60))
            if 30 <= mins <= 8 * 60:
                researched = mins
                out["dwell_source"] = prior_source or "explicit"
        except (TypeError, ValueError):
            pass

    review_mins = dwell_from_reviews(
        list(out.get("review_snippets") or [])
        + ([out.get("description")] if out.get("description") else [])
    )
    base = default_dwell_minutes(out, kind=k)
    if researched is not None:
        dwell = researched
        out["dwell_source"] = prior_source
    elif review_mins:
        # Blend: prefer review but stay near category prior
        dwell = int(round(0.55 * review_mins + 0.45 * base))
        out["dwell_source"] = "reviews+category"
    else:
        dwell = base
        out["dwell_source"] = out.get("dwell_source") or "category"

    # Museums: floor at 2 h only when we did not research a specific duration
    cat = str(out.get("category") or "").lower()
    types = " ".join(str(t).lower() for t in (out.get("types") or []))
    if out.get("dwell_source") in (None, "category", "reviews+category"):
        if "museum" in cat or "museum" in types:
            dwell = max(dwell, 120)

    if k in ("lunch", "dinner"):
        dwell = max(60, min(dwell, 90))

    out["dwell_min"] = int(dwell)
    out["dwell_hours"] = round(dwell / 60.0, 2)
    out["visit_duration_min"] = out["dwell_min"]

    if k == "event":
        win = event_clock_window(out)
        if win:
            out["preferred_start_h"] = win[0]
            out["preferred_end_h"] = win[1]
            out["start_time"] = out.get("start_time") or fmt_hhmm(win[0])
            out["end_time"] = out.get("end_time") or fmt_hhmm(win[1])
            # Replace ambiguous all-day date windows for UI schedule
            out["dwell_min"] = max(45, int(round((win[1] - win[0]) * 60)))
            out["dwell_hours"] = round(out["dwell_min"] / 60.0, 2)

    if lang == "zh":
        out["dwell_note"] = f"建议逗留约 {out['dwell_hours']:.1f} 小时（{out['dwell_min']} 分钟）"
        if out.get("start_time") and out.get("end_time") and k == "event":
            out["dwell_note"] = (
                f"活动时段 {out['start_time']}–{out['end_time']}（约 {out['dwell_hours']:.1f} 小时，非整日）"
            )
    else:
        out["dwell_note"] = f"Suggested dwell ~{out['dwell_hours']:.1f} h ({out['dwell_min']} min)"
        if out.get("start_time") and out.get("end_time") and k == "event":
            out["dwell_note"] = (
                f"Event window {out['start_time']}–{out['end_time']} "
                f"(~{out['dwell_hours']:.1f} h, not all-day)"
            )
    return out


def meal_duration_hours(item: dict[str, Any] | None = None) -> float:
    """Meals: 1.0–1.5 h (default 1.25)."""
    if not item:
        return 1.25
    mins = default_dwell_minutes(item, kind=str(item.get("kind") or "lunch"))
    return max(1.0, min(1.5, mins / 60.0))
