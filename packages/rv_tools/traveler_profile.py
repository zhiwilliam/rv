"""Traveler identity / trip dates remembered for booking & immigration checks."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

PROFILE_KEYS = (
    "passport_identity",  # free-text: 中国护照 / 加拿大公民 / US passport …
    "nationality",  # ISO-ish: CN, US, CA, …
    "traveler_status",  # ca_citizen_or_pr | us_citizen | foreign_visitor | local_resident
    "is_local_resident",  # bool — trip destination is home country
    "entry_date",  # ISO — required when not local resident
    "trip_start_date",  # ISO — itinerary day 1
    "transport_modes",  # list[str]: rv, car, bicycle, …
    "primary_transport",  # str — used for intercity Google Routes travelMode
    "interests",  # list[str]: museum, nature, water, food, …
    "food_preferences",  # list[str]: japanese, chinese, …
    "wake_time",  # HH:MM habitual wake
    "sleep_time",  # HH:MM habitual bedtime
)

# Ordered interview questions asked one-at-a-time in chat (not form widgets).
_QUESTION_BANK: list[dict[str, Any]] = [
    {
        "id": "passport_identity",
        "zh": "请问您的护照身份/国籍是什么？（例如：加拿大公民、美国公民、中国护照）",
        "en": "What is your passport / nationality? (e.g. Canadian citizen, US citizen, Chinese passport)",
    },
    {
        "id": "entry_date",
        "zh": "您是哪一天入境的（或计划哪天入境）？请用日期回答，如 2026-09-20。",
        "en": "Which day did you enter (or will you enter)? Reply with a date like 2026-09-20.",
        "skip_if_local": True,
    },
    {
        "id": "trip_start_date",
        "zh": "这次行程计划从哪一天开始？例如 2026-09-25。",
        "en": "Which day does this trip start? e.g. 2026-09-25.",
    },
    {
        "id": "transport_modes",
        "zh": "这次出行用什么交通工具？可多选，例如：RV房车、轿车、自行车（景点间短途）。城际车程会按主交通工具用 Google Maps 估算。",
        "en": "What transport will you use? You can list several, e.g. RV, car, bicycle (for short hops). Intercity legs use Google Maps with your primary mode.",
    },
    {
        "id": "interests",
        "zh": "旅途中您更感兴趣什么？可多选，例如：公园、自然徒步、博物馆/历史、游船湖景、美食、亲子、艺术、摄影打卡、购物、古建城堡。也可随时说「我喜欢公园」修改；我会按爱好沿途检索并预勾选。",
        "en": "What are you into on this trip? e.g. parks, nature/hiking, museums, boat/cruises, food, family, art, photography, shopping, castles. You can also say “I like parks” anytime; I’ll search along the route by hobbies.",
    },
    {
        "id": "wake_time",
        "zh": "旅途中您习惯几点起床？例如 7:00 或 07:30（用于安排离开营地开往下一天景点的车程）。",
        "en": "What time do you usually wake up on the road? e.g. 7:00 or 07:30 (used for morning drive from camp).",
    },
    {
        "id": "sleep_time",
        "zh": "您习惯几点睡觉？例如 22:30（用于安排当晚抵达营地的节奏）。",
        "en": "What time do you usually go to sleep? e.g. 22:30 (used for evening arrival pacing).",
    },
]

_STATUS_ALIASES: list[tuple[tuple[str, ...], str, str, bool]] = [
    # needles → traveler_status, nationality, is_local (for CA trips)
    (("加拿大公民", "加拿大永居", "加国公民", "ca citizen", "canadian citizen", "pr of canada", "加拿大居民"), "ca_citizen_or_pr", "CA", True),
    (("本地居民", "当地居民", "local resident", "ontario resident", "ontario居民"), "local_resident", "CA", True),
    (("美国公民", "美籍", "us citizen", "u.s. citizen", "american passport", "美国护照"), "us_citizen", "US", False),
    (("中国护照", "中国公民", "cn passport", "chinese passport", "中国籍"), "foreign_visitor", "CN", False),
    (("外国护照", "外国访客", "foreign visitor", "tourist visa"), "foreign_visitor", "", False),
]


_TRANSPORT_ALIASES: list[tuple[tuple[str, ...], str]] = [
    (("rv", "房车", "motorhome", "露营车", "travelling trailer", "travel trailer", "camper van", "露营房车"), "rv"),
    (("bicycle", "bike", "自行车", "单车", "ebike", "e-bike", "电动自行车"), "bicycle"),
    (("motorcycle", "摩托", "摩托车", "motorbike"), "motorcycle"),
    (("walk", "步行", "walking", "徒步"), "walk"),
    (("car", "轿车", "小轿车", "汽车", "小车", "sedan", "suv", "开车", "自驾"), "car"),
]


def parse_transport_modes(text: str) -> dict[str, Any]:
    """Extract transport_modes + primary_transport from free text."""
    raw = (text or "").strip()
    if not raw:
        return {}
    low = raw.lower()
    found: list[str] = []
    for needles, mode in _TRANSPORT_ALIASES:
        if any(n.lower() in low or n in raw for n in needles):
            if mode not in found:
                found.append(mode)
    if not found:
        return {}
    primary = "rv"
    for pref in ("rv", "car", "motorcycle", "bicycle", "walk"):
        if pref in found:
            primary = pref
            break
    return {"transport_modes": found, "primary_transport": primary}


def empty_profile() -> dict[str, Any]:
    return {
        "passport_identity": None,
        "nationality": None,
        "traveler_status": None,
        "is_local_resident": None,
        "entry_date": None,
        "trip_start_date": None,
        "transport_modes": None,
        "primary_transport": None,
        "interests": None,
        "food_preferences": None,
        "wake_time": None,
        "sleep_time": None,
        "updated_at": None,
    }


def _parse_iso_date(text: Any) -> str | None:
    if text is None or text == "":
        return None
    s = str(text).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(s[:10], fmt).date().isoformat()
        except ValueError:
            pass
    # 2026年9月25日 / 9月25日 (assume current/profile year later)
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    m = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日?", s)
    if m:
        try:
            y = date.today().year
            return date(y, int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            return None
    return None


def infer_identity(text: str) -> dict[str, Any]:
    """Map free-text passport / residency to structured fields."""
    low = (text or "").strip().lower()
    raw = (text or "").strip()
    if not raw:
        return {}
    for needles, status, nat, local in _STATUS_ALIASES:
        if any(n.lower() in low or n in raw for n in needles):
            out: dict[str, Any] = {
                "passport_identity": raw,
                "traveler_status": status,
                "is_local_resident": local,
            }
            if nat:
                out["nationality"] = nat
            return out
    # bare country codes / names
    if re.search(r"\b(ca|canada)\b", low) or "加拿大" in raw:
        return {
            "passport_identity": raw,
            "traveler_status": "ca_citizen_or_pr",
            "nationality": "CA",
            "is_local_resident": True,
        }
    if re.search(r"\b(us|usa|united states)\b", low) or "美国" in raw:
        return {
            "passport_identity": raw,
            "traveler_status": "us_citizen",
            "nationality": "US",
            "is_local_resident": False,
        }
    if re.search(r"\b(cn|china)\b", low) or "中国" in raw:
        return {
            "passport_identity": raw,
            "traveler_status": "foreign_visitor",
            "nationality": "CN",
            "is_local_resident": False,
        }
    return {
        "passport_identity": raw,
        "traveler_status": "foreign_visitor",
        "is_local_resident": False,
    }


def normalize_profile(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = empty_profile()
    if not raw:
        return base
    data = dict(raw)
    # Identity
    identity = data.get("passport_identity") or data.get("identity") or data.get("passport")
    if identity and not data.get("traveler_status"):
        data.update({k: v for k, v in infer_identity(str(identity)).items() if v is not None})
    elif identity:
        data["passport_identity"] = str(identity).strip()

    if data.get("is_local_resident") is not None:
        data["is_local_resident"] = bool(data["is_local_resident"])

    for key in ("entry_date", "trip_start_date"):
        parsed = _parse_iso_date(data.get(key))
        if parsed:
            data[key] = parsed
        elif data.get(key) in ("", None):
            data[key] = None

    for key in ("wake_time", "sleep_time"):
        parsed = _parse_clock(data.get(key))
        if parsed:
            data[key] = parsed
        elif data.get(key) in ("", None):
            data[key] = None

    modes = data.get("transport_modes")
    if isinstance(modes, str):
        parsed_modes = parse_transport_modes(modes)
        data["transport_modes"] = parsed_modes.get("transport_modes")
        if not data.get("primary_transport"):
            data["primary_transport"] = parsed_modes.get("primary_transport")
    elif isinstance(modes, (list, tuple)):
        cleaned = []
        for m in modes:
            hit = parse_transport_modes(str(m))
            for x in hit.get("transport_modes") or []:
                if x not in cleaned:
                    cleaned.append(x)
        data["transport_modes"] = cleaned or None
        if cleaned and not data.get("primary_transport"):
            data["primary_transport"] = parse_transport_modes(" ".join(cleaned)).get(
                "primary_transport"
            )
    elif modes in ("", None):
        data["transport_modes"] = None

    if data.get("primary_transport"):
        from rv_tools.drive_legs import normalize_transport

        data["primary_transport"] = normalize_transport(str(data["primary_transport"]))

    interests = data.get("interests")
    if isinstance(interests, str):
        from rv_tools.interests import parse_interests

        data["interests"] = parse_interests(interests) or None
    elif isinstance(interests, (list, tuple)):
        from rv_tools.interests import parse_interests

        cleaned: list[str] = []
        for x in interests:
            for iid in parse_interests(str(x)) or [str(x).strip()]:
                if iid and iid not in cleaned:
                    cleaned.append(iid)
        data["interests"] = cleaned or None
    elif interests in ("", None):
        data["interests"] = None

    foods = data.get("food_preferences")
    if isinstance(foods, str):
        from rv_tools.food_prefs import parse_food_preferences

        data["food_preferences"] = parse_food_preferences(foods) or None
    elif isinstance(foods, (list, tuple)):
        from rv_tools.food_prefs import parse_food_preferences

        cleaned_f: list[str] = []
        for x in foods:
            for fid in parse_food_preferences(str(x)) or ([str(x).strip()] if str(x).strip() else []):
                if fid and fid not in cleaned_f:
                    cleaned_f.append(fid)
        data["food_preferences"] = cleaned_f or None
    elif foods in ("", None):
        data["food_preferences"] = None

    for k in PROFILE_KEYS:
        if k in data and data[k] is not None and data[k] != "":
            base[k] = data[k]
    if data.get("updated_at"):
        base["updated_at"] = data["updated_at"]
    return base


def merge_profile(current: dict[str, Any] | None, patch: dict[str, Any] | None) -> dict[str, Any]:
    cur = normalize_profile(current)
    if not patch:
        return cur
    p = dict(patch)
    # Re-infer when identity text changes
    if p.get("passport_identity") or p.get("identity"):
        inferred = infer_identity(str(p.get("passport_identity") or p.get("identity")))
        for k, v in inferred.items():
            if p.get(k) is None:
                p[k] = v
    for k, v in p.items():
        if k == "identity":
            continue
        if v is None or v == "":
            continue
        cur[k] = v
    if cur.get("is_local_resident"):
        # Local residents don't need entry_date for stay planning
        pass
    cur["updated_at"] = datetime.now().astimezone().replace(microsecond=0).isoformat()
    return normalize_profile(cur)


def needs_entry_date(profile: dict[str, Any] | None) -> bool:
    p = normalize_profile(profile)
    if p.get("is_local_resident") is True:
        return False
    status = str(p.get("traveler_status") or "")
    if status in ("ca_citizen_or_pr", "local_resident"):
        return False
    # Unknown identity → still ask entry if we don't know they're local
    return True


def _parse_clock(text: Any) -> str | None:
    """Parse '7:00', '7点半', '22:30', '7am' → HH:MM."""
    if text is None or text == "":
        return None
    s = str(text).strip().lower()
    m = re.match(r"^(\d{1,2}):(\d{2})\s*(am|pm)?$", s, re.I)
    if m:
        h = int(m.group(1))
        mi = int(m.group(2))
        ap = (m.group(3) or "").lower()
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h:02d}:{mi:02d}"
    m = re.match(r"^(\d{1,2})\s*(am|pm)$", s, re.I)
    if m:
        h = int(m.group(1))
        ap = m.group(2).lower()
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        return f"{h:02d}:00"
    m = re.search(r"(\d{1,2})\s*点\s*(半|(\d{1,2})\s*分?)?", s)
    if m:
        h = int(m.group(1))
        if m.group(2) == "半":
            mi = 30
        elif m.group(3):
            mi = int(m.group(3))
        else:
            mi = 0
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h:02d}:{mi:02d}"
    m = re.match(r"^(\d{1,2})$", s)
    if m:
        h = int(m.group(1))
        if 0 <= h <= 23:
            return f"{h:02d}:00"
    return None


def clock_to_hours(text: Any, default: float | None = None) -> float | None:
    parsed = _parse_clock(text)
    if not parsed:
        return default
    h, m = parsed.split(":")
    return int(h) + int(m) / 60.0


def missing_fields(profile: dict[str, Any] | None) -> list[str]:
    p = normalize_profile(profile)
    missing: list[str] = []
    if not p.get("passport_identity") and not p.get("traveler_status"):
        missing.append("passport_identity")
    if needs_entry_date(p) and not p.get("entry_date"):
        missing.append("entry_date")
    if not p.get("trip_start_date"):
        missing.append("trip_start_date")
    if not p.get("transport_modes") and not p.get("primary_transport"):
        missing.append("transport_modes")
    if not p.get("interests"):
        missing.append("interests")
    if not p.get("wake_time"):
        missing.append("wake_time")
    if not p.get("sleep_time"):
        missing.append("sleep_time")
    return missing


def is_complete(profile: dict[str, Any] | None) -> bool:
    return not missing_fields(profile)


def next_question(profile: dict[str, Any] | None, *, lang: str = "zh") -> dict[str, Any] | None:
    """Return the next chat question to ask, or None if interview complete."""
    p = normalize_profile(profile)
    missing = set(missing_fields(p))
    for q in _QUESTION_BANK:
        qid = str(q["id"])
        if q.get("skip_if_local") and not needs_entry_date(p):
            continue
        if qid not in missing:
            continue
        return {
            "id": qid,
            "prompt": q["zh"] if lang == "zh" else q["en"],
            "field": qid,
        }
    return None


def ask_prompt(profile: dict[str, Any] | None, *, lang: str = "zh") -> str:
    """Single next question for the chat box (not a multi-field form dump)."""
    q = next_question(profile, lang=lang)
    if not q:
        return ""
    preface = (
        "开始规划前需要了解一些习惯与行程信息（可随时输入 /reset 清除已记内容）。\n"
        if lang == "zh"
        else "Before planning I need a few details (type /reset anytime to clear remembered info).\n"
    )
    # Only show preface when nothing answered yet
    p = normalize_profile(profile)
    answered = any(p.get(k) for k in PROFILE_KEYS)
    return (preface if not answered else "") + q["prompt"]


def answer_question(
    profile: dict[str, Any] | None,
    question_id: str,
    text: str,
) -> dict[str, Any]:
    """Apply a free-text answer to a specific interview question."""
    raw = (text or "").strip()
    patch: dict[str, Any] = {}
    if question_id == "passport_identity":
        patch.update(infer_identity(raw))
    elif question_id == "entry_date":
        d = _parse_iso_date(raw)
        if d:
            patch["entry_date"] = d
        else:
            # try whole-string parse via profile parser dates
            patch.update({k: v for k, v in parse_profile_from_text(f"入境 {raw}", current=profile).items()
                          if k == "entry_date" and v})
    elif question_id == "trip_start_date":
        d = _parse_iso_date(raw)
        if d:
            patch["trip_start_date"] = d
        else:
            merged = parse_profile_from_text(f"行程开始 {raw}", current=profile)
            if merged.get("trip_start_date"):
                patch["trip_start_date"] = merged["trip_start_date"]
    elif question_id == "transport_modes":
        patch.update(parse_transport_modes(raw))
    elif question_id == "interests":
        from rv_tools.interests import parse_interests

        ids = parse_interests(raw)
        if ids:
            patch["interests"] = ids
        elif raw:
            # Accept free-form list even if catalog miss
            parts = [p.strip() for p in re.split(r"[,，、;/|]+", raw) if p.strip()]
            if parts:
                patch["interests"] = parts[:8]
    elif question_id == "wake_time":
        c = _parse_clock(raw)
        if c:
            patch["wake_time"] = c
    elif question_id == "sleep_time":
        c = _parse_clock(raw)
        if c:
            patch["sleep_time"] = c
    else:
        patch[question_id] = raw
    return merge_profile(profile, patch)

def parse_profile_from_text(text: str, *, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extract profile fields from a free-form chat message."""
    patch: dict[str, Any] = {}
    raw = (text or "").strip()
    if not raw:
        return merge_profile(current, patch)

    # Explicit labeled fields
    m = re.search(
        r"(?:护照|身份|国籍|passport|identity|nationality)\s*[:：]?\s*(.+?)(?:[;；\n]|$)",
        raw,
        re.I,
    )
    if m:
        patch.update(infer_identity(m.group(1).strip()))

    m = re.search(
        r"(?:入境(?:日期)?|entry(?:\s*date)?)\s*[:：]?\s*([0-9年月日./\-]+)",
        raw,
        re.I,
    )
    if m:
        d = _parse_iso_date(m.group(1))
        if d:
            patch["entry_date"] = d

    m = re.search(
        r"(?:行程开始|出发(?:日期)?|trip\s*start|start\s*date)\s*[:：]?\s*([0-9年月日./\-]+)",
        raw,
        re.I,
    )
    if m:
        d = _parse_iso_date(m.group(1))
        if d:
            patch["trip_start_date"] = d

    m = re.search(
        r"(?:起床|wake(?:\s*up)?(?:\s*time)?)\s*[:：]?\s*([0-9:点半ampm\s]+)",
        raw,
        re.I,
    )
    if m:
        c = _parse_clock(m.group(1).strip())
        if c:
            patch["wake_time"] = c

    m = re.search(
        r"(?:睡觉|入睡|sleep(?:\s*time)?|bedtime)\s*[:：]?\s*([0-9:点半ampm\s]+)",
        raw,
        re.I,
    )
    if m:
        c = _parse_clock(m.group(1).strip())
        if c:
            patch["sleep_time"] = c

    # Transport modes (also catches bare "RV和自行车")
    transport_hit = parse_transport_modes(raw)
    if transport_hit:
        # Only apply when message looks transport-related or labeled
        if re.search(
            r"交通|车|rv|bike|bicycle|房车|自行车|轿车|transport|vehicle|drive|driving",
            raw,
            re.I,
        ):
            patch.update(transport_hit)

    from rv_tools.interests import interest_intent, parse_interests

    if interest_intent(raw):
        ids = parse_interests(raw)
        # Explicit hobby change replaces prior list (including clear → [])
        if ids or re.search(r"清空|清除|clear|no\s+hobb", raw, re.I):
            patch["interests"] = ids

    from rv_tools.food_prefs import food_intent, parse_food_preferences

    if food_intent(raw):
        foods = parse_food_preferences(raw)
        if foods:
            # Explicit cuisine ask replaces remembered food prefs
            patch["food_preferences"] = foods
            # Also ensure "food" interest stays on so corridor keeps food-aware ranking
            cur_interests = list(
                (patch.get("interests") if "interests" in patch else None)
                or (normalize_profile(current).get("interests") or [])
            )
            if "food" not in cur_interests:
                cur_interests.append("food")
                patch["interests"] = cur_interests

    # Bare identity phrases
    if not patch.get("passport_identity"):
        for needles, *_rest in _STATUS_ALIASES:
            if any(n in raw or n.lower() in raw.lower() for n in needles):
                patch.update(infer_identity(raw))
                break

    # Bare dates: first date → trip_start if missing; or if message focuses on 入境
    dates = re.findall(r"\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2}日?", raw)
    dates += re.findall(r"\d{1,2}月\d{1,2}日", raw)
    parsed_dates = [d for d in (_parse_iso_date(x) for x in dates) if d]
    if "入境" in raw or re.search(r"\bentry\b", raw, re.I):
        if parsed_dates and "entry_date" not in patch:
            patch["entry_date"] = parsed_dates[0]
        if len(parsed_dates) > 1 and "trip_start_date" not in patch:
            patch["trip_start_date"] = parsed_dates[1]
    else:
        if parsed_dates and "trip_start_date" not in patch:
            # If only one date and identity already set, treat as trip start
            patch["trip_start_date"] = parsed_dates[0]
        if len(parsed_dates) > 1 and "entry_date" not in patch:
            patch["entry_date"] = parsed_dates[0]
            patch["trip_start_date"] = parsed_dates[1]

    return merge_profile(current, patch)


def profile_summary(profile: dict[str, Any] | None, *, lang: str = "zh") -> str:
    p = normalize_profile(profile)
    if not any(p.get(k) for k in PROFILE_KEYS):
        return "尚未填写出行资料" if lang == "zh" else "No traveler profile yet"
    parts: list[str] = []
    if p.get("passport_identity"):
        parts.append(str(p["passport_identity"]))
    elif p.get("traveler_status"):
        parts.append(str(p["traveler_status"]))
    if p.get("is_local_resident"):
        parts.append("本地居民" if lang == "zh" else "local resident")
    elif p.get("entry_date"):
        parts.append(
            (f"入境 {p['entry_date']}" if lang == "zh" else f"entry {p['entry_date']}")
        )
    if p.get("trip_start_date"):
        parts.append(
            (f"行程开始 {p['trip_start_date']}" if lang == "zh" else f"start {p['trip_start_date']}")
        )
    modes = p.get("transport_modes") or []
    if modes or p.get("primary_transport"):
        label = "、".join(modes) if modes else str(p.get("primary_transport"))
        parts.append(
            (f"交通 {label}" if lang == "zh" else f"transport {label}")
        )
    interests = p.get("interests") or []
    if interests:
        from rv_tools.interests import interest_labels

        labels = interest_labels(interests, lang=lang)
        parts.append(
            (f"爱好 {'/'.join(labels)}" if lang == "zh" else f"interests {'/'.join(labels)}")
        )
    foods = p.get("food_preferences") or []
    if foods:
        from rv_tools.food_prefs import food_labels

        labels = food_labels(foods, lang=lang)
        parts.append(
            (f"想吃 {'/'.join(labels)}" if lang == "zh" else f"food {'/'.join(labels)}")
        )
    if p.get("wake_time"):
        parts.append((f"起床 {p['wake_time']}" if lang == "zh" else f"wake {p['wake_time']}"))
    if p.get("sleep_time"):
        parts.append((f"睡觉 {p['sleep_time']}" if lang == "zh" else f"sleep {p['sleep_time']}"))
    return " · ".join(parts)


def preference_update_summary(
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    *,
    lang: str = "zh",
) -> str:
    """Describe what preference fields changed (for chat confirmation)."""
    b = normalize_profile(before)
    a = normalize_profile(after)
    bits: list[str] = []
    if (a.get("interests") or []) != (b.get("interests") or []):
        from rv_tools.interests import interest_labels

        labels = interest_labels(a.get("interests"), lang=lang)
        bits.append(
            f"爱好 → {'/'.join(labels) or '（已清空）'}"
            if lang == "zh"
            else f"interests → {'/'.join(labels) or '(cleared)'}"
        )
    if (a.get("food_preferences") or []) != (b.get("food_preferences") or []):
        from rv_tools.food_prefs import food_labels

        labels = food_labels(a.get("food_preferences"), lang=lang)
        bits.append(
            f"餐饮 → {'/'.join(labels) or '（已清空）'}"
            if lang == "zh"
            else f"food → {'/'.join(labels) or '(cleared)'}"
        )
    if (a.get("transport_modes") or []) != (b.get("transport_modes") or []):
        bits.append(
            f"交通 → {'/'.join(a.get('transport_modes') or [])}"
            if lang == "zh"
            else f"transport → {'/'.join(a.get('transport_modes') or [])}"
        )
    return "；".join(bits)


def load_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        return empty_profile()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return normalize_profile(data if isinstance(data, dict) else {})
    except Exception:  # noqa: BLE001
        return empty_profile()


def save_profile(path: Path, profile: dict[str, Any]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = normalize_profile(profile)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def clear_profile(path: Path | None = None) -> dict[str, Any]:
    if path is not None and path.exists():
        try:
            path.unlink()
        except OSError:
            pass
    return empty_profile()


def immigration_args_from_profile(
    profile: dict[str, Any] | None,
    *,
    destination: str | None = None,
    trip_end_date: str | None = None,
    confirm_human: bool = False,
) -> dict[str, Any]:
    """Build immigration_stay_tool args from remembered traveler profile."""
    p = normalize_profile(profile)
    status = str(p.get("traveler_status") or "foreign_visitor")
    nat = str(p.get("nationality") or "").upper()

    # Home / from country
    if status in ("ca_citizen_or_pr", "local_resident") or nat == "CA":
        from_cc = "CA"
    elif status == "us_citizen" or nat == "US":
        from_cc = "US"
    elif nat:
        from_cc = nat
    else:
        from_cc = "US"

    dest_l = (destination or "").lower()
    if any(k in (destination or "") or k in dest_l for k in ("蒙特利尔", "montreal", "quebec", "qc")):
        to_cc = "CA"
    else:
        to_cc = "CA"

    args: dict[str, Any] = {
        "from_country": from_cc,
        "to_country": to_cc,
        "traveler_status": status if status != "local_resident" else "ca_citizen_or_pr",
        "mode": "land",
        "confirm_human": confirm_human,
    }
    if p.get("entry_date"):
        args["entry_date"] = p["entry_date"]
        args["approx_date"] = p["entry_date"]
    if p.get("trip_start_date"):
        args["trip_start_date"] = p["trip_start_date"]
    if trip_end_date:
        args["trip_end_date"] = trip_end_date
    elif p.get("trip_start_date"):
        args["trip_end_date"] = p["trip_start_date"]
    return args
