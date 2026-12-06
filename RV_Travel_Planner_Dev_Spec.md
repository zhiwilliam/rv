# RV 旅游规划智能体系统 — 开发规范（v0.7）

> 本文档定义三层智能体协作架构、接口契约、能力域插件模型、分层记忆与提示词工程、以及 Web 对话 + 协作画布交互约束。  
> 底层网页操作智能体以 `local_web_agent_architecture.md` 为基线，向上对接搜索智能体与规划智能体。  
> v0.2 增补：每层独立记忆、持续学习闭环、提示词与代码分离、记忆三分法（固定 / 动态 / 索引）。  
> v0.3 增补：Web 对话界面；智能体贴图 + 用户画布标注；标注回传为结构化空间提示。  
> v0.4 增补：L3 截图差分验效；控件技能记忆；多次失败升级用户指导；登录暂停/恢复。  
> v0.5 增补：每层可独立抽取复用；每层具备自主编排与基于结果的动态重编排（含增删任务）。  
> v0.6 增补：面向用户的阶段 Checkpoint（极简上手验收）；验收报告 / GPX 导出纳入 Phase 4。  
> v0.7 增补：LLM Provider 抽象；每层可独立在本地 / 云端间切换，无需改业务代码。

---

## 0. 文档目标与原则

### 0.1 目标

构建一个**可自主编排**、且**各层可独立复用**的 RV 跨境/跨州旅行规划系统，能够：

1. 根据用户画像、车辆规格、时间窗口与偏好，动态生成并修正旅行计划；
2. 将信息获取任务下发给搜索智能体；搜索智能体再细分并调度网页操作智能体；
3. 覆盖路线、RV 设施、签证/身份停留、医保、天气、当地事件等约束检查；
4. 通过统一的能力域插件机制，方便后续扩展（油价、边境排队、营地预订、路况封路等）；
5. 将 L1/L2/L3 作为可抽取运行时，供其他应用单独嵌入或组合，而不绑架在 RV 宿主上；
6. 每一层都能自主生成任务图，并根据执行回传**重编排**（增补、取消、改依赖、改优先级）。

### 0.2 设计原则

| 原则 | 说明 |
|------|------|
| **分层自治** | 每层都能自己规划与反思；上层只下发目标与约束，不微观操控下层步骤 |
| **层可独立抽取** | L1/L2/L3 各自为可发布单元（库或服务）；无 RV 宿主也能单独运行与集成 |
| **层内自主编排** | 每层维护本层 TaskGraph；可根据结果动态增删改任务，而非一次性死计划 |
| **契约驱动** | 层间只通过版本化 JSON Schema 通信；禁止直接调用下层内部函数 |
| **证据优先** | 任何影响行程的结论必须绑定来源、时间戳与置信度；禁止无来源断言 |
| **硬软约束分离** | 签证/排放/禁行等为硬约束；偏好/风景为软约束。硬约束失败必须阻断或改线 |
| **API 优先，网页兜底** | 有官方/稳定 API 时优先走 Tool；网页自动化仅用于无 API 或需交互验证的场景 |
| **可扩展插件化** | 新能力 = 新 Capability Plugin + Schema + 可选 Tool/Web 适配器，不改核心编排器 |
| **成本与延迟可控** | 网页 Agent 最贵最慢；规划器必须能并行、缓存、降级与提前终止 |
| **提示词与代码分离** | 角色、策略、反思话术一律外置为可版本化提示词/记忆；代码只负责装配、校验与执行 |
| **分层独立记忆** | L1/L2/L3 各有记忆空间与学习闭环；禁止下层把原始操作轨迹无脱敏地写入上层 |
| **学习可门禁** | 动态记忆可自动写入；晋升为固定（系统）记忆必须过校验/人工门禁，法律敏感域更严 |
| **对话 + 画布双通道** | 文本对话表达意图与结论；画布承载地图/截图与空间标注，标注必须结构化回传智能体 |
| **LLM 可切换** | 业务与提示词不绑定具体厂商；经 Provider 抽象在本地 Ollama 与云端 API 间切换 |

### 0.3 非目标（本期不做）

- 自动付款 / 自动提交签证申请 / 自动预订并扣款（可规划，人工确认后执行）
- 法律意见替代（系统只做检索与结构化提示，需免责声明）
- 完全替代人工驾驶决策

---

## 1. 系统总览

### 1.1 三层智能体

```
┌─────────────────────────────────────────────────────────────┐
│  Web UI：对话区 + 协作画布（Canvas Workspace）                 │
│  · 文本多轮对话 / 行程卡片 / 风险与待确认项                     │
│  · 智能体贴图（地图、截图、示意图）+ 用户标注回传               │
└─────────────────────────────┬───────────────────────────────┘
                              ▼  ChatMessage / CanvasAnnotation
┌─────────────────────────────────────────────────────────────┐
│  L1  Planner Agent（规划智能体）— 可独立复用                     │
│  · 本层 TaskGraph 自主编排 / 按结果重编排                       │
│  · 理解意图 → 构建约束图 → 派发 Search/Tool → 综合成行程         │
│  · 自有记忆：固定/动态/索引                                     │
└─────────────────────────────┬───────────────────────────────┘
                              ▼  SearchTask / SearchResult
┌─────────────────────────────────────────────────────────────┐
│  L2  Search Agent（搜索智能体）— 可独立复用                      │
│  · 本层 TaskGraph 自主编排 / 按结果重编排                       │
│  · 子查询拆分；Cache→Tool→Browse；融合与冲突仲裁                 │
│  · 自有记忆：源可信度、查询模板、失败模式                        │
└─────────────────────────────┬───────────────────────────────┘
                              ▼  BrowseTask / BrowseResult
┌─────────────────────────────────────────────────────────────┐
│  L3  Web Agent（网页操作智能体）— 可独立复用                      │
│  · 本层子目标图自主编排 / 按页面反馈重编排                       │
│  · 截图差分验效；登录暂停；失败升级用户                          │
│  · 自有记忆：站点 playbook、控件技能、人工教过的解法              │
└─────────────────────────────────────────────────────────────┘
```

> **宿主说明：** 上图中的 Web UI + RV Capability 插件构成「RV 旅行规划」这一应用。其他应用可只引用其中一层或两层（例如只用 L3 做通用网页操作，或 L2+L3 做调研助手）。

### 1.2 配套子系统

| 子系统 | 职责 |
|--------|------|
| **Capability Registry** | 注册能力域、输入输出 Schema、触发条件、依赖（RV 宿主侧为主） |
| **Tool Hub** | 统一封装 Google Maps、天气、事件、签证知识库等 API（可按宿主裁剪） |
| **Agent Memory System** | 每层独立的固定记忆 / 动态记忆 / 记忆索引；学习门禁与晋升 |
| **Profile & Trip Store** | 用户档案、车辆档案、行程草稿、证据缓存（与 Agent 技能记忆隔离；属宿主） |
| **Prompt Registry** | 提示词版本、模板变量、与代码解耦的装配清单 |
| **Constraint Engine** | 硬/软约束评估、冲突检测、可行性打分（RV 宿主可厚、通用宿主可薄） |
| **Agent Runtime（每层一份）** | 本层 TaskGraph：编排、执行、观测、重编排、预算、暂停/恢复 |
| **Observability** | Trace、每步 thought、截图归档、成本计量、记忆读写审计 |
| **Web UI Gateway** | 对话流、画布会话、贴图推送、标注结构化、人工确认闸门（宿主可选） |
| **LLM Provider Hub** | 统一聊天/多模态调用；本地与云端适配器；按 agent 角色路由 |

---

## 2. 分层职责与边界（必须遵守）

### 2.1 L1 Planner — 做什么 / 不做什么

**做：**

- 解析用户目标为 `TripBrief`（起终点、日期、人数、车辆、国籍、医保、偏好）
- 选择并激活相关 Capability（路线、RV、签证、医保、天气、事件…）
- 生成任务 DAG：哪些可并行、哪些有依赖、何时需要用户确认
- 调用确定性 Tool（如 Directions、Geocoding、Distance Matrix）
- 综合 SearchResult，产出 `ItineraryPlan` + `RiskReport` + `OpenQuestions`
- 当证据不足或硬约束冲突时，重规划或追问用户

**不做：**

- 不直接操作浏览器
- 不在 Prompt 里硬编码具体网站点击步骤
- 不把“搜一下”当作唯一策略（应先判断是否有 Tool/缓存）

### 2.2 L2 Search — 做什么 / 不做什么

**做：**

- 将 `SearchTask` 拆成 `SearchPlan`（子查询列表 + 停止条件）
- 选择数据源策略：`cache | tool | web | hybrid`
- 对 Web 结果做结构化抽取与交叉验证
- 返回带来源的 `SearchResult`，标明冲突与缺口

**不做：**

- 不做全局行程优化（那是 Planner）
- 不无限浏览；必须有 `max_browse_tasks` / `max_wall_time`
- 不伪造缺失字段；缺失则标记 `unknown` 并建议下一步

### 2.3 L3 Web — 做什么 / 不做什么

**做：**

- 在给定 `start_url` / `goal` / `extract_schema` 下完成浏览与抽取
- ReAct + 动态改计划（与现有文档一致）
- 返回结构化字段 + 原始证据（URL、截图路径、摘录）

**不做：**

- 不理解全局旅行语义（不知道“为什么要查这个”）
- 不跨任务共享浏览器状态（默认每任务隔离上下文；需要登录态时走 Session 池，见 10.7）
- 不自行破解 CAPTCHA / 不代填用户密码；检测到登录墙或验证码时 **暂停并请求用户**（见 10.7），而非盲目重试

### 2.4 独立可抽取与复用（Extractable Agents）

> 评价与立场：**必须做**。若三层耦合在同一个「RV 大脚本」里，后续无法把网页操作智能体借给别的项目，搜索层也无法服务非旅行场景。RV 应用应是**组合者**，不是智能体的唯一外壳。

#### 2.4.1 发布单元

| 单元 | 包名建议 | 对外稳定面 | 无 RV 时的典型用法 |
|------|----------|------------|-------------------|
| L3 | `agent_web` | `BrowseTask` → `BrowseResult`；pause/resume；Canvas 升级事件 | 任意站点填表、抓取、人工协助操作 |
| L2 | `agent_search` | `SearchTask` → `SearchResult`；可插拔 Tool/Browse 后端 | 调研助手、竞品信息聚合 |
| L1 | `agent_planner` | `GoalSpec`/`TripBrief` 类目标 → `PlanResult`；可插拔 Search/Tool | 行程/项目规划器（换 Capability 即换域） |
| 共享 | `agent_runtime` | TaskGraph、重编排、预算、事件总线 | 被三层依赖，不含业务域 |
| 共享 | `agent_memory` / `prompt_registry` | 记忆与提示词装配 | 任意 Agent 复用 |

#### 2.4.2 抽取硬规则

1. **禁止** L3/L2 核心代码 `import` RV 特有模块（车辆、签证 Capability 实现等）。
2. RV 特有逻辑只存在于：`apps/rv_host`、`packages/capabilities/rv_*`、宿主 UI。
3. 每层提供：**Python API** + **可选本地 HTTP/RPC**（便于非 Python 宿主）。
4. 每层可 **CLI 单测入口**：`agent-web run --task browse.json`。
5. 依赖方向只能是：`宿主 → L1 → L2 → L3` 或宿主直接 → L2/L3；**禁止反向依赖宿主**。
6. 配置与密钥由宿主注入；包内只读接口，不写死 Google Maps Key 等。
7. 版本：各层独立 semver；契约 `schemas/v1` 变更遵循第 6.5 节。

#### 2.4.3 最小嵌入示例（示意）

```text
# 其他应用只用网页层
from agent_web import WebAgent
result = WebAgent.from_config(cfg).run(browse_task)

# 其他应用用搜索+网页，自带 tool
from agent_search import SearchAgent
sa = SearchAgent(web=WebAgent(...), tools=my_tools, memory=...)
print(sa.run(search_task))
```

### 2.5 每层自主编排与动态重编排（Universal）

> 评价与立场：仅 L1「会编排」不够——搜索遇到冲突要加核查任务，网页遇到 Cookie/登录/日期控件要加子目标。  
> **每一层**都必须实现同一套运行时语义：先编排 → 执行 → 观察结果 → **重编排（含增加新任务）** → 直至停止条件。

#### 2.5.1 统一运行时循环（`agent_runtime`）

```text
receive Goal (本层输入契约)
  → plan_initial(TaskGraph)          # 自主编排
  → loop:
        pick ready tasks (并行度受预算约束)
        dispatch → await results
        observe(results, events)
        replan(TaskGraph):           # 动态重编排
            add_tasks[]
            cancel_tasks[]
            update_deps[]
            update_priority[]
            update_budgets[]
        if stop_condition or graph idle → break
  → synthesize LayerResult
  → reflect/distill memory (可选)
```

#### 2.5.2 本层任务图 `TaskGraph`（共用 Schema 骨架）

```json
{
  "graph_id": "g_l2_001",
  "agent": "search",
  "goal_ref": "st_001",
  "nodes": [
    {
      "task_id": "t1",
      "kind": "tool_call|browse|search|subgoal|ask_human|local_infer",
      "payload": {},
      "depends_on": [],
      "status": "pending|running|ok|failed|cancelled|paused",
      "priority": 50,
      "budget": { "max_retries": 2, "timeout_sec": 60 }
    }
  ],
  "edges_extra": [],
  "revision": 3,
  "replan_log": [
    {
      "at": "ISO-8601",
      "reason": "conflict_between_sources",
      "ops": [{ "op": "add", "task_id": "t9", "kind": "browse" }]
    }
  ]
}
```

重编排操作 `ReplanOp`：`add` | `cancel` | `patch_payload` | `reprioritize` | `add_dependency` | `split` | `replace`。

#### 2.5.3 各层「任务」语义对照

| 层 | Goal 输入 | 图中节点典型 kind | 重编排触发例 | 可新增的任务例 |
|----|-----------|-------------------|--------------|----------------|
| L1 | TripBrief / GoalSpec | `search`、`tool_call`、`ask_human`、`synthesize` | 硬约束失败、证据缺口、用户画布避让 | 新增签证核查 Search；取消原 overnight 候选搜；加天气重查 |
| L2 | SearchTask | `cache_lookup`、`tool_call`、`browse`、`merge` | 字段 unknown、源冲突、Browse partial | 新增官方域 Browse；取消 UGC 查询；加交叉验证 |
| L3 | BrowseTask | `subgoal`（关弹窗/登录/填日期/抽取）下挂动作步 | 差分无效果、发现登录墙、新弹层 | 新增「关闭 Cookie」子目标；插入 pause_for_login；追加 extract |

说明：L3 的单次 click 仍是动作；**编排对象是子目标 subgoal 图**。ReAct 步在子目标内部；子目标完成/失败触发本层 replan。

#### 2.5.4 重编排约束（防发散）

| 规则 | 说明 |
|------|------|
| 预算封闭 | `max_replan_count`、`max_nodes`、墙钟与费用上限；触顶必须停止或升级人 |
| 禁止无理由 add | 每次 replan 必须写 `reason`（结构化枚举 + 短文） |
| 幂等 | 新增任务带 `idempotency_key`，避免重复刷同一 Browse |
| 上层可见性 | 下层重编排默认不穿透；仅通过 Result 的 `partial`/`followups_suggested` 影响上层是否再编排 |
| 可观测 | 每次 revision 的 TaskGraph 快照可导出，UI/调试可回放 |

#### 2.5.5 与「宿主编排」的关系

- RV 宿主**不得**再实现第二套私有 DAG 引擎去微操 L2/L3 内部节点。
- 宿主只：构造 Goal、注入 Tool/Capability、订阅事件（贴图、暂停登录）、处理 `ask_human`。
- 跨层协作 = 契约消息；层内协作 = 本层 TaskGraph。

---

## 3. 提示词与代码分离（Prompt / Code Separation）

> 评价与立场：提示词与代码分离是正确且必要的。智能体的“能力”大量体现在提示词与记忆里；若写死在 Python 字符串中，将无法版本化、A/B、回滚，也无法与记忆系统统一治理。代码应是**确定性运行时**，提示词/记忆应是**可演进的策略层**。

### 3.1 硬性规则

1. **禁止**在业务 Python/TS 代码中内联超过 ~20 行的系统提示词或策略话术。
2. 所有提示词以文件形式落在各层的 `prompts/` 目录，经 **Prompt Registry** 加载。
3. 代码只做：加载模板 → 注入**已校验**的变量 → 调用模型 → 校验输出 Schema → 执行工具/动作。
4. 提示词变更与代码变更可独立发版；提示词必须有 `prompt_id` + `semver`。
5. CI 检查：若代码中出现长提示词特征（如 `"你是一个"` 大段字面量），构建失败或告警。

### 3.2 目录与命名

```text
apps/planner/prompts/
  system/                 # 固定（系统）记忆的文件源，见第 4 章
    role.md
    invariants.md
    output_contract.md
  templates/
    plan_trip.v1.md
    reflect_gaps.v1.md
    synthesize_itinerary.v1.md
  fewshots/               # 可选，经门禁后的示例

apps/search_agent/prompts/
  system/ …
  templates/
    make_search_plan.v1.md
    merge_sources.v1.md
    route_tool_vs_web.v1.md

apps/web_agent/prompts/
  system/ …
  templates/
    react_step.v1.md
    extract_schema.v1.md
    recover_from_failure.v1.md
```

### 3.3 模板变量契约

每个模板文件头用 YAML front-matter 声明变量，运行时强校验：

```yaml
---
prompt_id: planner.plan_trip
version: 1.2.0
agent: planner
variables:
  trip_brief: object   # schema: schemas/v1/trip_brief.json
  fixed_memory: string
  retrieved_memories: array
  dynamic_scratchpad: string
  tool_catalog: array
max_retrieved_tokens: 2000
---
（正文，使用 {{trip_brief}} 等占位符）
```

装配伪代码（示意）：

```text
fixed   = Memory.load_fixed(agent)
dynamic = Memory.load_dynamic(agent, session_id)
hits    = Memory.index_search(agent, query=task_embedding, k=5, filters=…)
prompt  = PromptRegistry.render(prompt_id, {
            fixed_memory: fixed,
            dynamic_scratchpad: dynamic,
            retrieved_memories: hits,
            …task_vars
          })
```

### 3.4 提示词即记忆的一部分

提示词**不是**与记忆平行的另一套系统，而是记忆的消费面：

| 提示词段落 | 默认来自哪类记忆 |
|------------|------------------|
| 角色、禁区、输出格式、安全红线 | **固定（系统）记忆** |
| 当前任务目标、中间计划、本轮观察 | **动态记忆** |
| 相似历史策略、站点 playbook、源优先级 | **记忆索引** 检索结果 |

因此「改提示词」与「改固定记忆」在工程上走同一套版本与评审流程；模板只负责**编排这些记忆块的顺序与预算**。

### 3.5 分层提示词职责（避免互相污染）

| 层 | 提示词应包含 | 提示词禁止包含 |
|----|--------------|----------------|
| L1 | 旅行约束推理、DAG 策略、何时追问用户 | 具体 CSS/点击坐标、某站点 DOM 细节 |
| L2 | 源选择、融合与冲突规则、BrowseTask 写法 | 全局行程优化目标函数细节（可由结构化字段传入） |
| L3 | 页面观察、动作选择、抽取、失败恢复 | 用户护照号、完整 TripBrief、签证法律结论话术 |

---

## 4. 分层记忆与持续学习（Per-Agent Memory）

> 评价与立场：**每一层自有记忆 + 工作中持续提高** 方向正确，且与三层自治一致——规划学会「怎么拆任务」，搜索学会「去哪查」，网页学会「怎么点」。  
> 但必须把「越用越强」做成**有门禁的技能沉淀**，而不是无过滤地追加聊天记录；否则会出现记忆投毒、过时政策被当成真理、以及隐私泄漏。

### 4.1 总模型：三类记忆

每一层 Agent（L1 / L2 / L3）各自拥有一套逻辑上完整的记忆，三分如下：

```text
┌──────────────────────────────────────────────────────────┐
│  Agent Memory (per layer)                                  │
│                                                            │
│  ┌─ Fixed / System Memory 固定（系统）记忆 ─────────────┐  │
│  │  角色、不变量、安全红线、输出契约、能力边界            │  │
│  │  变更：人工或「晋升流程」；每次推理默认全量注入         │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌─ Dynamic Memory 动态记忆 ────────────────────────────┐  │
│  │  会话工作区、当前计划、短窗反思、未决问题              │  │
│  │  变更：自动读写；有 TTL / 配额；任务结束可压缩归档     │  │
│  └──────────────────────────────────────────────────────┘  │
│  ┌─ Memory Index 记忆索引 ──────────────────────────────┐  │
│  │  可检索的策略卡、成功/失败 episode 摘要、站点手册      │  │
│  │  变更：任务后蒸馏写入；按相似度/标签召回               │  │
│  └──────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────┘
```

| 类型 | 别名 | 写入方式 | 读出方式 | 典型内容 |
|------|------|----------|----------|----------|
| **Fixed** | 系统记忆 | 人工编辑或晋升门禁通过后 | 每次必选注入（可按 `prompt_id` 裁剪章节） | 角色、禁区、JSON 契约、官方源白名单原则 |
| **Dynamic** | 工作记忆 | 运行时自动 | 当前 session / task 内全量或滑窗 | scratchpad、当前 DAG 状态、本轮错误 |
| **Index** | 检索记忆 | 蒸馏后自动（可配置需审批） | top-k 检索 + 过滤 | 策略卡、playbook、源可信度、失败模式 |

### 4.2 与「用户数据存储」严格隔离

| 存储 | 存什么 | 谁用 |
|------|--------|------|
| **Profile & Trip Store** | 用户、车辆、行程、证据原文 | 业务状态；按 trip/user 隔离 |
| **Agent Skill Memory** | 如何更好完成该类任务的经验 | 仅对应层 Agent；跨用户可共享**脱敏后**技能 |

规则：

- 写入 Index 前必须 **Redactor**：去掉姓名、证件号、精确住址、保单号、截图中的 PII。
- 法律敏感能力（`immigration_stay`、`health_insurance`）的 Index 条目必须带 `source_class=official|tool|ugc`；`ugc` 不得进入 Fixed，且默认降权。
- L3 的原始逐步轨迹不默认上传到 L1 记忆；只允许上报**脱敏策略摘要**（见 4.7）。

### 4.3 各层记忆「学什么」

#### L1 Planner 记忆焦点

| 记忆类 | 示例 |
|--------|------|
| Fixed | 「硬约束失败必须改线或提问」「不直接操作浏览器」 |
| Dynamic | 当前 trip 的 DAG、已完成 SearchTask、OpenQuestions |
| Index | 「美加陆路跨境的标准能力扇出顺序」「高温走廊优先插 weather 再定 overnight」「某类车辆限高导致的改线模式」 |

**提高能力的含义：** 更少无效 SearchTask、更准的并行切分、更好的追问时机，而不是背诵某条签证法条（法条走证据与规则表）。

#### L2 Search 记忆焦点

| 记忆类 | 示例 |
|--------|------|
| Fixed | 源优先级、停止条件、禁止伪造字段 |
| Dynamic | 当前 SearchPlan、已调用 tool 列表、冲突表 |
| Index | 「canada.ca 某类页用 tool 还是 web」「Places 对 dump station 召回差时的官网列表模板」「某域名平均置信度」 |

**提高能力的含义：** 源路由更准、Browse 更少、融合冲突更稳。

#### L3 Web 记忆焦点

| 记忆类 | 示例 |
|--------|------|
| Fixed | 允许动作集、域名限制、needs_human 条件、视口约定 |
| Dynamic | 本 BrowseTask 的 history_steps、上一帧观察摘要 |
| Index | 站点 playbook：`domain + task_type → 建议步骤启发式`（非死脚本）、常见弹窗关闭法、有效 selector 模式 |

**提高能力的含义：** 同站同类任务步数下降、抽取成功率上升；**不是**把过期 CSS 写成 Fixed 教条（selector 放 Index，带 `last_success_at`，失败则降权）。

### 4.4 记忆对象 Schema（索引条目）

```json
{
  "memory_id": "mem_l2_src_001",
  "agent": "search",
  "kind": "strategy_card",
  "title": "加拿大入境证件页优先官方域",
  "capability_tags": ["immigration_stay"],
  "task_fingerprint": {
    "objective_type": "entry_documents",
    "geo": ["CA"],
    "border": "US->CA"
  },
  "content": {
    "when_to_use": "required_fields 含 entry_documents 且 prefer_official_sources",
    "recipe": [
      "先 immigration_rule_lookup",
      "不足再 BrowseTask(seed=canada.ca 白名单模板)",
      "UGC 仅作 soft 线索"
    ],
    "anti_patterns": ["直接搜论坛当唯一来源"]
  },
  "score": {
    "success_count": 12,
    "fail_count": 2,
    "avg_confidence": 0.81,
    "last_success_at": "2026-09-01T00:00:00Z"
  },
  "provenance": {
    "derived_from_tasks": ["st_…"],
    "promotion_status": "indexed",
    "pii_redacted": true
  },
  "embedding_ref": "vec:…",
  "expires_at": null
}
```

`kind` 枚举建议：`strategy_card` | `site_playbook` | `widget_skill` | `failure_pattern` | `source_reputation` | `schema_hint` | `reflection_summary` | `human_taught_fix`。

其中：

- `widget_skill`：日期控件、下拉、分页、Cookie 横幅等通用控件操作法
- `human_taught_fix`：用户通过画布指导后成功的解法（高价值，Gate 通过后优先召回）

### 4.5 持续学习闭环（每层相同，策略不同）

```text
执行任务
  → 记录 Trace（thought、动作、结果、证据、耗时）
  → Reflect（用外置提示词 templates/reflect_*.md）
  → Distill 成候选 MemoryCandidate
  → Gate（自动规则 ± 人工）
       ├─ 拒绝 / 降级为仅日志
       ├─ 写入 Dynamic（短窗）
       ├─ 写入 Index（技能）
       └─ 提名晋升 Fixed（需审批）
  → 下次任务：Index 检索 → 注入提示词装配
```

#### 4.5.1 Reflect 必须产出的结构化字段

```json
{
  "what_worked": [],
  "what_failed": [],
  "reusable_recipe": null,
  "should_index": true,
  "risk_flags": ["legal_sensitive|stale_risk|site_fragile"],
  "suggested_kind": "strategy_card"
}
```

#### 4.5.2 Gate 规则（最低集）

| 规则 | 行为 |
|------|------|
| 任务 `status=failed` 且无新信息 | 可写 `failure_pattern`，不可写成功策略卡 |
| `legal_sensitive` + 来源非官方 | **禁止**写入 Fixed；Index 权重封顶 |
| 与现有 Fixed 冲突 | 禁止自动晋升；开评审单 |
| 含未脱敏 PII | 拒绝写入 Index |
| 同指纹策略卡已存在 | 合并计数，不堆重复 |
| 站点 playbook 连续 3 次失败 | 自动 `deprecated`，检索降权 |

#### 4.5.3 晋升到 Fixed（系统记忆）

固定记忆代表「身份与宪法」，不是流水账：

1. 候选人来自高频成功策略或人工编写；
2. 通过评测集回归（相关场景不得变差）；
3. 人工批准后写入 `prompts/system/` 并 bump 版本；
4. 保留变更说明与回滚标签。

### 4.6 记忆索引检索规范

- 查询构造：`capability + objective_type + geo + 错误签名（若重试）`
- 返回 top-k（默认 3–5），总 token 预算由模板 `max_retrieved_tokens` 限制
- 排序信号：相似度 × 成功率 × 新旧衰减 × 源可信度
- 强制多样性：同一 `domain` 的 playbook 最多 1 条，避免占满上下文

### 4.7 跨层记忆协同（允许什么）

| 方向 | 允许 | 禁止 |
|------|------|------|
| L3 → L2 | 脱敏 `site_playbook` 摘要、失败类型枚举 | 原始截图、逐步坐标、用户输入原文 |
| L2 → L1 | 「某字段官方源已核实」类证据元数据、源冲突摘要 | 把 Browse 步数详情塞进 Planner 上下文 |
| L1 → L2/L3 | 结构化任务契约已足够；可附 `hint_tags` | 把完整用户档案塞进 L3 提示词 |

跨层共享通过 **Memory Export Bus**（显式 API），禁止三层直连同一可写数据库集合。

### 4.8 运行时装配顺序（每层每次模型调用）

```text
1. Fixed Memory（系统）        — 稳定前缀
2. 工具/动作目录（代码注入）    — 短、结构化
3. 检索到的 Index 条目         — 预算内
4. Dynamic scratchpad          — 当前任务状态
5. 本轮用户/上层任务消息       — SearchTask / BrowseTask / 观察
6. 输出契约提醒（Fixed 尾部）  — 防格式漂移
```

该顺序写入各层 `templates/*.md`，不得在代码里临时调换导致行为不可复现。

### 4.9 实现组件建议

| 组件 | 职责 |
|------|------|
| `memory.FixedStore` | 读 Git 版本化的 system markdown |
| `memory.DynamicStore` | Redis/SQLite，按 `agent+session+task` |
| `memory.IndexStore` | 向量库 + 元数据过滤（如 Qdrant/Chroma/pgvector） |
| `memory.Redactor` | PII 与敏感字段清洗 |
| `memory.Distiller` | Trace → MemoryCandidate |
| `memory.Gate` | 规则引擎 + 可选人工队列 |
| `prompt.Registry` | 加载、渲染、版本选择 |

### 4.10 反模式（明确禁止）

1. 把完整对话历史无限追加进 Fixed「当系统提示词用」
2. 让模型在输出里直接 `write_memory` 无门禁落地
3. 三层共用一个全局 vector collection 且无 `agent` 隔离字段
4. 用记忆替代 Evidence（技能记忆不能当签证结论的来源）
5. 在 L3 Fixed 中写死某站点绝对坐标或过期 selector

### 4.11 验收指标（证明「真的提高了」）

| 层 | 指标 | 目标方向 |
|----|------|----------|
| L1 | 单次行程平均 SearchTask 数、用户追问轮次 | 下降 |
| L2 | tool 命中率、BrowseTask 数 / 成功字段数 | Browse 下降，字段完整率上升 |
| L3 | 同域同类型任务平均步数、抽取成功率 | 步数下降，成功率上升 |
| 全局 | 记忆写入拒绝率、PII 拦截次数、过时 playbook 废弃数 | 可观测，而非越大越好 |

---

## 5. 核心数据模型

所有跨层对象使用 JSON，字段采用 `snake_case`，时间一律 ISO-8601（UTC），金额带币种。

### 5.1 用户与车辆档案

```json
{
  "profile_id": "usr_xxx",
  "travelers": [
    {
      "person_id": "p1",
      "nationality": "CN",
      "residences": ["US-CA"],
      "documents": [
        {
          "type": "passport",
          "number_last4": "1234",
          "expiry": "2028-01-01",
          "issuing_country": "CN"
        },
        {
          "type": "visa_or_status",
          "program": "B1/B2",
          "valid_until": "2026-12-01",
          "entries": "multiple",
          "max_stay_days_per_entry": 180,
          "notes": "以实际 I-94 / 边境官裁定为准"
        }
      ],
      "insurance": [
        {
          "provider": "xxx",
          "policy_id": "masked",
          "coverage_regions": ["US", "CA"],
          "emergency_medical": true,
          "evacuation": false,
          "valid_until": "2026-12-31"
        }
      ],
      "preferences": {
        "daily_drive_hours_max": 5,
        "prefer_national_parks": true,
        "avoid_night_driving": true
      }
    }
  ],
  "vehicle": {
    "type": "class_c_rv",
    "length_ft": 28,
    "height_ft": 11.5,
    "weight_lbs": 14000,
    "fuel": "gasoline",
    "fresh_water_gal": 40,
    "grey_gal": 40,
    "black_gal": 30,
    "propane_gal": 14,
    "electrical": ["30A", "solar"],
    "tow": null,
    "emissions_region_compliance": ["CA_CARB_unknown"],
    "plates": { "jurisdiction": "US-CA", "expiry": "2026-06-01" }
  }
}
```

> 敏感信息：证件号全量禁止入库明文；仅存必要元数据与用户本地加密包引用。

### 5.2 TripBrief（规划输入）

```json
{
  "trip_id": "trip_xxx",
  "origin": { "place": "San Francisco, CA", "lat": null, "lng": null },
  "destination": { "place": "Vancouver, BC", "lat": null, "lng": null },
  "waypoints_optional": [],
  "date_range": { "start": "2026-07-01", "end": "2026-07-21" },
  "flexibility_days": 2,
  "cross_border": true,
  "must_capabilities": [
    "route_maps",
    "rv_services",
    "immigration_stay",
    "health_insurance",
    "weather",
    "local_events"
  ],
  "soft_goals": ["scenic", "avoid_extreme_heat"],
  "budget": { "currency": "USD", "camping_per_night_max": 80 }
}
```

### 5.3 ItineraryPlan（规划输出）

```json
{
  "trip_id": "trip_xxx",
  "version": 3,
  "status": "draft|feasible|blocked|needs_user_input",
  "summary": "…",
  "legs": [
    {
      "leg_id": "L1",
      "from": "…",
      "to": "…",
      "date": "2026-07-02",
      "route_ref": "maps_route_1",
      "drive_hours_est": 4.5,
      "overnight": {
        "candidate_sites": [],
        "selected": null,
        "needs_dump": true,
        "needs_water": false,
        "needs_propane": false
      },
      "constraints_checked": ["weather", "events", "rv_clearance"],
      "risks": []
    }
  ],
  "border_crossings": [],
  "risk_report": {
    "hard_blocks": [],
    "soft_warnings": [],
    "unknowns": []
  },
  "evidence_ids": ["ev_1", "ev_2"],
  "open_questions": []
}
```

### 5.4 Evidence（证据对象）

```json
{
  "evidence_id": "ev_1",
  "capability": "immigration_stay",
  "claim": "中国护照持有人经陆路进入加拿大通常需要 eTA 或签证（视身份而定）",
  "confidence": 0.72,
  "retrieved_at": "2026-09-21T12:00:00Z",
  "expires_at": "2026-10-21T12:00:00Z",
  "sources": [
    {
      "type": "official_web",
      "url": "https://…",
      "title": "…",
      "excerpt": "…",
      "screenshot_path": "artifacts/…/shot.png"
    }
  ],
  "conflicts_with": []
}
```

---

## 6. 层间契约（API Contract）

### 6.1 Planner → Search：`SearchTask`

```json
{
  "task_id": "st_001",
  "idempotency_key": "trip_xxx:immigration:CA:entry:2026-07",
  "capability": "immigration_stay",
  "objective": "确认行程相关旅行者陆路进入加拿大所需证件、停留上限、车辆临时入境要求",
  "context": {
    "trip_id": "trip_xxx",
    "persons": ["p1"],
    "vehicle_ref": "vehicle",
    "border": { "from": "US", "to": "CA", "approx_date": "2026-07-10" }
  },
  "required_fields": [
    "entry_documents",
    "max_stay_days",
    "vehicle_import_or_touring_rules",
    "mandatory_insurance_if_any"
  ],
  "constraints": {
    "prefer_official_sources": true,
    "max_age_days": 30,
    "languages": ["zh", "en"]
  },
  "budget": {
    "max_browse_tasks": 4,
    "max_wall_time_sec": 180,
    "allow_web": true
  },
  "priority": "high"
}
```

### 6.2 Search → Planner：`SearchResult`

```json
{
  "task_id": "st_001",
  "status": "ok|partial|failed|needs_human",
  "capability": "immigration_stay",
  "answers": {
    "entry_documents": ["passport", "eTA_or_visa_depending_on_status"],
    "max_stay_days": { "value": null, "note": "依身份与边境裁定，常见游客最长 6 个月但非保证" },
    "vehicle_import_or_touring_rules": { "summary": "…", "certainty": "medium" },
    "mandatory_insurance_if_any": { "auto_liability": "likely_required", "health": "not_universal" }
  },
  "field_status": {
    "entry_documents": "found",
    "max_stay_days": "uncertain",
    "vehicle_import_or_touring_rules": "found",
    "mandatory_insurance_if_any": "partial"
  },
  "evidence_ids": ["ev_1", "ev_2"],
  "conflicts": [],
  "followups_suggested": [
    "请用户确认是否持有加拿大 eTA / 签证以及美国身份文件类型"
  ],
  "metrics": { "browse_tasks_used": 2, "latency_ms": 92000 }
}
```

### 6.3 Search → Web：`BrowseTask`

在现有 Web Agent 的 `goal` 之上，强制增加可抽取 Schema：

```json
{
  "browse_id": "br_01",
  "start_url": "https://www.canada.ca/…",
  "goal": "打开官方入境说明页，提取中国公民相关入境证件要求与停留相关表述",
  "extract_schema": {
    "type": "object",
    "properties": {
      "applies_to": { "type": "string" },
      "required_documents": { "type": "array", "items": { "type": "string" } },
      "max_stay_mentioned": { "type": ["string", "null"] },
      "last_updated_on_page": { "type": ["string", "null"] },
      "caveats": { "type": "array", "items": { "type": "string" } }
    },
    "required": ["required_documents"]
  },
  "allowed_actions": ["click", "type", "scroll", "wait", "finish"],
  "limits": { "max_steps": 12, "timeout_sec": 90 },
  "viewport": { "width": 1280, "height": 800 }
}
```

### 6.4 Web → Search：`BrowseResult`

```json
{
  "browse_id": "br_01",
  "status": "ok|partial|failed|needs_human|paused_for_login|paused_for_captcha|cancelled_by_timeout",
  "final_url": "https://…",
  "extracted": { },
  "evidence": {
    "excerpts": ["…"],
    "screenshot_paths": ["…"],
    "dom_text_hash": "sha256:…"
  },
  "effect_stats": {
    "steps": 7,
    "unchanged_steps": 2,
    "escalations": 0
  },
  "resume_handle": null,
  "steps_taken": 7,
  "error": null
}
```

### 6.5 版本与兼容

- 契约文件放在 `schemas/v1/*.json`
- 破坏性变更升主版本；新增可选字段为兼容变更
- 运行时校验：入站失败直接返回 `schema_validation_error`，禁止“尽量解析”

---

## 7. 能力域（Capability）规范 — 可扩展核心

每个能力域是一个插件，统一实现下列接口。

### 7.1 Capability Plugin 接口

```text
capability_id: str
version: semver
input_schema / output_schema
hard_constraints: list[ConstraintSpec]   # 失败则 blocked
soft_constraints: list[ConstraintSpec]   # 仅警告/打分
plan_hooks:
  - on_trip_init(brief) -> list[SearchTask|ToolCall]
  - on_route_ready(route) -> list[SearchTask|ToolCall]
  - on_leg_ready(leg) -> list[…]
  - on_finalize(plan) -> ValidationReport
tool_bindings: list[tool_name]
web_fallbacks: list[seed_url_templates]
cache_ttl: duration
risk_level: low|medium|high|legal_sensitive
```

### 7.2 首期必须实现的能力域

#### C1. `route_maps` — 路线与地理

| 项 | 规范 |
|----|------|
| 主路径 | Google Maps Platform：Directions / Routes API、Geocoding、Places、Distance Matrix |
| Planner 职责 | 生成候选路线、日均里程切分、规避限高/陡坡（若有数据） |
| 输出 | `route_polyline`、`legs`、`eta`、`tolls_est`、`border_candidates` |
| 扩展点 | 未来可切换 Mapbox；RV 专用路网（避开低桥）作为子插件 |

**实现要求：**

- 车辆高度/长度/重量作为路线偏好参数传入（若 API 不支持，则后置用 Places/标注库校验）
- 所有路线结果缓存键包含车辆尺寸哈希

#### C2. `rv_services` — 沿途 RV 停靠与补给

必须覆盖的服务类型（可枚举扩展）：

| service_type | 说明 |
|--------------|------|
| `overnight_parking` | 过夜停车（营地/博主点/Walmart 等，需注明政策不确定性） |
| `dump_station` | 黑水/灰水排放 |
| `fresh_water` | 加水 |
| `propane` | 丙烷填充 |
| `fuel` | 加油（含大型车辆友好） |
| `power_hookup` | 电力挂钩 |
| `rv_repair` | 维修 |
| `laundry` / `shower` | 生活设施 |

**检查逻辑：**

1. 按路线 corridor（路线缓冲带，默认 15–30 km）检索 POI；
2. 按每日行程的水量/排污预估，标记 `must_stop_before`；
3. 输出候选点 + 证据 + 营业时间/季节性关闭风险；
4. 无可靠数据时标记 `unknown`，由 Planner 降低该日可行性分或改线。

**数据源策略：**

- Tool：Google Places + 专用 RV POI 数据集（可后续接入）
- Web 兜底：营地官网、市政 dump station 列表页

#### C3. `immigration_stay` — 签证、身份、可停留天数

| 检查项 | 要求 |
|--------|------|
| 人员证件有效期 | 护照/签证/永居卡相对行程结束日的缓冲（默认 ≥ 6 个月或按目的地规则） |
| 入境许可 | eTA、签证、ESTA、eVisitor 等 |
| 停留上限 | 结构化为区间 + 不确定性说明，禁止给出绝对法律保证 |
| 车辆 | 临时入境、担保金、保险证明、车牌/登记 |
| 跨境宠物/食品 | 作为可选子能力预留 |

**硬约束示例：**

- 证件在出行前过期 → `blocked`
- 目的地明确要求签证且用户无记录 → `blocked` 或 `needs_user_input`

**合规要求：**

- `risk_level = legal_sensitive`
- 输出必须含免责声明字段 `disclaimer`
- 优先官方政府域名白名单

#### C4. `health_insurance` — 医保覆盖与强制要求

| 检查项 | 要求 |
|--------|------|
| 用户保单覆盖地域/日期 | 与行程交集校验 |
| 当地强制医疗/旅行险 | 如部分国家入境强制证明 |
| 车辆责任险跨境 | 与医保分字段，避免混为一谈 |
| 急救撤离 | 标记有/无/未知 |

缺口处理：`partial` + 追问用户上传保单要点（非全文件 OCR 除非用户授权）。

#### C5. `weather` — 天气与季节风险

- Tool：气象 API（逐日/逐小时）
- 对每条 leg 标注：极端高温、暴风雪、山火烟雾、洪水、大风（对高侧风 RV 敏感）
- 软约束默认；若官方封路预警可升级为硬约束（依赖路况插件）

#### C6. `local_events` — 当地事件

- 音乐节、庆典、大型体育赛事、毕业季等导致营地满员/交通管制
- Tool：Ticketmaster / PredictHQ / 市政活动日历（可配置）
- Web 兜底：当地旅游局页面
- 输出：事件窗口、影响半径、对 overnight 可用性的冲击评分

### 7.3 扩展能力域（预留 ID，不阻塞首期）

| capability_id | 用途 |
|---------------|------|
| `road_closures` | 施工、山火封路、冬季封闭 |
| `fuel_price` | 沿途油价 |
| `campground_booking` | 可用性与预订（人工确认后执行） |
| `border_wait` | 口岸等待时间 |
| `emissions_low_zones` | 低排放区 / 城市限行 |
| `cell_coverage` | 信号覆盖（偏远地区） |
| `wildfire_air_quality` | 空气质量 |
| `pet_rules` | 宠物入境与营地政策 |

扩展流程见第 10 章。

---

## 8. Planner 编排规范

L1 必须基于 `agent_runtime` 的 TaskGraph 实现（见 2.5），下列流水线是**初始 plan 模板**，不是不可变脚本。

### 8.1 标准规划流水线（可动态裁剪与重编排）

```text
1. Ingest        解析 TripBrief + Profile，补全地理编码
2. Select Caps   根据跨境/季节/车辆激活 Capability
3. Route Draft   route_maps 生成 1..N 条候选路线并按日切分
4. Fan-out       并行派发：rv_services / weather / events / immigration / insurance
5. Constraint    硬约束评估 → 不可行则 replan：改线、加 Search、或 ask_human
6. Overnight     为每日选择过夜与补给节点
7. Synthesize    生成 ItineraryPlan + RiskReport
8. Reflect       缺口？冲突？ → add_tasks 或追问用户
9. Present       向用户展示可解释计划与待确认项
```

任一步的 Result 都可触发 `replan`（例如用户画布提交 `avoid_area` → 取消部分 overnight 搜索并新增绕行 route tool）。

### 8.2 任务 DAG 规则

- **默认可并行**：天气、事件、医保、签证（彼此无数据依赖时）
- **有依赖**：`rv_services`、`local_events` 依赖初步路线走廊
- **闸门**：任何 `legal_sensitive` 能力在 `confidence < 0.6` 时不得自动标为通过
- **幂等**：所有 SearchTask 必须带 `idempotency_key`，便于缓存与断点续跑
- **重编排**：`max_replan_count` 默认 ≥ 5；每次写入 `replan_log`

### 8.3 反思（Reflection）触发条件

| 触发 | 动作 |
|------|------|
| 硬约束失败 | 生成改线方案或暂停并提问；TaskGraph add/cancel |
| 关键字段 `unknown` | 追加 SearchTask 或要求用户补充 |
| 证据过期 | 强制刷新（add 新 Search，cancel 过期证据依赖） |
| 两源冲突 | 提升官方源权重；仍冲突则 `needs_user_input` |
| Web Agent 失败率高 | 降级为“人工链接清单”模式，不阻断整个行程草稿 |
| 画布标注 | 解析为约束后 replan 受影响 legs |

任务结束后，Planner 另走第 4 章学习闭环：将「有效扇出顺序 / 追问时机」蒸馏为 Index 策略卡（脱敏），不得把单次签证结论写入 Fixed。

### 8.4 输出可解释性（必须）

每个重要结论附带：

- 依据的 `evidence_ids`
- 影响的 `leg_id` / `person_id`
- 若忽略该风险会发生什么（一句话）

---

## 9. Search Agent 编排规范

L2 同样基于 `agent_runtime`；作为独立包时可在无 Planner 的情况下直接服务其他应用。

### 9.1 内部循环（含重编排）

```text
Receive SearchTask
  → plan_initial(SearchPlan as TaskGraph)
  → loop:
        run ready nodes (cache|tool|browse|merge)
        on result:
          if field still unknown → add browse/tool (官方源优先)
          if sources conflict → add verify browse / ask_human
          if browse needs_human/paused → bubble event; pause graph node
          if budget hit → stop partial
        replan until stop_condition
  → Merge & Conflict Resolve
  → Return SearchResult (+ followups_suggested 供上层再编排)
```

### 9.2 源优先级

1. 会话内缓存（未过期）
2. 官方 API / 结构化数据集
3. 政府/官方域名网页（白名单）
4. 知名机构/营地平台
5. UGC（论坛、Reddit）— 仅作软线索，默认 `confidence ≤ 0.4`

### 9.3 停止条件（必须实现）

- `required_fields` 均 `found` 或明确 `uncertain` 且已尝试官方源
- 达到 `max_browse_tasks` / `max_wall_time_sec` / `max_replan_count`
- 连续两次 Browse 无新信息 → 停止并 `partial`

---

## 10. Web Agent 对接规范（基于现有文档的增强）

现有实现（Playwright + Ollama Qwen2.5-VL + ReAct）作为 L3 基线，开发时按下列规范升级，而不是推倒重来。

> 评价与立场（针对实测痛点）：「很多时候不会用日期控件」是截图 Agent 的典型短板——模型能「看见」日历，却缺少可复用的操作程序与**动作是否生效**的反馈。  
> **截图 → 操作 → 再截图比较** 应成为 L3 的一等公民，而不是可选日志。多次失败后请用户在画布上指导、成功后写入记忆，与第 4、19 章完全同向，强烈建议作为硬规范。

### 10.1 必须增强项

| 项 | 规范 |
|----|------|
| 输入 | 从裸 `goal` 字符串升级为 `BrowseTask`（含 `extract_schema`） |
| 输出 | 必须返回 `BrowseResult`，不仅 `finish`；含验效与暂停状态 |
| 动作集 | 保留 click/type/scroll/wait/finish；新增 `extract`、`navigate`；可选 `press_key` / `hover` |
| 感知主路径 | **截图为主**，DOM 文本为辅；决策输入至少包含当前帧截图 |
| 验效 | **每次动作后强制截图差分**（见 10.4）；无变化则记失败并换策略 |
| 域名限制 | `allowed_domains` 白名单；禁止任意跳转到非任务域 |
| 人工闸门 | 登录墙 / 验证码 / 支付 / 连续失败 → 暂停或升级用户（见 10.6、10.7） |
| 产物 | 每步 `before.png` / `after.png` / diff 元数据 / thought 写入 `artifacts/{browse_id}/` |
| 并发 | 浏览器上下文池；默认每任务独立 context |
| 模型接口 | 经 **LLM Provider Hub** 调用（默认本地 Ollama）；禁止业务代码写死 `localhost:11434` |
| 提示词 | 原内联 prompt 外置；另增 `verify_effect.v1.md`、`escalate_human.v1.md` |
| 记忆 | 控件技能 + 人工教过的解法入 Index；失败模式可检索 |

### 10.2 与上层的责任切割

- Search 负责写清楚：要什么字段、从哪类官网开始、成功长什么样
- Web 只负责：打开、操作、抽取、验效、回报；卡住则结构化升级
- 禁止 Web Agent Prompt 中塞入完整旅行上下文（降低幻觉与泄密面）
- 用户指导经 UI → Planner →（必要时）带标注的 Browse 续跑指令回到 Web，不由 UI 直连点选驱动（调试模式可例外，仍须记账）

### 10.3 本地资源假设与云端切换

- GPU：RTX 4090 24GB（本地默认）
- 默认模型：`qwen2.5-vl:7b` via Ollama（可配置）
- L1/L2 文本模型与 L3 VL **分角色配置**，可分别指向本地或云端（见第 20 章）
- 切换云端时：截图仍默认本地处理优先；若走云端多模态，必须显式同意且脱敏（见 20.5）

### 10.3.1 L3 子目标级自主编排

L3 不只是「单步 ReAct」，必须维护 **subgoal TaskGraph**（见 2.5.3）：

```text
BrowseTask.goal
  → 初始子目标例：到达页 → 处理障碍（cookie/登录）→ 定位控件 → 填值 → 抽取 → 校验
  → 页面反馈后可 add：关闭广告、切换月份、打开日历、escalate_human
  → 子目标内再跑观察-行动-差分循环
```

独立复用时：其他应用只提交 `BrowseTask`，不必感知 RV；登录暂停与画布升级通过事件回调交给宿主。

### 10.4 核心闭环：观察 → 行动 → 截图差分验效

每一步必须遵守：

```text
1. capture before_shot (必存盘)
2. 检索 Index：domain + widget_hints + 相似 failure_pattern / human_taught_fix
3. 模型决策 action（可参考召回的控件技能）
4. 执行 action
5. 等待稳定（networkidle 或固定 debounce，可配置）
6. capture after_shot (必存盘)
7. effect_check(before, after) → changed | unchanged | uncertain
8. 若 unchanged：计入 fail_streak，禁止原样重复同一 action+坐标
9. 若 changed：重置 fail_streak，更新 Dynamic scratchpad
10. 若达成 extract / finish 条件 → 结束；否则回到 1
```

#### 10.4.1 差分如何做（分层，由简到繁）

| 级别 | 方法 | 用途 |
|------|------|------|
| L0 | 像素哈希 / 降采样 MSE；忽略底部时钟等 mask 区 | 快速判断「有没有画面变化」 |
| L1 | 结构性：视口内大块区域差异 bbox | 告诉模型「哪里变了」 |
| L2 | VL 简述：before/after 两图 +「动作是否达到意图」 | 意图级验效（日期是否填上、弹层是否打开） |

规范要求：

- **至少实现 L0 + L2**；L1 强烈建议（便于画布高亮变化区给用户）
- `effect_check` 结果写入 step 日志：`{changed, diff_score, intent_matched, notes}`
- `intent_matched=false` 即使画面有变化（如误点广告）也视为本步失败

#### 10.4.2 决策 JSON 增补字段

在原有 thought/action 之上增加：

```json
{
  "thought": "…",
  "action": "click|type|scroll|wait|extract|finish|escalate_human|pause_for_login",
  "expected_effect": "日期输入框应显示 2026-07-01，或弹出日历面板",
  "widget_guess": "date_picker|select|modal|unknown",
  "selector": "…",
  "x": 0,
  "y": 0,
  "text": "",
  "is_finished": false
}
```

执行后由运行时写入：

```json
{
  "effect": {
    "changed": true,
    "intent_matched": false,
    "diff_score": 0.12,
    "before_path": "artifacts/br_01/step_05_before.png",
    "after_path": "artifacts/br_01/step_05_after.png"
  }
}
```

下一轮 Prompt **必须**带上上一轮 `expected_effect` 与 `effect` 摘要（及可选 after 图），逼模型基于验效反思，而不是盲点。

### 10.5 难控件策略（日期控件等）

日期/下拉/级联是实测高频失败点，规范如下：

1. **先检索 `widget_skill`**：`widget_guess=date_picker` 时注入通用程序（打开面板 → 切月 → 点日 → 确认输入框文本）
2. **优先可访问性/DOM 捷径**（在截图主路径之外的增强，不替代截图验效）：
   - 若存在 `input[type=date]` / `aria` 日期输入，优先 `fill` ISO 日期再截图验效
   - 若可键盘输入，尝试 type + Tab/Enter，再验效
3. **截图路径**：识别「日历弹层是否出现」；未出现则换点击目标，禁止连点同一坐标
4. **站点特例**：成功后蒸馏为 `site_playbook` + `widget_skill`（含 domain、步骤摘要、**不含**用户数据）

Fixed 记忆中只放**通用原则**（「先确认弹层出现再点日期」）；具体站点坐标只进 Index，并带 `last_success_at`。

### 10.6 多次失败 → 升级用户（画布指导）

| 条件 | 行为 |
|------|------|
| 同一子目标 `fail_streak >= 3` | 自动 `escalate_human` |
| 同一步 `intent_matched=false` 连续 2 次且 diff≈0 | 可提前升级 |
| 总步数触顶仍未完成 | 升级或 `failed`（由 BrowseTask.limits 决定） |

升级时 Web Agent 产出：

```json
{
  "status": "needs_human",
  "reason": "widget_stuck",
  "widget_guess": "date_picker",
  "canvas_post": {
    "layer": { "kind": "screenshot", "image_ref": "…/after.png" },
    "agent_marks": [
      { "type": "rect", "intent": "highlight_answer", "note": "我尝试操作的日期区域" }
    ],
    "ask_user": {
      "prompt": "请在图上标出应点击的位置，或写出正确操作步骤",
      "expected_intents": ["click_here", "read_this_region", "text_pin"]
    }
  },
  "attempts_summary": ["…"]
}
```

用户经画布提交后：

1. Planner/Search 组装 **续跑 BrowseTask**（带 `human_hints`：归一化点击点、短文本步骤）
2. Web Agent **同一 browser context 恢复**（默认），从暂停处继续，而不是整页重开（除非用户刷新或 session 丢失）
3. 若续跑成功 → Distill `human_taught_fix`（脱敏）入 L3 Index，并可选导出摘要到 L2

### 10.7 登录 / 验证码：暂停等待用户

与「操作不会」不同：登录是**权限门**，禁止模型猜密码或绕过。

#### 10.7.1 检测信号（任一命中应暂停）

- URL/标题含 login、signin、sso
- 截图/DOM 出现密码框、OTP、验证码控件
- 连续跳转至 IdP 域名（即便在白名单扩展列表）
- HTTP 401 后的登录页

#### 10.7.2 暂停协议 `pause_for_login`

```text
检测到登录墙
  → status = paused_for_login
  → 保留 browser context + storage_state 句柄
  → CanvasPost：当前登录页截图 + 文案「请在弹出的浏览器窗口完成登录，完成后点继续」
  → UI 显示「我已登录，继续」按钮
  → 用户确认后：Web Agent 再截图验效（登录表单消失 / 出现目标站内容）
  → 成功则继续原 BrowseTask；失败则再次暂停或 needs_human
```

规则：

- **有头模式**优先（用户本机可见浏览器）；远程部署则需受控的远程桌面/专用登录窗，首期以本机有头为准
- 密码、Cookie 不进对话日志明文；`storage_state` 仅存本地加密会话池，按 domain 隔离
- 支付/验证码同理：`paused_for_captcha` / `paused_for_payment`（支付默认只指导不代付）
- 超时（如 15 分钟无继续）→ 任务 `cancelled_by_timeout`，释放 context

#### 10.7.3 BrowseResult 状态扩展

```text
ok | partial | failed | needs_human | paused_for_login | paused_for_captcha | cancelled_by_timeout
```

上层编排器必须能 **resume(browse_id)**，而不是对暂停态当失败丢弃。

### 10.8 成功后的记忆（解决之法）

任务成功或「曾升级用户后成功」时，强制跑 Distill：

| 产出 kind | 内容要求 |
|-----------|----------|
| `widget_skill` | 控件类型、通用步骤、验效标准（expected_effect 模板） |
| `site_playbook` | domain + 任务类型 + 步骤启发式（禁止绝对坐标写死为唯一手段） |
| `human_taught_fix` | 用户 intent、相对区域描述、成功步数；PII 必剥除 |

Gate：连续成功 ≥2 或含 human_taught 且回归未恶化 → 允许 Index；晋升 Fixed 仍走人工（控件绝对坐标永不进 Fixed）。

### 10.9 与截图存盘策略

```text
artifacts/{browse_id}/
  step_001_before.png
  step_001_after.png
  step_001_meta.json    # action, expected_effect, effect, thought
  …
  final.png
  session_summary.json
```

- 默认全量保留至任务结束；可配置「仅保留失败步 + 最后成功步」以省磁盘
- 升级用户时至少上送：最后一次 before/after、差异 bbox、attempts_summary

---

## 11. Tool Hub 规范

### 11.1 Tool 定义格式

```json
{
  "tool_name": "google_routes_compute",
  "version": "1.0.0",
  "auth": "env:GOOGLE_MAPS_API_KEY",
  "input_schema": {},
  "output_schema": {},
  "timeout_sec": 30,
  "rate_limit": "50/min",
  "retry": { "max": 3, "backoff": "exponential" },
  "cost_tag": "maps"
}
```

### 11.2 首期 Tool 清单

| Tool | 用途 | 被谁调用 |
|------|------|----------|
| `google_geocode` | 地名解析 | Planner |
| `google_routes` | 路线规划 | Planner |
| `google_places_nearby` | RV/营地/加油站等 | Search / Planner |
| `weather_forecast` | 沿途天气 | Search |
| `events_search` | 事件查询 | Search |
| `insurance_rule_lookup` | 强制保险规则表（自建） | Search |
| `immigration_rule_lookup` | 签证规则摘要表（自建，定期审计） | Search |

自建规则表必须带 `reviewed_at` 与 `source_urls`；过期自动降级为 Web 核实。

---

## 12. 扩展机制（新增能力时怎么做）

新增例如 `border_wait` 时，按清单执行（缺一不可）：

1. 在 `capabilities/border_wait/` 添加插件与 Schema
2. 注册到 Capability Registry（触发条件：`cross_border == true`）
3. 若有 API：加 Tool；若无：配置官方 seed URL 模板
4. 定义硬/软约束及对 `ItineraryPlan` 的写入字段
5. 补充 SearchTask 样例与评测集（至少 5 个场景）
6. 更新免责声明（如涉及口岸/法律）
7. **禁止**修改 L1/L2/L3 核心循环代码，除非契约升级

---

## 13. 工程结构建议

```text
rv/
├── docs/
│   ├── RV_Travel_Planner_Dev_Spec.md          # 本规范
│   └── local_web_agent_architecture.md        # L3 基线
├── schemas/v1/
│   ├── trip_brief.json
│   ├── search_task.json
│   ├── search_result.json
│   ├── browse_task.json
│   ├── browse_result.json
│   ├── itinerary_plan.json
│   ├── memory_item.json
│   ├── task_graph.json                        # 通用本层任务图
│   └── replan_op.json
├── packages/
│   ├── agent_runtime/    # TaskGraph 编排/重编排/预算/事件（三层共享，无业务域）
│   ├── agent_planner/    # L1 可独立发布
│   ├── agent_search/     # L2 可独立发布
│   ├── agent_web/        # L3 可独立发布
│   ├── llm_provider/     # 本地/云端统一调用（OpenAI 兼容 + 专用适配器）
│   ├── contracts/
│   ├── tool_hub/         # 可被宿主裁剪注册
│   ├── capabilities/     # RV 域插件（仅宿主依赖）
│   ├── constraint_engine/
│   ├── prompt_registry/
│   ├── memory/
│   └── observability/
├── apps/
│   ├── rv_host/          # RV 旅行规划宿主（组合 L1+L2+L3+capabilities+UI）
│   │   └── web_ui/       # 对话区 + 协作画布
│   └── examples/         # 单层复用示例（only_web / search_plus_web）
├── data/
│   ├── memory_index/
│   └── profile_store/
├── artifacts/
├── tests/
│   ├── unit/
│   ├── contract/
│   ├── reuse/            # 验证无 RV 依赖即可 import 并跑通单层
│   ├── prompt_lint/
│   └── scenarios/
└── .env.example
```

语言建议：**Python 3.11+**（与现有 Playwright 脚本一致）。  
发布形式：优先 monorepo 多包；`agent_web` / `agent_search` / `agent_planner` / `agent_runtime` 可分别 `pip install`（或等价打包），**不强制**安装 `capabilities` 与 `rv_host`。

---

## 14. 配置、安全与合规

### 14.1 配置

- 所有密钥仅环境变量 / 本地 secret store
- 模型名、温度、max_steps、corridor_km、缓存 TTL 均配置化
- **LLM**：`llm.yaml`（或等价）按角色指定 provider；见第 20 章
- 功能开关：`ENABLE_WEB_AGENT`、`ENABLE_CROSS_BORDER`、`ENABLE_MEMORY_WRITE`、`ENABLE_MEMORY_PROMOTION`、`ALLOW_CLOUD_VISION` 等
- 记忆：每层 `max_retrieved_tokens`、Index TTL、Dynamic 配额、Gate 严格级别

### 14.2 安全

- Web Agent 域名白名单 + 禁止文件下载执行
- 用户证件图片默认不上传云端；本地 OCR 需显式同意
- Trace 中脱敏：证件号、保单号、精确住址
- **记忆写入必经 Redactor**；Index 与 Profile Store 物理或逻辑隔离
- 禁止模型自行指定任意记忆路径写入；只允许调用受 Gate 保护的 `memory.propose` API

### 14.3 合规文案（产品层必须展示）

系统提供的签证、停留、保险信息仅为**检索整理与决策辅助**，不构成法律或保险建议；入境与承保以官方与保险公司当时裁定为准。  
技能记忆中的经验**不得**替代当次检索得到的 Evidence。

---

## 15. 质量、评测与验收

### 15.1 合同测试

- 所有层间消息必须通过 JSON Schema
- 对 Web 决策 JSON 做严格解析；失败重试 ≤ 2 次

### 15.2 场景验收（首期最低集）

| ID | 场景 | 通过标准 |
|----|------|----------|
| S1 | 加州州内 7 日 RV 环线 | 产出按日行程 + 沿途 dump/water 候选 |
| S2 | 美国 → 加拿大跨境 | 列出证件缺口；无签证信息时 status≠feasible 伪装通过 |
| S3 | 盛夏沙漠路段 | 天气高温警告进入 soft_warnings |
| S4 | 目的地周末大型音乐节 | 事件影响过夜推荐 |
| S5 | 官方页可打开 | BrowseTask 能抽取 required_fields 或明确失败 |
| S6 | 含日期控件的表单页 | 能填入目标日期或 fail_streak 后升级用户；禁止无差分盲点 |
| S7 | 需登录才能继续 | 进入 `paused_for_login`，用户登录后 resume 成功或超时取消 |
| S8 | 用户画布点选纠正误操作 | 续跑成功并写入 `human_taught_fix` 候选 |
### 15.3 可观测验收

一次完整规划必须能导出：

- 任务 DAG 图
- 每个 Search/Browse 的耗时与费用标签
- 证据包（可点击回源）
- 提示词版本（`prompt_id@version`）与注入的 Fixed 版本
- 本轮检索到的 Index `memory_id` 列表及是否被 Gate 拒绝的候选

### 15.4 记忆与提示词验收

| 项 | 通过标准 |
|----|----------|
| 提示词外置 | 业务代码无超标内联系统提示；`prompt_lint` 通过 |
| 三分记忆 | 每层均可演示 Fixed 注入、Dynamic 读写、Index 召回 |
| 学习闭环 | 成功任务可蒸馏出候选策略卡；失败可出 failure_pattern |
| 门禁 | 含 PII 或 UGC 法律断言无法写入 Fixed |
| 能力提升 | 同场景回归：步数/SearchTask 数不劣于无记忆基线 |

### 15.5 独立复用与重编排验收

| ID | 标准 |
|----|------|
| R1 | 在无 `capabilities`/`rv_host` 依赖下可 `import agent_web` 并跑通示例 BrowseTask |
| R2 | 同理 `agent_search` 可注入 mock web/tool 跑通 SearchTask |
| R3 | 任一层执行中出现缺口/冲突/差分失败时，`replan_log` 出现 `add` 类操作 |
| R4 | 触达 `max_replan_count` 时停止且不死循环 |
| R5 | TaskGraph 各 revision 可导出回放 |
---

## 16. 分阶段实施路线

### Phase 0 — 地基（1 周量级）

- 固化 `schemas/v1`（含 `memory_item`、`task_graph`、`replan_op`）
- 落地 `agent_runtime`（TaskGraph + replan + 预算）骨架
- 落地 `llm_provider`：至少 `ollama` + 一个云端 OpenAI 兼容适配器；配置切换冒烟测试
- 拆包：`agent_web` / `agent_search` / `agent_planner` 目录边界清晰；`tests/reuse` 断言无 RV import
- 建立 `prompt_registry` + 各包内 `prompts/system|templates` 骨架（先把现有 Web Agent 内联提示词外置）
- Web Agent：BrowseTask/BrowseResult + before/after 截图 + L0 差分 + `expected_effect`
- 最小宿主 `rv_host` 串行编排 + artifacts 落盘
- DynamicStore 先落地；Index 可先本地 JSON
- Web UI U0：对话 + 只读贴图

### Phase 1 — 垂直闭环

- Planner 骨架 + `route_maps` + `weather`
- Search 能对单一能力完成 tool/web 路由
- L3：`effect` 意图验效（L2 VL）、`fail_streak`→`escalate_human` 雏形
- `pause_for_login` 最小实现（有头浏览器 + 用户点继续）
- 每层 Reflect → Distill → Gate（默认只写 Index，不晋升 Fixed）
- 场景 S1、S3 跑通；加场景 **S6 日期控件**、**S7 登录暂停**

### Phase 2 — RV 与事件

- `rv_services` + `local_events`
- 走廊 POI 与按日补给约束
- L2/L3 Index 开始沉淀源路由与站点 playbook
- Web UI **U2 就绪**：路线避让多边形、推荐营地点选 → 触发 L1 replan（为 Checkpoint 2 铺路）

### Phase 3 — 跨境合规敏感能力

- `immigration_stay` + `health_insurance`
- 官方源白名单、免责声明、人工确认闸门
- 法律敏感域：**禁止**自动晋升 Fixed；Index 仅官方源高权
- 场景 S2、S4、S5
- **协作画布与规划联调验收通过**（Checkpoint 2，见 16.5）；跨境场景下画布标注仍可改线

### Phase 4 — 硬化与扩展

- 并行 DAG、缓存、评测集、插件脚手架 CLI
- 记忆回归评测与 playbook 自动降权
- Fixed 晋升工作流（人工审批 UI/CLI）
- 预留能力域按需接入
- **系统全场景验收报告**自动生成（Markdown → 可下载 PDF）
- 行程 **GPX**（及可选 GeoJSON）样例导出，便于导入导航 App
- Checkpoint 3 用户审阅通过（见 16.5）

### 16.5 用户极简 Checkpoint（阶段门禁）

> 来源：外部评审建议（Gemini）。采纳理由：工程 Phase 再完整，也需要**用户 3–5 分钟能亲手确认**的体验门禁，否则「做完了」只停留在开发者场景测试。  
> 下列 Checkpoint **不替代**第 15 章自动化验收，而是每个大阶段结束时的**产品体验抽检**。未通过则不得宣称该阶段完成。

| 节点 | 对应阶段 | 触发条件（工程就绪） | 用户极简操作 | 预估耗时 | 通过标准 |
|------|----------|----------------------|--------------|----------|----------|
| **Checkpoint 1** | Phase 1 结束 | L3 登录拦截就绪：`paused_for_login` + 有头浏览器 +「继续」恢复 | 在弹出的真实浏览器窗口完成一次**测试站点**登录，回到 UI 点「继续」，观察智能体自动恢复并继续原 BrowseTask | ~3 分钟 | 状态从 `paused_for_login` → 续跑成功或明确报错；无需重启整个任务 |
| **Checkpoint 2** | Phase 3 结束（能力不晚于 Phase 2 就绪） | 协作画布联调就绪：U2 避让多边形 / 营地点选 → Planner replan | 在 Web 画布上画一个「避让多边形」，**或**点击一个推荐营地；确认行程/路线随之更新 | ~3 分钟 | 对话区出现理解确认；TaskGraph/`ItineraryPlan` 可见约束变化或 overnight 变更；有 `replan_log` |
| **Checkpoint 3** | Phase 4 结束 | 系统验收跑通：全场景报告 + 导出 | 审阅自动生成的《系统全场景验收报告》，下载离线 **PDF** 与 **GPX** 样例，确认图文效果与导航可用性 | ~5 分钟 | 报告覆盖 S1–S8（及当时已启用场景）结论；GPX 可被常用导航/地图工具打开；PDF 含路线摘要与关键风险 |

**执行约定：**

1. 每个 Checkpoint 提供一键脚本或 UI 入口（如「运行 Checkpoint 1 演示」），用户不必手写配置。
2. Checkpoint 1 使用**专用测试站点或 staging 账号**，禁止要求用户用真实银行/政府账号做门禁演示（真实登录能力在日常使用中另测）。
3. Checkpoint 2 默认行程包预置（含 1 条走廊与 ≥2 个营地候选），保证 3 分钟内可点可画。
4. Checkpoint 3 的报告由 CI 或 `make acceptance-report` 生成，用户只审阅与抽查导出物。
5. 记录：每次 Checkpoint 结果写入 `artifacts/checkpoints/CPn_YYYYMMDD.md`（通过/失败、耗时、截图）。

**与 Phase 的对齐说明：**

- Checkpoint 1 ↔ Phase 1 的 `pause_for_login` / S7，一一对应。
- Checkpoint 2 的**体验**放在 Phase 3 结束门禁（与评审建议一致），但 **U2 工程实现前移到 Phase 2**，避免拖到合规阶段才开始做画布。
- Checkpoint 3 倒逼 Phase 4 必须交付「可给人看的验收包」，而不仅是开发者测试绿勾。

---

## 17. 决策记录（已拍板）

| 决策 | 选择 | 理由 |
|------|------|------|
| 架构 | 三层 Agent + 插件能力域 | 匹配“规划自编排 → 搜索自编排 → 网页执行”诉求 |
| 网页自动化 | 沿用本地 VL + Playwright ReAct | 复用现有文档与 4090 本地推理 |
| 路线 | Google Maps API 优先 | 成熟、文档全，适合作为 Planner 一等公民 Tool |
| 扩展 | Capability Plugin，不改核心循环 | 后续加边境等待、封路等零侵入 |
| 合规信息 | 证据化 + 不确定显式化 | 降低幻觉导致的高风险错误 |
| 提示词 | 与代码分离，经 Prompt Registry 装配 | 可版本化、可回滚、可与记忆统一治理 |
| 记忆 | 每层独立；Fixed / Dynamic / Index 三分 | 支撑持续学习，又避免把流水账写成“宪法” |
| 学习 | Reflect→Distill→Gate；Fixed 需晋升审批 | 防记忆投毒与过时政策固化 |
| 隔离 | Agent 技能记忆 ≠ 用户行程数据 | 隐私与可共享经验解耦 |
| 人机界面 | Web 对话 + 协作画布 | RV 决策强依赖地图/截图；标注比纯文本更不易歧义 |
| L3 感知 | 截图为主 + 动作后差分验效 | 解决「点了没反应还继续盲点」；日期等控件可沉淀技能 |
| L3 人机 | 失败升级画布指导；登录暂停等待用户 | 承认 VL 操作上限；成功解法写入记忆 |
| 复用 | L1/L2/L3 独立包 + 共享 runtime；RV 仅为宿主 | 其他应用可单层或组合嵌入 |
| 编排 | 每层自有 TaskGraph，支持按结果重编排（含 add） | 避免一次性死计划；层内自治、层间契约 |
| 阶段门禁 | 采纳用户极简 Checkpoint 1/2/3 | 用 3–5 分钟真机体检补齐「开发者测试通过 ≠ 可用」 |
| LLM | Provider Hub；每层角色可独立切本地/云端 | 业务与提示词不绑死 Ollama；云端默认不传未脱敏截图 |

---

## 18. 开放问题（实现前需产品确认）

1. 目标出行地理范围首期是否仅 **美加** ，还是包含墨西哥/欧洲？
2. ~~规划器文本模型本地还是云端~~ **已拍板机制：可切换**（默认 L1/L2/L3 本地；云端按角色配置，见第 20 章）。首期默认云端厂商选哪家仍可定。
3. 用户是否接受半自动：系统出计划与链接，预订/签证提交人工完成？
4. RV POI 数据是否采购第三方，还是 Google Places + Web 混合？
5. ~~UI 形态~~ **已拍板：Web 对话 + 协作画布**（实现分期见第 19 章）
6. Index 向量库首期选本地（Chroma 等）还是 PGVector？是否需要多用户共享技能记忆？
7. Fixed 晋升是否必须人工，还是允许在非法律域自动晋升（带回归门禁）？
8. 画布首期以「截图/静态地图标注」为主，还是必须嵌入可交互 Google Map？
9. 多用户是否需要同一画布实时协作，还是仅单用户 ↔ 智能体？
10. 登录会话 `storage_state` 保留多久、是否允许跨 trip 复用同一站点登录？
11. 独立包对外是否首期就提供 HTTP API，还是仅 Python in-process 即可？
12. L1 在非 RV 宿主中的通用输入是沿用可扩展 `GoalSpec`，还是要求宿主自写薄适配器？
13. 云端多模态（把网页截图送出）默认策略：禁止 / 需每次确认 / 允许已脱敏自动上传？

---

## 19. Web 对话界面与协作画布

> 评价与立场：**非常值得做**，且与本系统高度契合。RV 规划的核心对象是路线、POI、官网截图、天气走廊——这些用纯文字又慢又容易指错；「智能体贴图 + 用户在图上画」能把意图一次钉死。  
> 但画布不能只是漂亮白板：标注必须变成**结构化空间提示**进入 Planner，否则模型只能「再看一张涂鸦图」而无法稳定利用。

### 19.1 产品形态

左右（或上下可切换）双栏：

| 区域 | 职责 |
|------|------|
| **对话区** | 自然语言、行程摘要、风险列表、OpenQuestions、确认/拒绝按钮 |
| **画布区（Canvas Workspace）** | 展示智能体推送的图层；用户绘制标记；版本化快照 |

原则：

- 对话负责「为什么 / 决定什么」；画布负责「在哪里 / 指哪一块」
- 智能体默认只把**需要用户空间反馈**的图像推上画布，避免刷屏
- 用户未提交的标注对智能体不可见（显式「发送标注给智能体」）

### 19.2 为什么这对 RV Agent 特别有效

| 场景 | 纯文本痛点 | 画布价值 |
|------|------------|----------|
| 选过夜点 | 「第二个看起来不错」歧义 | 圈选具体 POI / 路段 |
| 改线 | 「避开那段山路」边界不清 | 沿路线划禁行区 |
| 官网截图确认 | 「第 3 段说的是不是这个」 | 高亮段落/表格单元格区域 |
| 签证材料 | 描述证件位置费解 | 在扫描件上框出有效期 |
| L3 卡住 | 用户难描述按钮位置 | 在截图上点「点这里」 |

### 19.3 画布对象模型

```text
CanvasSession
  ├── layers[]          # 底图图层（可叠）
  │     ├── map_static / map_interactive / screenshot / diagram / user_upload
  │     ├── image_ref / map_viewport
  │     └── source: agent_id + evidence_id | browse_id | route_ref
  ├── annotations[]     # 用户或智能体标记
  └── revisions[]       # 提交历史，可回放
```

**标注类型（首期必做）：**

| type | 几何 | 典型语义 `intent` |
|------|------|-------------------|
| `point` | 点 | `prefer_stop` / `click_here` / `is_this` |
| `rect` | 矩形 | `read_this_region` / `avoid_area` / `highlight_answer` |
| `polygon` | 多边形 | `stay_inside` / `avoid_area` |
| `polyline` | 折线 | `prefer_route` / `avoid_corridor` |
| `freehand` | 笔迹 | 需同时要求用户选 intent 或附短文本，避免难解析 |
| `text_pin` | 点+文字 | 任意短提示 |

每条标注必须带：

- `annotation_id`、`layer_id`、`geometry`（规范化坐标，见下）
- `intent`（枚举 + 可选 `note`）
- `created_by`: `user` | `agent`
- `target_agent`: 默认 `planner`（由 Planner 决定是否下发给 Search/Web）

### 19.4 坐标系（关键，必须统一）

禁止只存「屏幕像素却不声明空间」。按图层类型：

| 图层 | 坐标语义 |
|------|----------|
| `screenshot` | 归一化 `nx,ny ∈ [0,1]` 相对图像宽高；可选像素并存 |
| `map_static` | 优先 `lat,lng`；若仅有图片则归一化 + 附 `bbox` 地理范围以便反算 |
| `map_interactive` | 直接用 `lat,lng` / GeoJSON |
| 路线叠加 | 点选映射到最近 `route_polyline` 弧段索引 `arc_index` |

回传智能体时，Gateway 负责把几何**解析为**：

```json
{
  "annotation_id": "ann_01",
  "intent": "avoid_area",
  "note": "这段太陡，房车不想走",
  "resolved": {
    "geojson": { "type": "Polygon", "coordinates": [ … ] },
    "affected_leg_ids": ["L2"],
    "nearest_pois": [],
    "screenshot_crop_ref": null
  }
}
```

L3 收到的应是裁剪图 + `click_hint` 归一化点，而不是整张用户桌面截图。

### 19.5 智能体 → 用户：贴图协议 `CanvasPost`

```json
{
  "post_id": "cp_01",
  "from_agent": "planner|search|web",
  "layer": {
    "kind": "screenshot",
    "title": "加拿大入境说明页（摘录）",
    "image_ref": "artifacts/br_01/shot_07.png",
    "url": "https://…",
    "evidence_id": "ev_2"
  },
  "agent_marks": [
    { "type": "rect", "geometry": {…}, "intent": "highlight_answer", "note": "请确认这段是否适用" }
  ],
  "ask_user": {
    "prompt": "请圈出你认为适用的段落，或点选『不适用』",
    "expected_intents": ["read_this_region", "reject", "is_this"]
  }
}
```

规则：

- L3 截图默认先到 Search/Planner，**由 Planner 决定是否上屏**（避免把每个 ReAct 步骤砸给用户）
- 用户开启「调试模式」时可订阅 L3 逐步截图
- 贴图进入画布时写入 Dynamic 记忆索引键，便于对话里引用「上一张图」

### 19.6 用户 → 智能体：标注提交 `AnnotationSubmit`

```json
{
  "canvas_session_id": "cvs_01",
  "revision_id": "rev_12",
  "message": "不要走红圈这段",
  "annotations": [ { "…": "见 19.3" } ],
  "submit_to": "planner"
}
```

Planner 处理流程：

1. 将 `resolved` 几何写入 TripBrief / Constraint（如 `avoid_polygons`）
2. 若 intent 针对网页操作 → 生成带 `click_hint` / `crop` 的追问或新 BrowseTask
3. 在对话区用一句话确认理解（「已把该多边形标为 L2 禁行区」）
4. 触发必要的重规划 / 重搜

### 19.7 与三层 Agent 的边界

| 层 | 可向画布发什么 | 如何消费标注 |
|----|----------------|--------------|
| L1 | 路线图、日切分示意、风险点、综合贴图 | 主消费者；写入约束与改线 |
| L2 | 证据截图、POI 对比图 | 较少直接消费；经 Planner 转发 |
| L3 | 逐步截图（调试或 `needs_human`） | 消费 `click_here` / 区域裁剪提示 |

禁止：Web UI 直接遥控 L3 点击流（绕过契约）。用户标注一律进 Planner 消息总线。

### 19.8 UX 细节（避免画布变成玩具）

1. **意图先于笔迹**：选工具时先选 intent（避开 / 想去 / 看这里 / 点这里），再画
2. **一图一问**：`ask_user` 同时只突出一个主问题
3. **提交即版本**：每次提交生成 revision，可「撤销上次标注」
4. **对话可引用画布**：消息支持插入 `layer_ref` / `annotation_ref` 卡片
5. **移动端**：首期允许「点选 + 矩形」；复杂多边形可桌面优先
6. **无障碍**：任何标注都应有等价文本 `note`；纯笔迹不作为唯一输入

### 19.9 技术选型建议（非强制，可替换）

| 能力 | 建议 |
|------|------|
| 前端 | 本地/自托管 Web（React/Vue 均可） |
| 对话 | 流式事件（SSE/WebSocket）：token、卡片、CanvasPost |
| 画布 | 截图层用 canvas/SVG 标注库（如 tldraw 思想或 Konva）；地图层用 Map 组件 + 自绘 overlay |
| 传输 | 图像用对象存储/本地 artifacts 引用，聊天里不塞 base64 长图 |
| 后端 | UI Gateway 只做会话与坐标解析，不内嵌三层 Agent 逻辑 |

### 19.10 隐私与安全

- 上屏截图默认经过与 Trace 相同的脱敏策略（证件号等）
- 用户上传证件扫描件：仅本地、显式同意、可一键清除
- 画布修订进入 trip 证据包时可选取消；不自动写入跨用户 Index
- 「点这里」类标注不得绕过 L3 域名白名单

### 19.11 分期落地（插入总路线图）

| UI Phase | 内容 | 对齐系统 Phase |
|----------|------|----------------|
| U0 | 对话 Web + 图片只读展示（智能体贴图，用户不能画） | Phase 0–1 |
| U1 | 截图/静态地图上：点、矩形、文本钉 + 提交结构化标注 | Phase 1–2 |
| U2 | 路线 polyline 吸附、禁行多边形、POI 点选改 overnight | Phase 2 |
| U3 | `needs_human` 时 L3 截图 + `click_here` 闭环；可选交互地图 | Phase 3+ |

### 19.12 验收标准

| ID | 标准 |
|----|------|
| U-S1 | 智能体可将 Browse 证据图推到画布并在对话中引用 |
| U-S2 | 用户画「避开」多边形后，Planner 重规划且 RiskReport 可见该约束 |
| U-S3 | 用户在截图点 `click_here`，经 Planner 下发后 L3 能在容差内点击（调试模式可验证） |
| U-S4 | 标注提交必有 `intent`；缺意图则 UI 拦截 |
| U-S5 | 关闭调试时，用户看不到 L3 每步刷屏截图 |

---

## 20. LLM Provider：本地 ↔ 云端切换

> 此前状态：规范仅暗示「可配置 / 开放问题」，**尚未**定义可切换机制。本章补齐。  
> 目标：改配置即可切换，**不改**各层业务代码与提示词文件。

### 20.1 设计原则

1. Agent 只依赖 `LLMClient.chat(...)` / `LLMClient.chat_vision(...)`，禁止直连 Ollama URL 或某云厂商 SDK。
2. **按角色配置**，允许混合：例如 L1/L2 用云端强文本，L3 VL 仍本地（省带宽、保隐私）。
3. 请求/响应经统一观测：`provider`、`model`、`latency`、`token`、`cost_tag` 写入 Trace。
4. 输出一律走同一套 JSON Schema 校验；换模型不换契约。

### 20.2 角色（Role）与默认

| role | 典型用途 | 默认 provider | 默认 model（可改） |
|------|----------|---------------|-------------------|
| `planner` | L1 编排、综合、重编排 | `ollama` | 本地强文本（如 qwen2.5:14b/32b，按显存选） |
| `search` | L2 计划、融合、冲突 | `ollama` | 可与 planner 相同或更小 |
| `web_vl` | L3 截图决策、意图验效 | `ollama` | `qwen2.5-vl:7b` |
| `reflect` | 各层 Distill/Reflect | 跟随本层主角色或独立 | 可更小/更便宜 |
| `embed` | 记忆索引向量 | `ollama` 或本地 sentence 模型 | 按选型 |

### 20.3 配置示例（`config/llm.yaml`）

```yaml
roles:
  planner:
    provider: ollama          # 改成 openai_compatible 即切云端
    model: qwen2.5:14b
    temperature: 0.2
    timeout_sec: 120
  search:
    provider: ollama
    model: qwen2.5:14b
  web_vl:
    provider: ollama
    model: qwen2.5-vl:7b
    temperature: 0.1
  reflect:
    provider: ollama
    model: qwen2.5:7b

providers:
  ollama:
    kind: openai_compatible
    base_url: http://localhost:11434/v1
    api_key_env: null
  openai_compatible:
    kind: openai_compatible
    base_url: ${LLM_CLOUD_BASE_URL}   # 任意云端 OpenAI 兼容端点
    api_key_env: LLM_CLOUD_API_KEY
  # 可选专用适配器（若 SDK 不兼容 OpenAI）
  # anthropic:
  #   kind: anthropic
  #   api_key_env: ANTHROPIC_API_KEY

policy:
  allow_cloud_vision: false           # true 才允许 web_vl 走云端传图
  require_redact_before_cloud_vision: true
  fallback:
    web_vl: ollama                    # 云端失败可回落本地（可关）
```

一键切换示例：仅把 `roles.planner.provider` / `model` 改为云端项，重启或热加载配置即可。

### 20.4 统一接口（示意）

```text
LLMClient.chat(role, messages, response_schema=None, tools=None) -> LLMResponse
LLMClient.chat_vision(role, messages, images[], response_schema=None) -> LLMResponse

LLMResponse:
  content: str | dict
  provider: str
  model: str
  usage: {input_tokens, output_tokens}
  raw_ref: optional artifact id
```

`Prompt Registry` 装配完成后只调用上述接口；**禁止**在 `agent_web` 内 `requests.post(OLLAMA_API_URL)`。

### 20.5 隐私与云端策略

| 数据 | 本地 | 云端 |
|------|------|------|
| 纯文本编排（TripBrief 脱敏后） | 允许 | 允许（仍建议脱敏证件号） |
| 网页截图 / 画布图 | 默认 | 仅当 `allow_cloud_vision=true` 且经 Redactor；证件类默认拒绝 |
| 用户密码、storage_state | 永不送模型 | 永不送模型 |
| 记忆 Index 原文含 PII | 禁止 | 禁止 |

UI 在首次启用云端视觉时应提示确认；Trace 标记 `cloud_vision=true` 便于审计。

### 20.6 能力差异与降级

- 云端模型若不支持视觉：`web_vl` 不得静默改用纯文本；应报错或自动回落本地 VL。
- 本地 Ollama 不可达且无 fallback：快速失败，并向 UI 显示「模型后端不可用」。
- 温度、max_tokens 按角色配置；换模型时跑一次契约冒烟（固定 Browse/Plan fixture）。

### 20.7 验收

| ID | 标准 |
|----|------|
| L1 | 同一套提示词，仅改 yaml 即可让 `planner` 从 ollama 切到 openai_compatible |
| L2 | Trace 中可见实际 `provider/model` |
| L3 | `allow_cloud_vision=false` 时，即使误配云端 web_vl 也拒绝上传截图 |
| L4 | 云端超时触发配置的 fallback（若启用） |

---

## 附录 A — 单次规划的消息时序（示意）

```text
User → Planner: TripBrief
Planner → ToolHub: google_routes
Planner → Search: SearchTask(immigration_stay)
Planner → Search: SearchTask(rv_services)          # 并行
Planner → Search: SearchTask(weather)
Search  → ToolHub: weather_forecast
Search  → Web: BrowseTask(official immigration page)
Web     → Search: BrowseResult
Search  → Planner: SearchResult
Planner → ConstraintEngine: evaluate
Planner → User: ItineraryPlan + RiskReport + OpenQuestions
```

## 附录 B — 与 `local_web_agent_architecture.md` 的映射

| 原文档概念 | 本规范中的位置 |
|------------|----------------|
| ReAct 循环 | L3 内部实现 |
| thought / plan_updated | L3 步骤日志；可向上摘要，不原样透传 |
| click/type/scroll/wait/finish | L3 `allowed_actions` |
| 1280×800 坐标回退 | L3 保留 |
| TARGET_GOAL | 由 BrowseTask.goal + extract_schema 替代 |
| 内联 ask_local_agent prompt | 外置为 `prompts/templates/react_step.v1.md` + Fixed/Index 装配 |
| 仅执行后 sleep | 升级为 before/after 截图差分 + expected_effect 验效 |
| 失败只打日志 | fail_streak → 画布 escalate；登录 → pause_for_login 等待用户 |

## 附录 C — 单次模型调用的提示词装配（示意）

```text
[Fixed] system/role.md + invariants.md + output_contract.md
[Tools]  本层可用工具/动作的结构化目录（代码注入）
[Index]  top-k strategy_card / site_playbook（预算内）
[Dynamic] session scratchpad + 当前计划/历史步骤摘要
[Task]   TripBrief | SearchTask | BrowseTask + 观察（截图/DOM）
[Tail]   Fixed 输出契约再次强调
        → LLMProvider.chat / chat_vision（本地或云端，由 role 配置）
        → 校验 JSON → 执行 → Trace
        →（任务边界）Reflect → Distill → Gate → Memory
```

---

**文档维护：** 变更本规范需同步更新 `schemas/v1`、提示词版本与场景评测集版本号。
