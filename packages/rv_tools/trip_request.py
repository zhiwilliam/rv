"""Parse free-text trip requests into origin / destination / days."""

from __future__ import annotations

import re
from typing import Any

# Canonical place ids used by corridor planner + Google geocoding
_PLACE_ALIASES: list[tuple[tuple[str, ...], str]] = [
    (("多伦多", "toronto", "yyz"), "Toronto, ON"),
    (("蒙特利尔", "montreal", "montréal", "yul"), "Montreal, QC"),
    (
        ("千岛湖", "千岛", "thousand islands", "thousand island", "gananoque", "甘纳诺克"),
        "Thousand Islands, ON",
    ),
    (("金斯顿", "kingston"), "Kingston, ON"),
    (("渥太华", "ottawa"), "Ottawa, ON"),
    (("魁北克城", "魁北克市", "quebec city", "québec city"), "Quebec City, QC"),
    (("尼亚加拉", "niagara falls", "niagara"), "Niagara Falls, ON"),
    (("温哥华", "vancouver", "yvr"), "Vancouver, BC"),
    (("卡尔加里", "calgary"), "Calgary, AB"),
    (("班夫", "banff"), "Banff, AB"),
]

_CN_DAYS = {
    "两": 2,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}


def normalize_place(raw: str | None) -> str | None:
    """Map a free-text place fragment to a canonical label, or tidy the raw string."""
    text = (raw or "").strip()
    if not text:
        return None
    # Strip trailing trip-noise words stuck to the place
    text = re.sub(
        r"(的)?(旅游|旅行|自驾|房车)?(行程|计划|安排|线路|路线)?$",
        "",
        text,
    ).strip(" ，,。．.、")
    text = re.sub(r"^(安排|需要|想要|请|帮我|我想)?(从|去)?", "", text).strip()
    text = re.sub(
        r"^(我)?(现在)?(在|位于|住在|从)\s*",
        "",
        text,
    ).strip(" ，,。．.、")
    low = text.lower()
    for needles, canon in _PLACE_ALIASES:
        if any(n.lower() == low or n.lower() in low or n == text for n in needles):
            if any(n.lower() == low or n == text for n in needles) or any(
                n in text or n.lower() in low for n in needles
            ):
                return canon
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


def parse_days(text: str, *, default: int = 2) -> int:
    raw = text or ""
    m = re.search(r"(\d+)\s*天", raw) or re.search(r"(\d+)\s*-?\s*days?\b", raw, re.I)
    if m:
        return max(2, min(int(m.group(1)), 10))
    for cn, n in _CN_DAYS.items():
        if f"{cn}天" in raw or f"{cn}日" in raw:
            return max(2, min(n, 10))
    return max(2, min(int(default), 10))


def parse_trip_request(
    text: str,
    *,
    default_origin: str | None = None,
    default_destination: str | None = None,
    default_days: int = 2,
) -> dict[str, Any]:
    """Extract origin, destination, days from chat like 「从多伦多到蒙特利尔三天」.

    When the user omits a start point, ``parsed_origin`` / ``origin`` stay None
    (callers may fill from device geolocation or ask). Dest-only phrases like
    「去蒙特利尔三天」 are supported.
    """
    raw = (text or "").strip()
    low = raw.lower().replace("－", "-").replace("—", "-")

    origin: str | None = None
    destination: str | None = None

    patterns = [
        # 从 A 到 B
        r"从\s*(.+?)\s*到\s*(.+?)(?:的|，|,|。|\s*\d|\s*[两二三四五六七八九十]?\s*天|$)",
        # A → B / A -> B / A 至 B
        r"(.+?)\s*(?:→|->|至)\s*(.+?)(?:的|，|,|。|\s*\d|\s*[两二三四五六七八九十]?\s*天|$)",
        # A 到 B（避免「想到」误伤：要求左侧较短地名）
        r"(?<![想要需得])([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z\s\.\'-]{0,40}?)\s*到\s*(.+?)(?:的|，|,|。|\s*\d|\s*[两二三四五六七八九十]?\s*天|$)",
        # from A to B
        r"from\s+(.+?)\s+to\s+(.+?)(?:\s+for|\s+\d|,|\.|$)",
        # A to B (English place words)
        r"\b([A-Za-z][A-Za-z\s\.\'-]{1,40}?)\s+to\s+([A-Za-z][A-Za-z\s\.\'-]{1,40}?)(?:\s+for|\s+\d|,|\.|$)",
    ]
    for pat in patterns:
        m = re.search(pat, raw, re.I)
        if not m:
            continue
        o = normalize_place(m.group(1))
        d = normalize_place(m.group(2))
        if o and d and o.lower() != d.lower():
            origin, destination = o, d
            break

    # Destination-only: 去蒙特利尔三天 / 到千岛湖玩两天 / trip to Montreal
    if not destination:
        m = re.search(
            r"(?:去|到)\s*(.+?)(?:玩|旅游|旅行)?(?:的)?(?:\s*[两二三四五六七八九十\d]+\s*天|\s*\d+\s*-?\s*days?|行程|计划|安排|$)",
            raw,
            re.I,
        )
        if not m:
            m = re.search(
                r"(?:trip|go|drive|travel)\s+to\s+(.+?)(?:\s+for|\s+\d|,|\.|$)",
                raw,
                re.I,
            )
        if m:
            d = normalize_place(m.group(1))
            # Avoid treating "到" inside "从A到B" leftovers — pair patterns already ran
            if d and (not origin or d.lower() != origin.lower()):
                destination = d

    # Keyword fallbacks when pair regex missed but known places present
    if not origin or not destination:
        found: list[str] = []
        for needles, canon in _PLACE_ALIASES:
            if any(n in raw or n.lower() in low for n in needles):
                if canon not in found:
                    found.append(canon)
        if len(found) >= 2:
            positions: list[tuple[int, str]] = []
            for needles, canon in _PLACE_ALIASES:
                if canon not in found:
                    continue
                idxs = [raw.find(n) for n in needles if n in raw]
                idxs += [low.find(n.lower()) for n in needles if n.lower() in low]
                idxs = [i for i in idxs if i >= 0]
                if idxs:
                    positions.append((min(idxs), canon))
            positions.sort()
            ordered = []
            for _, c in positions:
                if c not in ordered:
                    ordered.append(c)
            if len(ordered) >= 2:
                origin = origin or ordered[0]
                destination = destination or ordered[-1]
        elif len(found) == 1 and not destination:
            destination = found[0]

    days_explicit = bool(
        re.search(r"\d+\s*天|\d+\s*-?\s*days?|[两二三四五六七八九十]天", raw, re.I)
    )
    days = parse_days(raw, default=default_days)
    # Do not hard-force destination-specific day counts when the user omitted duration

    resolved_origin = origin or default_origin
    resolved_dest = destination or default_destination

    return {
        "origin": resolved_origin,
        "destination": resolved_dest,
        "days": days,
        "parsed_origin": origin,
        "parsed_destination": destination,
        "origin_missing": origin is None,
        "destination_missing": destination is None,
        "days_missing": not days_explicit,
    }


def resolve_trip_origin(
    *,
    parsed_origin: str | None,
    client_lat: float | None = None,
    client_lng: float | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    """Prefer explicit chat origin; else reverse-geocode browser coordinates."""
    if parsed_origin:
        return {"origin": parsed_origin, "source": "chat", "lat": None, "lng": None}
    if client_lat is None or client_lng is None:
        return {"origin": None, "source": None, "lat": None, "lng": None}
    try:
        from rv_tools.weather import reverse_geocode

        geo = reverse_geocode(float(client_lat), float(client_lng), language=lang)
    except Exception:  # noqa: BLE001
        geo = None
    if geo and geo.get("place"):
        place = normalize_place(str(geo["place"])) or str(geo["place"])
        return {
            "origin": place,
            "source": "geolocation",
            "lat": float(client_lat),
            "lng": float(client_lng),
            "display_name": geo.get("display_name"),
        }
    # Coords known but reverse failed — still usable as a Routes address
    label = f"{float(client_lat):.5f}, {float(client_lng):.5f}"
    return {
        "origin": label,
        "source": "geolocation_coords",
        "lat": float(client_lat),
        "lng": float(client_lng),
    }
