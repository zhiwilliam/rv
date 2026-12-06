"""Official-source web fallback for legal-sensitive capabilities (Phase 3).

Only whitelist government domains may be fetched or passed to L3 browse.
UGC / commercial pages are rejected (source_class=ugc) and never high-weight.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import httpx

from rv_tools.compliance import DISCLAIMER, OFFICIAL_DOMAINS

# Curated seed pages for corridors / topics (must stay on whitelist hosts)
_SEED_CATALOG: list[dict[str, Any]] = [
    {
        "capability": "immigration_stay",
        "from_country": "US",
        "to_country": "CA",
        "mode": "land",
        "url": "https://www.cbsa-asfc.gc.ca/travel-voyage/iv-vf-eng.html",
        "title": "CBSA — Travellers",
    },
    {
        "capability": "immigration_stay",
        "from_country": "US",
        "to_country": "CA",
        "mode": "any",
        "url": "https://travel.gc.ca/returning/travelling/advice",
        "title": "Travel.gc.ca — Travelling advice",
    },
    {
        "capability": "immigration_stay",
        "from_country": "CN",
        "to_country": "CA",
        "mode": "air",
        "url": "https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada.html",
        "title": "IRCC — Visit Canada",
    },
    {
        "capability": "immigration_stay",
        "from_country": "CN",
        "to_country": "CA",
        "mode": "any",
        "url": "https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada/eta.html",
        "title": "IRCC — eTA",
    },
    {
        "capability": "immigration_stay",
        "from_country": "CA",
        "to_country": "US",
        "mode": "land",
        "url": "https://www.cbp.gov/travel/us-citizens/know-before-you-go",
        "title": "CBP — Know Before You Go",
    },
    {
        "capability": "immigration_stay",
        "from_country": "CA",
        "to_country": "US",
        "mode": "any",
        "url": "https://travel.state.gov/content/travel/en/international-travel/before-you-go.html",
        "title": "travel.state.gov — Before You Go",
    },
    {
        "capability": "health_insurance",
        "to_country": "CA",
        "url": "https://travel.gc.ca/travelling/health-safety/insurance",
        "title": "Travel.gc.ca — Travel insurance",
    },
    {
        "capability": "health_insurance",
        "to_country": "CA",
        "url": "https://www.canada.ca/en/services/transport/driving.html",
        "title": "Canada.ca — Driving",
    },
    {
        "capability": "health_insurance",
        "to_country": "US",
        "url": "https://www.usa.gov/motor-vehicle-insurance",
        "title": "USA.gov — Motor vehicle insurance",
    },
    {
        "capability": "health_insurance",
        "to_country": "US",
        "url": "https://travel.state.gov/content/travel/en/international-travel/before-you-go/your-health-abroad.html",
        "title": "travel.state.gov — Your Health Abroad",
    },
]

# usa.gov is commonly official; allow it for insurance seeds
_EXTRA_OFFICIAL = ("usa.gov",)


def official_domains() -> tuple[str, ...]:
    return tuple(dict.fromkeys([*OFFICIAL_DOMAINS, *_EXTRA_OFFICIAL]))


def host_of(url: str) -> str | None:
    try:
        return (urlparse(url).hostname or "").lower() or None
    except Exception:  # noqa: BLE001
        return None


def is_official_host(host: str | None) -> bool:
    if not host:
        return False
    h = host.lower().lstrip(".")
    return any(h == d or h.endswith("." + d) for d in official_domains())


def is_official_url(url: str) -> bool:
    return is_official_host(host_of(url))


def classify_source_url(url: str) -> str:
    """Return source_class: official | ugc (never auto-Fixed for either here)."""
    return "official" if is_official_url(url) else "ugc"


def filter_official_urls(urls: list[str]) -> tuple[list[str], list[str]]:
    """Split into (allowed, rejected)."""
    allowed: list[str] = []
    rejected: list[str] = []
    for u in urls:
        if is_official_url(u):
            allowed.append(u)
        else:
            rejected.append(u)
    return allowed, rejected


def pick_seed_urls(
    *,
    capability: str,
    from_country: str | None = None,
    to_country: str | None = None,
    mode: str | None = None,
    max_urls: int = 3,
) -> list[dict[str, str]]:
    """Pick curated seed pages matching corridor/topic (already on whitelist)."""
    cap = (capability or "").strip()
    from_cc = (from_country or "").strip().upper()[:2] or None
    to_cc = (to_country or "").strip().upper()[:2] or None
    mode_l = (mode or "any").strip().lower()

    def collect(*, require_from: bool) -> list[tuple[int, dict[str, Any]]]:
        scored: list[tuple[int, dict[str, Any]]] = []
        for row in _SEED_CATALOG:
            if row.get("capability") != cap:
                continue
            score = 0
            if to_cc and row.get("to_country") == to_cc:
                score += 10
            elif row.get("to_country") and to_cc and row.get("to_country") != to_cc:
                continue
            if from_cc and row.get("from_country"):
                if row.get("from_country") == from_cc:
                    score += 5
                elif require_from:
                    continue
                # else: keep as weaker to_country-only fallback
            row_mode = (row.get("mode") or "any").lower()
            if mode_l in ("any", "") or row_mode in ("any", mode_l):
                score += 2 if row_mode == mode_l else 1
            else:
                continue
            if not is_official_url(row["url"]):
                continue
            scored.append((score, row))
        return scored

    scored = collect(require_from=True)
    if not scored and from_cc:
        scored = collect(require_from=False)
    scored.sort(key=lambda x: -x[0])
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for _, row in scored:
        u = row["url"]
        if u in seen:
            continue
        seen.add(u)
        out.append({"url": u, "title": row.get("title") or u})
        if len(out) >= max_urls:
            break
    return out


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_RE = re.compile(
    r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']',
    re.I,
)
_META_RE2 = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:name|property)=["\'](?:description|og:description)["\']',
    re.I,
)
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    t = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", t).strip()


def _excerpt_from_html(html: str, limit: int = 280) -> tuple[str | None, str | None]:
    title = None
    m = _TITLE_RE.search(html or "")
    if m:
        title = _strip_html(m.group(1))[:200] or None
    desc = None
    for rx in (_META_RE, _META_RE2):
        dm = rx.search(html or "")
        if dm:
            desc = _strip_html(dm.group(1))
            break
    if not desc:
        # crude first paragraph-ish text
        body = _strip_html(
            re.sub(
                r"<(?:script|style)[^>]*>.*?</(?:script|style)>",
                "",
                html or "",
                flags=re.I | re.S,
            )
        )
        desc = body[:limit] if body else None
    if desc and len(desc) > limit:
        desc = desc[: limit - 1] + "…"
    return title, desc


def fetch_official_page(url: str, *, timeout: float = 20.0) -> dict[str, Any]:
    """HTTP GET a single whitelist URL; reject others without requesting."""
    if not is_official_url(url):
        return {
            "url": url,
            "ok": False,
            "source_class": "ugc",
            "error": "rejected_non_official_domain",
            "host": host_of(url),
        }
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(url, headers={"User-Agent": "rv-planner-compliance/0.1 (+official-whitelist)"})
            # After redirects, enforce whitelist again
            final = str(r.url)
            if not is_official_url(final):
                return {
                    "url": url,
                    "final_url": final,
                    "ok": False,
                    "source_class": "ugc",
                    "error": "redirected_off_whitelist",
                    "host": host_of(final),
                }
            title, excerpt = _excerpt_from_html(r.text)
            return {
                "url": url,
                "final_url": final,
                "ok": r.status_code < 400,
                "http_status": r.status_code,
                "title": title,
                "excerpt": excerpt,
                "source_class": "official",
                "type": "official_web",
                "retrieved": True,
            }
    except httpx.HTTPError as exc:
        return {
            "url": url,
            "ok": False,
            "source_class": "official",
            "error": f"network: {exc}",
            "retrieved": False,
        }


def official_web_lookup_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Resolve official seed URLs and optionally fetch title/excerpt.

    Args:
      capability: immigration_stay | health_insurance
      from_country, to_country, mode: corridor filters
      urls: optional extra URLs (non-whitelist rejected)
      fetch: bool — HTTP fetch (default True)
      max_urls: int
      demo: bool — return seed metadata without network
    """
    capability = str(args.get("capability") or "immigration_stay")
    from_cc = args.get("from_country") or args.get("from")
    to_cc = args.get("to_country") or args.get("to") or args.get("country")
    mode = args.get("mode")
    max_urls = min(int(args.get("max_urls") or 3), 5)
    fetch = args.get("fetch")
    if fetch is None:
        fetch = not bool(args.get("demo"))
    demo = bool(args.get("demo"))

    seeds = pick_seed_urls(
        capability=capability,
        from_country=str(from_cc) if from_cc else None,
        to_country=str(to_cc) if to_cc else None,
        mode=str(mode) if mode else None,
        max_urls=max_urls,
    )

    extra = args.get("urls") or args.get("seed_urls") or []
    if isinstance(extra, str):
        extra = [extra]
    allowed_extra, rejected = filter_official_urls([str(u) for u in extra])

    url_rows: list[dict[str, str]] = list(seeds)
    seen = {r["url"] for r in url_rows}
    for u in allowed_extra:
        if u not in seen:
            url_rows.append({"url": u, "title": u})
            seen.add(u)
        if len(url_rows) >= max_urls:
            break

    pages: list[dict[str, Any]] = []
    if demo or not fetch:
        for row in url_rows:
            pages.append(
                {
                    "url": row["url"],
                    "title": row.get("title"),
                    "ok": True,
                    "source_class": "official",
                    "type": "official_web",
                    "retrieved": False,
                    "mode": "seed_only",
                }
            )
    else:
        for row in url_rows:
            pages.append(fetch_official_page(row["url"]))

    ok_pages = [p for p in pages if p.get("ok")]
    browse_hints = {
        "seed_url": (ok_pages[0].get("final_url") or ok_pages[0].get("url")) if ok_pages else None,
        "allowed_domains": list(official_domains()),
        "prefer_official_sources": True,
    }

    return {
        "answers": {
            "capability": capability,
            "pages": pages,
            "count": len(ok_pages),
            "rejected_urls": rejected,
            "browse_hints": browse_hints,
            "risk_level": "legal_sensitive",
            "disclaimer": DISCLAIMER,
            "promotion_policy": "never_auto_fixed",
            "source_class_policy": "ugc_never_fixed_official_high_weight_only",
        },
        "field_status": {
            "official_web": "found" if ok_pages else "unknown",
        },
        "status": "ok" if ok_pages else "partial",
    }
