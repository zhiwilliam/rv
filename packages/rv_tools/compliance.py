"""Phase 3 legal-sensitive capabilities: immigration_stay + health_insurance.

Rules are curated summaries pointing at official sources — never absolute legal advice.
Every answer includes disclaimer + source_class; Fixed promotion is forbidden here.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

DISCLAIMER = (
    "本结果仅为规划辅助摘要，不构成法律或保险意见。"
    "入境许可、停留天数与强制保险以边境官员裁定及官方最新规定为准；"
    "出行前请自行核验政府网站，并在需要时咨询持牌顾问。"
)

# Official domains we are allowed to cite at high weight (source_class=official)
OFFICIAL_DOMAINS = (
    "canada.ca",
    "cbsa-asfc.gc.ca",
    "travel.gc.ca",
    "cic.gc.ca",
    "ircc.gc.ca",
    "cbp.gov",
    "travel.state.gov",
    "uscis.gov",
    "tsa.gov",
)

# --- curated rule rows (audited summaries; refresh dates matter) ---

_IMMIGRATION_RULES: list[dict[str, Any]] = [
    {
        "id": "us_citizen_land_to_ca",
        "from_country": "US",
        "to_country": "CA",
        "traveler_status": "us_citizen",
        "mode": "land",
        "entry_documents": ["passport_book_or_card", "enhanced_drivers_license_or_nexus"],
        "max_stay_days": {
            "value": None,
            "typical_note": "游客身份常见最长约 6 个月，非保证，由边境官员裁定",
            "certainty": "uncertain",
        },
        "vehicle_import_or_touring_rules": {
            "summary": "美牌 RV 临时入境加拿大通常需有效登记与责任险；停留常限数月，勿假定可长期存放",
            "certainty": "medium",
        },
        "mandatory_insurance_if_any": {
            "auto_liability": "likely_required",
            "health": "not_universal",
        },
        "passport_buffer_months": 0,
        "notes": "陆路进入加拿大的美国公民一般不使用 eTA（eTA 主要针对空中入境）。",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://www.cbsa-asfc.gc.ca/travel-voyage/iv-vf-eng.html",
                "title": "CBSA — Travellers",
            },
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://travel.gc.ca/returning/travelling/advice",
                "title": "Travel.gc.ca — advice",
            },
        ],
        "audited_at": "2026-09-23",
    },
    {
        "id": "cn_passport_air_to_ca",
        "from_country": "CN",
        "to_country": "CA",
        "traveler_status": "foreign_visitor",
        "mode": "air",
        "entry_documents": ["passport", "eTA_or_visa_depending_on_status"],
        "max_stay_days": {
            "value": None,
            "typical_note": "依签证/eTA 类别与边境裁定；常见游客停留上限约 6 个月但非保证",
            "certainty": "uncertain",
        },
        "vehicle_import_or_touring_rules": {
            "summary": "空中入境通常不涉及自驾临时进口；若随后租车/提车另查省级与保险要求",
            "certainty": "low",
        },
        "mandatory_insurance_if_any": {
            "auto_liability": "if_driving",
            "health": "recommended_not_always_mandatory",
        },
        "passport_buffer_months": 6,
        "notes": "中国护照持有人赴加常见路径为签证或 eTA（视身份）；须核验 IRCC 个人资格。",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada.html",
                "title": "IRCC — Visit Canada",
            },
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada/eta.html",
                "title": "IRCC — eTA",
            },
        ],
        "audited_at": "2026-09-23",
    },
    {
        "id": "ca_resident_land_to_us",
        "from_country": "CA",
        "to_country": "US",
        "traveler_status": "ca_citizen_or_pr",
        "mode": "land",
        "entry_documents": ["passport_or_trusted_traveler", "pr_card_if_permanent_resident"],
        "max_stay_days": {
            "value": None,
            "typical_note": "B-1/B-2 等身份常见最长约 6 个月，由 CBP 裁定，非保证",
            "certainty": "uncertain",
        },
        "vehicle_import_or_touring_rules": {
            "summary": "加牌车辆临时进入美国通常需登记与保险；长期停留/出售另有规则",
            "certainty": "medium",
        },
        "mandatory_insurance_if_any": {
            "auto_liability": "state_dependent",
            "health": "not_universal",
        },
        "passport_buffer_months": 0,
        "notes": "陆路进入美国请确认护照/NEXUS 与 PR 卡有效期。",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://www.cbp.gov/travel/us-citizens/know-before-you-go",
                "title": "CBP — Know Before You Go",
            },
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://travel.state.gov/content/travel/en/international-travel/before-you-go.html",
                "title": "travel.state.gov — Before You Go",
            },
        ],
        "audited_at": "2026-09-23",
    },
]

_INSURANCE_RULES: list[dict[str, Any]] = [
    {
        "id": "ca_auto_liability_visitor",
        "country": "CA",
        "kind": "auto_liability",
        "mandatory": "likely_required_to_drive",
        "summary": "在加拿大驾驶通常需要符合各省最低责任险；跨境美保单未必自动覆盖，需向承保方确认批单。",
        "medical_evacuation": "unknown",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://www.canada.ca/en/services/transport/driving.html",
                "title": "Canada.ca — Driving",
            }
        ],
        "audited_at": "2026-09-23",
    },
    {
        "id": "ca_health_visitor",
        "country": "CA",
        "kind": "health_travel",
        "mandatory": "not_universal_entry_requirement",
        "summary": "加拿大各省公共医保一般不覆盖短期访客；强烈建议旅行医疗险，但通常不是统一的全国入境硬性证明。",
        "medical_evacuation": "policy_dependent",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://travel.gc.ca/travelling/health-safety/insurance",
                "title": "Travel.gc.ca — Travel insurance",
            }
        ],
        "audited_at": "2026-09-23",
    },
    {
        "id": "us_auto_liability_visitor",
        "country": "US",
        "kind": "auto_liability",
        "mandatory": "state_minimum_required_to_drive",
        "summary": "美国各州对机动车责任险有最低要求；跨境加保单需确认是否获认可。",
        "medical_evacuation": "unknown",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://www.usa.gov/motor-vehicle-insurance",
                "title": "USA.gov — Motor vehicle insurance",
            }
        ],
        "audited_at": "2026-09-23",
    },
    {
        "id": "us_health_visitor",
        "country": "US",
        "kind": "health_travel",
        "mandatory": "not_universal_entry_requirement",
        "summary": "美国无统一的全国入境强制旅行医疗险；访客医疗费用自负，建议购买含急救撤离的旅行险。",
        "medical_evacuation": "policy_dependent",
        "sources": [
            {
                "type": "official_web",
                "source_class": "official",
                "url": "https://travel.state.gov/content/travel/en/international-travel/before-you-go/your-health-abroad.html",
                "title": "travel.state.gov — Your Health Abroad",
            }
        ],
        "audited_at": "2026-09-23",
    },
]


def _parse_day(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _norm_cc(value: Any) -> str:
    return str(value or "").strip().upper()[:2]


def _match_immigration(
    from_cc: str,
    to_cc: str,
    traveler_status: str,
    mode: str,
) -> dict[str, Any] | None:
    status = (traveler_status or "").strip().lower() or "foreign_visitor"
    mode_l = (mode or "land").strip().lower()
    for row in _IMMIGRATION_RULES:
        if row["from_country"] != from_cc or row["to_country"] != to_cc:
            continue
        if row["mode"] != mode_l and mode_l != "any":
            # allow land rules when mode unspecified as land default already
            if not (mode_l in ("land", "any") and row["mode"] == "land"):
                if row["mode"] != mode_l:
                    continue
        if status in (row["traveler_status"], "any", ""):
            return row
        # soft match: foreign_visitor covers generic non-citizen cases
        if status == "foreign_visitor" and row["traveler_status"] == "foreign_visitor":
            return row
    # fallback: any row for corridor ignoring status
    for row in _IMMIGRATION_RULES:
        if row["from_country"] == from_cc and row["to_country"] == to_cc:
            if row["mode"] == mode_l or (mode_l in ("land", "any") and row["mode"] == "land"):
                return row
    return None


def immigration_stay_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Summarize entry / stay / vehicle rules for a border crossing (rule table).

    Args:
      from_country, to_country: ISO-ish CC (US, CA, CN, …)
      traveler_status: us_citizen | ca_citizen_or_pr | foreign_visitor | …
      mode: land | air (default land)
      trip_end_date: ISO date — passport expiry check
      passport_expiry: ISO date — optional
      has_visa_or_eta: bool | null — unknown → needs_user_input
      confirm_human: bool — user acknowledges disclaimer (gate)
      fetch_official: bool — pull whitelist page excerpts (default True when no rule row)
      demo_official: bool — seed URLs only, no HTTP
    """
    from_cc = _norm_cc(args.get("from_country") or args.get("from") or "US")
    to_cc = _norm_cc(args.get("to_country") or args.get("to") or "CA")
    traveler_status = str(args.get("traveler_status") or "foreign_visitor")
    mode = str(args.get("mode") or "land")
    confirm_human = bool(args.get("confirm_human") or args.get("human_confirmed"))

    row = _match_immigration(from_cc, to_cc, traveler_status, mode)

    fetch_official = args.get("fetch_official")
    if fetch_official is None:
        fetch_official = row is None
    demo_official = bool(args.get("demo_official") or args.get("demo"))

    followups: list[str] = []
    hard_blocks: list[str] = []
    field_status: dict[str, str] = {}

    passport_expiry = _parse_day(args.get("passport_expiry"))
    trip_end = _parse_day(args.get("trip_end_date") or args.get("approx_date"))
    buffer_months = int((row or {}).get("passport_buffer_months") or 0)

    if passport_expiry and trip_end:
        # rough month buffer using days
        need_until = trip_end + timedelta(days=max(0, buffer_months) * 30)
        if passport_expiry < trip_end:
            hard_blocks.append("证件在行程结束前过期")
            field_status["passport_validity"] = "blocked"
        elif buffer_months and passport_expiry < need_until:
            followups.append(
                f"护照有效期可能不足目的地常见缓冲（约 {buffer_months} 个月），请对照官方要求"
            )
            field_status["passport_validity"] = "uncertain"
        else:
            field_status["passport_validity"] = "found"
    else:
        followups.append("请提供护照有效期与行程结束日，以便检查证件缓冲")
        field_status["passport_validity"] = "unknown"

    has_visa = args.get("has_visa_or_eta")
    if has_visa is None and row and "eTA_or_visa_depending_on_status" in (
        row.get("entry_documents") or []
    ):
        followups.append("请确认是否已持有有效签证或 eTA（视个人身份）")
        field_status["entry_documents"] = "needs_user_input"
    elif has_visa is False and row and "eTA_or_visa_depending_on_status" in (
        row.get("entry_documents") or []
    ):
        hard_blocks.append("目的地可能要求签证/eTA，但用户标记为未持有")
        field_status["entry_documents"] = "blocked"
    else:
        field_status["entry_documents"] = "found" if row else "unknown"

    if row is None:
        status = "partial"
        answers: dict[str, Any] = {
            "entry_documents": [],
            "max_stay_days": {
                "value": None,
                "note": f"规则表暂无 {from_cc}→{to_cc}（{mode}）条目，需官方源检索",
                "certainty": "unknown",
            },
            "vehicle_import_or_touring_rules": {
                "summary": "未知 — 建议 Search/Web 官方源",
                "certainty": "unknown",
            },
            "mandatory_insurance_if_any": {},
            "corridor": {"from": from_cc, "to": to_cc, "mode": mode},
            "rule_id": None,
            "sources": [],
        }
        field_status.update(
            {
                "entry_documents": field_status.get("entry_documents", "unknown"),
                "max_stay_days": "unknown",
                "vehicle_import_or_touring_rules": "unknown",
                "mandatory_insurance_if_any": "unknown",
            }
        )
        followups.append("触发 official-source Web 检索以补全边境规则")
    else:
        answers = {
            "entry_documents": list(row["entry_documents"]),
            "max_stay_days": dict(row["max_stay_days"]),
            "vehicle_import_or_touring_rules": dict(row["vehicle_import_or_touring_rules"]),
            "mandatory_insurance_if_any": dict(row["mandatory_insurance_if_any"]),
            "corridor": {"from": from_cc, "to": to_cc, "mode": mode},
            "traveler_status": traveler_status,
            "rule_id": row["id"],
            "notes": row.get("notes"),
            "sources": list(row.get("sources") or []),
            "audited_at": row.get("audited_at"),
        }
        field_status.setdefault("entry_documents", "found")
        field_status["max_stay_days"] = row["max_stay_days"].get("certainty", "uncertain")
        if field_status["max_stay_days"] == "uncertain":
            field_status["max_stay_days"] = "uncertain"
        field_status["vehicle_import_or_touring_rules"] = row["vehicle_import_or_touring_rules"].get(
            "certainty", "partial"
        )
        # normalize certainty labels to found|partial|uncertain
        for k in ("vehicle_import_or_touring_rules",):
            c = field_status[k]
            if c == "medium":
                field_status[k] = "found"
            elif c == "low":
                field_status[k] = "partial"
        field_status["mandatory_insurance_if_any"] = "partial"

    # Official web fallback (whitelist only)
    web_fallback: dict[str, Any] | None = None
    if fetch_official:
        from rv_tools.official_web import official_web_lookup_tool

        web = official_web_lookup_tool(
            "official_web_lookup",
            {
                "capability": "immigration_stay",
                "from_country": from_cc,
                "to_country": to_cc,
                "mode": mode,
                "fetch": not demo_official,
                "demo": demo_official,
                "max_urls": 2,
            },
        )
        web_answers = web.get("answers") or {}
        web_fallback = web_answers
        pages = web_answers.get("pages") or []
        # Merge official pages into sources (dedupe by url)
        existing = {(s.get("url") or "") for s in (answers.get("sources") or [])}
        merged = list(answers.get("sources") or [])
        for p in pages:
            if not p.get("ok"):
                continue
            u = p.get("final_url") or p.get("url")
            if not u or u in existing:
                continue
            existing.add(u)
            merged.append(
                {
                    "type": "official_web",
                    "source_class": "official",
                    "url": u,
                    "title": p.get("title"),
                    "excerpt": p.get("excerpt"),
                    "retrieved": bool(p.get("retrieved")),
                }
            )
        answers["sources"] = merged
        answers["browse_hints"] = web_answers.get("browse_hints")
        if pages and any(p.get("ok") for p in pages):
            field_status["official_web"] = "found"
            # Soft-lift unknown vehicle/stay fields to uncertain when we have official pages
            for k in ("max_stay_days", "vehicle_import_or_touring_rules", "entry_documents"):
                if field_status.get(k) == "unknown":
                    field_status[k] = "uncertain"
        else:
            field_status["official_web"] = "unknown"
        if web_answers.get("rejected_urls"):
            followups.append(
                "已拒绝非官方域名: " + ", ".join(web_answers["rejected_urls"][:3])
            )

    if hard_blocks:
        status = "blocked"
    elif any(v == "needs_user_input" for v in field_status.values()):
        status = "needs_human"
    elif row is None:
        status = "partial"
    else:
        status = "ok" if confirm_human else "partial"

    answers.update(
        {
            "risk_level": "legal_sensitive",
            "disclaimer": DISCLAIMER,
            "human_confirmation_required": True,
            "human_confirmed": confirm_human,
            "hard_blocks": hard_blocks,
            "followups_suggested": followups,
            "status": status,
            "promotion_policy": "never_auto_fixed",
            "official_domain_whitelist": list(OFFICIAL_DOMAINS),
            "web_fallback": web_fallback,
        }
    )

    return {
        "answers": answers,
        "field_status": field_status,
        "evidence_ids": [],
        "status": status,
    }


def health_insurance_tool(_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """
    Check mandatory / recommended insurance against curated country rules.

    Args:
      countries: list[str] or country: str — destinations to check
      policy_countries: regions user's policy covers (optional)
      policy_start, policy_end: ISO dates (optional)
      trip_start, trip_end: ISO dates (optional)
      has_auto_liability: bool | null
      has_travel_medical: bool | null
      confirm_human: bool
      fetch_official: bool — whitelist page excerpts
      demo_official: bool
    """
    countries_raw = args.get("countries") or args.get("country") or ["CA"]
    if isinstance(countries_raw, str):
        countries = [_norm_cc(countries_raw)]
    else:
        countries = [_norm_cc(c) for c in countries_raw if c]

    confirm_human = bool(args.get("confirm_human") or args.get("human_confirmed"))
    fetch_official = bool(args.get("fetch_official"))
    demo_official = bool(args.get("demo_official") or args.get("demo"))
    policy_countries = {
        _norm_cc(c) for c in (args.get("policy_countries") or []) if c
    }
    trip_start = _parse_day(args.get("trip_start"))
    trip_end = _parse_day(args.get("trip_end"))
    policy_start = _parse_day(args.get("policy_start"))
    policy_end = _parse_day(args.get("policy_end"))

    checks: list[dict[str, Any]] = []
    followups: list[str] = []
    hard_blocks: list[str] = []
    field_status: dict[str, str] = {}

    for cc in countries:
        rows = [r for r in _INSURANCE_RULES if r["country"] == cc]
        if not rows:
            checks.append(
                {
                    "country": cc,
                    "status": "unknown",
                    "summary": "规则表无此国家条目",
                }
            )
            followups.append(f"补全 {cc} 强制保险官方源检索")
            field_status[f"insurance_{cc}"] = "unknown"
            continue

        for row in rows:
            covered = not policy_countries or cc in policy_countries
            date_ok = True
            if trip_start and trip_end and policy_start and policy_end:
                date_ok = policy_start <= trip_start and policy_end >= trip_end
            elif trip_start or trip_end:
                followups.append("请提供保单起止日以校验与行程交集")
                date_ok = False

            kind = row["kind"]
            user_flag = None
            if kind == "auto_liability":
                user_flag = args.get("has_auto_liability")
            elif kind == "health_travel":
                user_flag = args.get("has_travel_medical")

            gap = None
            if user_flag is False:
                if "required" in str(row["mandatory"]):
                    gap = "missing_required_or_likely_required"
                    if "required_to_drive" in str(row["mandatory"]):
                        hard_blocks.append(f"{cc} 驾驶相关责任险可能缺失")
                else:
                    gap = "recommended_missing"
                    followups.append(f"建议为 {cc} 配置旅行医疗/撤离保障")
            elif user_flag is None:
                gap = "unknown_coverage"
                followups.append(f"请确认是否已有覆盖 {cc} 的 {kind} 保单")
            elif not covered:
                gap = "policy_geo_gap"
                followups.append(f"保单覆盖地域似乎不含 {cc}")
            elif not date_ok and policy_start and policy_end:
                gap = "policy_date_gap"
                followups.append(f"保单日期可能未覆盖 {cc} 行程窗口")

            st = "found"
            if gap in ("missing_required_or_likely_required", "policy_geo_gap", "policy_date_gap"):
                st = "partial" if "likely" in str(row["mandatory"]) else "blocked"
            elif gap in ("recommended_missing", "unknown_coverage"):
                st = "partial"

            checks.append(
                {
                    "country": cc,
                    "kind": kind,
                    "mandatory": row["mandatory"],
                    "summary": row["summary"],
                    "medical_evacuation": row.get("medical_evacuation"),
                    "gap": gap,
                    "sources": list(row.get("sources") or []),
                    "audited_at": row.get("audited_at"),
                    "status": st,
                }
            )
            field_status[f"{cc}_{kind}"] = (
                "needs_user_input"
                if gap == "unknown_coverage"
                else ("blocked" if st == "blocked" else ("partial" if st == "partial" else "found"))
            )

    web_fallback: dict[str, Any] | None = None
    if fetch_official or any(c.get("status") == "unknown" for c in checks):
        from rv_tools.official_web import official_web_lookup_tool

        # One lookup per destination country
        all_pages: list[dict[str, Any]] = []
        browse_hints = None
        for cc in countries:
            web = official_web_lookup_tool(
                "official_web_lookup",
                {
                    "capability": "health_insurance",
                    "to_country": cc,
                    "fetch": not demo_official,
                    "demo": demo_official,
                    "max_urls": 2,
                },
            )
            wa = web.get("answers") or {}
            all_pages.extend(wa.get("pages") or [])
            browse_hints = browse_hints or wa.get("browse_hints")
        web_fallback = {"pages": all_pages, "browse_hints": browse_hints}
        if any(p.get("ok") for p in all_pages):
            field_status["official_web"] = "found"
        else:
            field_status["official_web"] = "unknown"

    if hard_blocks:
        status = "blocked"
    elif any(v == "needs_user_input" for v in field_status.values()):
        status = "needs_human"
    elif any(c.get("status") == "partial" for c in checks):
        status = "partial"
    else:
        status = "ok" if confirm_human else "partial"

    answers = {
        "checks": checks,
        "countries": countries,
        "risk_level": "legal_sensitive",
        "disclaimer": DISCLAIMER,
        "human_confirmation_required": True,
        "human_confirmed": confirm_human,
        "hard_blocks": hard_blocks,
        "followups_suggested": followups,
        "status": status,
        "promotion_policy": "never_auto_fixed",
        "official_domain_whitelist": list(OFFICIAL_DOMAINS),
        "note": "车辆责任险与旅行医保分字段，勿混为一谈",
        "web_fallback": web_fallback,
    }
    return {
        "answers": answers,
        "field_status": field_status,
        "evidence_ids": [],
        "status": status,
    }
