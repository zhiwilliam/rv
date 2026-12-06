# RV 旅游规划智能体 — 工程进度

> 对照 `RV_Travel_Planner_Dev_Spec.md`（当前 v0.7）跟踪实现。  
> 状态：`未开始` | `进行中` | `已完成` | `阻塞`

**更新：** 2026-09-23

---

## 总览

| 阶段 | 状态 | 说明 |
|------|------|------|
| Phase 0 地基 | 已完成 | schemas/runtime/llm/三层骨架/UI U0 |
| Phase 1 垂直闭环 | 已完成 | live 打分 + 预订日期 demo；overnight 误判已修 |
| Phase 2 RV 与事件 | 已完成 | 补给/事件/画布/改线/must_stop/LLM 过夜；Ticketmaster 可选 live |
| Phase 3 跨境合规 | 已完成 | 规则表+官方 Web 白名单兜底+CP2；场景 S2/S4/S5 可后续加深 |
| Phase 4 硬化 | 已完成 | 验收包+插件脚手架+Fixed 晋升+并行 Runtime |

### 用户 Checkpoint

| 节点 | 状态 | 目标阶段 |
|------|------|----------|
| Checkpoint 1 登录恢复 | 已完成 | `rv checkpoint1` 通过（pause→模拟登录→resume→ok） |
| Checkpoint 2 画布改线 | 已完成 | `rv checkpoint2`（避让+点选+demo 改线）；报告 `artifacts/checkpoints/CP2_*.md` |
| Checkpoint 3 验收包 PDF/GPX | 已完成 | `rv checkpoint3` / `rv acceptance-report`；`artifacts/acceptance/` |

---

## Phase 0 清单

| ID | 项 | 状态 | 备注 |
|----|----|------|------|
| P0-01 | `schemas/v1` JSON Schema | 已完成 | |
| P0-02 | `rv_contracts` | 已完成 | |
| P0-03 | `rv_llm` | 已完成 | |
| P0-04 | `rv_runtime` | 已完成 | |
| P0-05 | `rv_prompts` | 已完成 | |
| P0-06 | `rv_memory` | 已完成 | |
| P0-07 | `rv_agent_web` | 已完成 | 截图差分 + 登录暂停保持浏览器 |
| P0-08 | `rv_agent_search` | 已完成 | |
| P0-09 | `rv_agent_planner` | 已完成 | |
| P0-10 | `apps/rv_host` CLI | 已完成 | |
| P0-11 | `tests/reuse` | 已完成 | |
| P0-12 | Web UI U0 | 已完成 | `rv ui` → http://127.0.0.1:8787 |

---

## Phase 1 清单

| ID | 项 | 状态 | 备注 |
|----|----|------|------|
| P1-01 | Open-Meteo weather tool | 已完成 | `rv_tools.weather` |
| P1-02 | Web pause_for_login + resume | 已完成 | SessionRegistry 保活浏览器 |
| P1-03 | Checkpoint1 测试登录页 | 已完成 | `/demo/login` → `/demo/home` |
| P1-04 | Playwright 真机联调 Checkpoint1 | 已完成 | `rv checkpoint1`；报告 `artifacts/checkpoints/CP1_*.md` |
| P1-05 | route_maps (Google) | 已完成 | Directions→Routes API v2；GPX；密钥在 `.env` |
| P1-06 | 场景 S1/S3/S6/S7 | 已完成 | S7≈CP1；S6=`reserve-demo`；S1 路线+天气 |
| P1-07 | 过夜偏好 + LLM 编排日切分/停靠检索 | 已完成 | 不硬编码站距；Places 参数由 AI 填写 |
| P1-08 | iOverlander 本地导出索引检索 | 已完成 | 无公开 API；个人 GPX/CSV → `ioverlander_search` |
| P1-09 | Places/RIDB + iOverlander 合并打分 | 已完成 | `overnight_candidates`；`rv demo-overnight` |
| P1-10 | L3 WebAgent 强化 | 已完成 | 外置提示词；extract/navigate/press_key；L0+L1+L2 验效；`rv browse` |
| P1-11 | L3 子目标 TaskGraph + 控件技能记忆 | 已完成 | subgoal 图/replan；date/cookie skill；成功蒸馏 playbook |
| P1-12 | 营地预订日期控件（S6） | 已完成 | `/demo/reserve` + `rv reserve-demo`；双日期 DOM 填入 |
| P1-13 | RIDB 联邦营地工具 | 已完成 | `ridb_search`；需 `RIDB_API_KEY`（可选） |
| P1-14 | Search→Web browse 贯通 | 已完成 | Host 注入 `browse=web.run`；`rv search-demo` |
| P1-15 | iOverlander 在线代查+导出 | 已完成 | `ioverlander_live`；登录暂停；GPX/CSV/评论设施字段；`rv ioverlander-near` |
| P1-16 | live 导出并入过夜打分 | 已完成 | JSON 进本地索引；wildlife 误判已修 |

---

## Phase 2 清单

| ID | 项 | 状态 | 备注 |
|----|----|------|------|
| P2-01 | `rv_services` 走廊补给 | 已完成 | demo fixtures + Places 走廊检索；`rv demo-services` |
| P2-02 | `local_events` 当地事件 | 已完成 | demo fixtures + Ticketmaster Discovery；`rv demo-events [--live]` |
| P2-03 | 画布 U2 避让多边形 | 已完成 | `/api/canvas/annotate` + SVG 画布；`rv demo-canvas` |
| P2-04 | 画布 U2 营地点选 | 已完成 | `select_overnight` → preferred_stop + replan_log |
| P2-05 | 标注驱动 L1 replan 联调 | 已完成 | `route_replan` via 途经点；标注后自动改线；`rv demo-replan` / `/replan` |
| P2-06 | 按日补给 must_stop_before | 已完成 | `tank_plan` 水量/排污/燃油模型；`rv demo-services` |
| P2-07 | 过夜 LLM 软重排+理由 | 已完成 | 硬过滤后 `use_llm`；`rv demo-overnight --llm`；`/overnight llm` |

---

## Phase 3 清单

| ID | 项 | 状态 | 备注 |
|----|----|------|------|
| P3-01 | `immigration_stay` 规则表 | 已完成 | 美加走廊摘要；disclaimer + 人工确认闸门；`rv demo-compliance` |
| P3-02 | `health_insurance` 规则表 | 已完成 | 车责/旅行医疗分字段；缺口追问；`/insurance` |
| P3-03 | Checkpoint 2 一键脚本 | 已完成 | `rv checkpoint2`；预置走廊+2 营地；报告 CP2_*.md |
| P3-04 | 官方源 Web 兜底检索 | 已完成 | `official_web_lookup`；UGC 拒绝；Search 注入白名单 browse |

---

## Phase 4 清单

| ID | 项 | 状态 | 备注 |
|----|----|------|------|
| P4-01 | 全场景验收报告 Markdown | 已完成 | `rv acceptance-report`；覆盖 S1–S8 |
| P4-02 | GPX / GeoJSON 样例导出 | 已完成 | `trip_export`；轨迹+补给/营地航点 |
| P4-03 | PDF + Checkpoint 3 | 已完成 | `rv checkpoint3`；报告 `CP3_*.md` |
| P4-04 | 并行 DAG / 插件脚手架 | 已完成 | Runtime `max_parallel`；`rv plugin-new` / `plugin-list` |
| P4-05 | Fixed 晋升审批工作流 | 已完成 | `rv memory-promote` nominate/list/approve/reject；Gate 拦 UGC/法律 |

---

## 变更日志

| 日期 | 内容 |
|------|------|
| 2026-09-21 | Phase 0 monorepo；Ollama 装至 D:；拉取 qwen2.5vl:7b |
| 2026-09-21 | Web UI U0；weather tool；登录 pause/resume；Checkpoint1 假登录页 |
| 2026-09-21 | Playwright 安装；`rv checkpoint1` 通过 |
| 2026-09-21 | Google Maps Directions + GPX；密钥写入 `.env`（勿提交） |
| 2026-09-21 | OvernightPreferences；Planner LLM 编排；places_search 工具 |
| 2026-09-21 | iOverlander：本地 GPX/CSV 索引工具；过夜检索优先于 Places |
| 2026-09-21 | L3 WebAgent：外置 prompt、L0/L1/L2 验效、动作集扩展、`rv browse` |
| 2026-09-21 | L3 子目标 TaskGraph；widget_skill Index；日期 DOM 捷径；`/demo/date` |
| 2026-09-21 | 修复日期：忽略 yyyy-mm-dd 占位；目标含 ISO 则自动 DOM 填值；browse demo 已通 |
| 2026-09-23 | overnight_candidates 合并打分；RIDB 工具；Search→Web；`demo-overnight` / `search-demo` |
| 2026-09-23 | iOverlander live：L3 登录代查附近点，导出 GPX/CSV+设施/评论；`ioverlander-near --demo` |
| 2026-09-23 | live JSON 并入过夜打分；`/demo/reserve` + `reserve-demo`（S6 双日期） |
| 2026-09-23 | 修复 `bears_wildlife`→`style_filtered` 误判；sewer 不再单独标 full_hookup |
| 2026-09-23 | Phase2：`rv_services` / `local_events`；画布 U2 标注 API + SVG 交互 |
| 2026-09-23 | P2-05：避让/优选 → via 改线（demo+Routes intermediates）；UI 标注即改线 |
| 2026-09-23 | UI 右侧改为真实 Google Maps JS；路线/避让/营地叠在底图上 |
| 2026-09-23 | 过夜硬门禁：排除 Dump/补给点与不通公路；LLM 软重排+中文理由 |
| 2026-09-23 | P2-06：tank_plan 按日消耗标记 must_stop_before（淡水/排污/油/丙烷） |
| 2026-09-23 | P2-02 live：Ticketmaster Discovery 接入；无密钥自动回退 demo |
| 2026-09-23 | P3-01/02：immigration_stay + health_insurance 规则表、免责声明、人工闸门 |
| 2026-09-23 | Checkpoint 2：`rv checkpoint2` 避让/点选→改线门禁 + CP2 报告 |
| 2026-09-23 | P3-04：官方域名白名单 fetch/browse；合规缺口自动种子页兜底 |
| 2026-09-23 | Phase4：acceptance-report（S1–S8）+ GPX/GeoJSON/PDF；`rv checkpoint3` |
| 2026-09-23 | P4-04/05：`plugin-new` 脚手架；`memory-promote` 人工晋升 Fixed；并行 batch |
| 2026-09-23 | 中英文切换；走廊行程 `plan-trip`（多伦多→蒙特利尔 5 日景点/活动） |

---

## 本地快速命令

```powershell
cd D:\rv
.\.venv\Scripts\activate
pip install -e ".[dev,web]"
playwright install chromium
pytest -q
rv doctor
rv demo-plan
rv checkpoint1
rv checkpoint2
rv acceptance-report
rv checkpoint3
rv plugin-new border_wait --risk-level medium
rv plugin-list
rv memory-promote nominate --title "Ask before hard-block" --content "..."
rv memory-promote list --status pending
rv memory-promote approve --id promo_xxx --note "ok"
rv demo-services
rv demo-events
rv demo-events --live
rv demo-compliance --confirm
rv demo-compliance --confirm --demo-official
rv demo-compliance --confirm --fetch
rv demo-canvas
rv demo-replan
rv browse https://example.com --goal "读出主标题后 finish" --headed
rv ioverlander-near --demo --lat 37.75 --lng -119.59
rv ioverlander-near --lat 37.75 --lng -119.59 --headed
rv reserve-demo --checkin 2026-07-01 --checkout 2026-07-03
rv demo-overnight
rv demo-overnight --llm
rv demo-replan
rv ui
# http://127.0.0.1:8787/  — 右侧点选营地或画避让多边形（自动改线）
# 对话也可: /overnight llm  /events  /events live  /immigration  /insurance
# 验收包: artifacts/acceptance/LATEST.txt → MD/PDF/GPX
```
