"""User-selectable zh / en strings for UI, CLI, and itinerary text."""

from __future__ import annotations

from typing import Any

SUPPORTED = ("zh", "en")

_STRINGS: dict[str, dict[str, str]] = {
    "app_title": {
        "zh": "RV 旅行规划 · Google 地图",
        "en": "RV Travel Planner · Google Map",
    },
    "app_meta": {
        "zh": "真实底图 · 路线 / 避让区 / 营地标注",
        "en": "Live map · route / avoids / camps",
    },
    "chat_label": {"zh": "对话", "en": "Chat"},
    "map_label": {"zh": "Google 地图", "en": "Google Map"},
    "send": {"zh": "发送", "en": "Send"},
    "btn_plan": {"zh": "旧版 /plan", "en": "Legacy /plan"},
    "btn_trip": {"zh": "多伦多→千岛湖", "en": "Toronto→Thousand Islands"},
    "dl_pdf": {"zh": "下载 PDF", "en": "Download PDF"},
    "dl_gpx": {"zh": "下载 GPX", "en": "Download GPX"},
    "dl_geojson": {"zh": "下载 GeoJSON", "en": "Download GeoJSON"},
    "tb_title": {"zh": "任务编排", "en": "Task board"},
    "tb_pending": {"zh": "待办", "en": "Pending"},
    "tb_running": {"zh": "进行中", "en": "Running"},
    "tb_ok": {"zh": "完成", "en": "Done"},
    "tb_failed": {"zh": "失败", "en": "Failed"},
    "tb_paused": {"zh": "暂停", "en": "Paused"},
    "tb_cancelled": {"zh": "取消", "en": "Cancelled"},
    "btn_replan": {"zh": "改线", "en": "Replan"},
    "btn_services": {"zh": "沿途补给", "en": "Services"},
    "btn_events": {"zh": "当地事件", "en": "Events"},
    "btn_resume": {"zh": "继续（登录后）", "en": "Resume (after login)"},
    "mode_select": {"zh": "点选营地", "en": "Pick camp"},
    "mode_avoid": {"zh": "画避让区", "en": "Draw avoid"},
    "clear_draft": {"zh": "清除草稿", "en": "Clear draft"},
    "commit_avoid": {"zh": "提交避让区", "en": "Commit avoid"},
    "placeholder": {
        "zh": "输入行程，或 /plan /trip /lang en …",
        "en": "Describe a trip, or /plan /trip /lang zh …",
    },
    "mode_select_hint": {
        "zh": "模式：点击营地标记 → 设为过夜偏好并改线",
        "en": "Mode: click a camp marker → prefer overnight & replan",
    },
    "mode_avoid_hint": {
        "zh": "模式：连点画避让区（≥3 点）→ 提交后自动改线",
        "en": "Mode: click ≥3 points for an avoid polygon → commit to replan",
    },
    "lang_switched": {
        "zh": "已切换为中文。",
        "en": "Language set to English.",
    },
    "trip_title": {
        "zh": "{days} 日行程：{origin} → {destination}",
        "en": "{days}-day trip: {origin} → {destination}",
    },
    "day_header": {"zh": "第 {n} 天 · {label}", "en": "Day {n} · {label}"},
    "drive": {"zh": "驾驶约 {hours} 小时 / {km} km", "en": "Drive ~{hours} h / {km} km"},
    "overnight": {"zh": "过夜建议", "en": "Overnight picks"},
    "attractions": {"zh": "景点 / 探索", "en": "Attractions / explore"},
    "events": {"zh": "游行 / 活动 / 节庆", "en": "Parades / events / festivals"},
    "meals": {"zh": "餐饮选择", "en": "Meal options"},
    "lunch": {"zh": "午餐", "en": "Lunch"},
    "dinner": {"zh": "晚餐", "en": "Dinner"},
    "itinerary_title": {"zh": "行程安排", "en": "Itinerary"},
    "itinerary_empty": {
        "zh": "生成行程后，将在此显示每日景点、午餐/晚餐与过夜安排，可勾选后重新排线。",
        "en": "After you generate a trip, daily sights, lunch/dinner and overnight options appear here — check items to replan.",
    },
    "apply_selections": {"zh": "按勾选重新安排路线/时间", "en": "Reschedule route/time from checks"},
    "view_schedule": {"zh": "查看时间表", "en": "View schedule"},
    "schedule_title": {"zh": "完整行程时间表", "en": "Full day schedule"},
    "website": {"zh": "网站", "en": "Website"},
    "parking": {"zh": "停车", "en": "Parking"},
    "maps_link": {"zh": "地图", "en": "Maps"},
    "address": {"zh": "地址", "en": "Address"},
    "description": {"zh": "简介", "en": "About"},
    "fee": {"zh": "费用", "en": "Fee"},
    "availability": {"zh": "预订/空位", "en": "Booking / availability"},
    "profile_title": {"zh": "出行资料", "en": "Traveler profile"},
    "profile_identity": {"zh": "护照身份", "en": "Passport / identity"},
    "profile_local": {"zh": "本地居民（无需入境日）", "en": "Local resident (no entry date)"},
    "profile_entry": {"zh": "入境日期", "en": "Entry date"},
    "profile_start": {"zh": "行程开始", "en": "Trip start"},
    "profile_save": {"zh": "保存并记住", "en": "Save & remember"},
    "profile_reset": {"zh": "重置记忆", "en": "Reset memory"},
    "interest_hint": {
        "zh": "爱好（可点选修改；沿途检索会优先这些）：",
        "en": "Hobbies (tap to edit; along-route search prefers these):",
    },
    "profile_hint": {
        "zh": "问题会在对话框里逐个提出，请直接在输入框回答；我会记住你的答复。",
        "en": "Questions appear in chat one by one — reply in the box; answers are remembered.",
    },
    "select_hint": {
        "zh": "勾选加入行程；悬停看详情、费用与逗留时段。博物馆/游船/营地会检查可订性：无需预订的保留，需预订的仅保留有空位的。活动用具体起止；博物馆多为 2–3 小时；用餐约 1–1.5 小时。",
        "en": "Check to join; hover for details, fees & dwell. Museums/cruises/camps are availability-checked: keep no-booking stops and bookable ones that are available. Events use concrete windows; museums ~2–3 h; meals ~1–1.5 h.",
    },
    "services": {"zh": "RV 补给", "en": "RV services"},
    "weather": {"zh": "天气", "en": "Weather"},
    "risks": {"zh": "风险与提醒", "en": "Risks & notes"},
    "no_data": {"zh": "（暂无数据）", "en": "(none yet)"},
    "disclaimer_legal": {
        "zh": "跨境与保险信息仅为规划辅助，不构成法律意见。",
        "en": "Border/insurance notes are planning aids only — not legal advice.",
    },
    "help": {
        "zh": "命令：/lang zh|en · /trip · /profile · /reset · /plan · /replan · /services · /events · /immigration · /help",
        "en": "Commands: /lang zh|en · /trip · /profile · /reset · /plan · /replan · /services · /events · /immigration · /help",
    },
    "thinking_label": {
        "zh": "思考过程",
        "en": "Thinking",
    },
    "thinking_toggle": {
        "zh": "展开 / 收起",
        "en": "Show / hide",
    },
}


def normalize_lang(value: Any, default: str = "zh") -> str:
    if value is None:
        return default
    s = str(value).strip().lower().replace("_", "-")
    if s.startswith("zh") or s in ("cn", "chinese", "中文"):
        return "zh"
    if s.startswith("en") or s in ("english", "英文"):
        return "en"
    return default if default in SUPPORTED else "zh"


def t(key: str, lang: str = "zh", **kwargs: Any) -> str:
    lang = normalize_lang(lang)
    row = _STRINGS.get(key) or {}
    template = row.get(lang) or row.get("en") or row.get("zh") or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, ValueError):
            return template
    return template


def ui_bundle(lang: str = "zh") -> dict[str, str]:
    lang = normalize_lang(lang)
    keys = [
        "app_title",
        "app_meta",
        "chat_label",
        "map_label",
        "send",
        "btn_plan",
        "btn_trip",
        "btn_replan",
        "btn_services",
        "btn_events",
        "btn_resume",
        "dl_pdf",
        "dl_gpx",
        "dl_geojson",
        "tb_title",
        "tb_pending",
        "tb_running",
        "tb_ok",
        "tb_failed",
        "tb_paused",
        "tb_cancelled",
        "meals",
        "lunch",
        "dinner",
        "attractions",
        "events",
        "overnight",
        "services",
        "itinerary_title",
        "itinerary_empty",
        "apply_selections",
        "view_schedule",
        "schedule_title",
        "select_hint",
        "description",
        "address",
        "parking",
        "website",
        "maps_link",
        "fee",
        "availability",
        "profile_title",
        "profile_identity",
        "profile_local",
        "profile_entry",
        "profile_start",
        "profile_save",
        "profile_reset",
        "interest_hint",
        "profile_hint",
        "mode_select",
        "mode_avoid",
        "clear_draft",
        "commit_avoid",
        "placeholder",
        "mode_select_hint",
        "mode_avoid_hint",
        "help",
        "thinking_label",
        "thinking_toggle",
    ]
    return {k: t(k, lang) for k in keys}
