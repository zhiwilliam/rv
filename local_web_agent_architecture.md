# 本地智能体网页自动化方案：架构设计与实现指南

本项目旨在利用你的 **RTX 4090 (24GB)** 硬件环境，构建一个全本地运行的、具备“动态编排/自适应反思”能力的浏览器智能体（Web Agent）。该智能体能够自主浏览网页、点击控件、填写表单，并根据网页变化自己产生新的编排步骤。

---

## 一、 技术栈选型（最优解）

1. **核心大模型**：`Qwen2.5-VL-7B-Instruct` (通过 Ollama 部署)  
   * **理由**：Qwen2.5-VL 在 UI 识别、OCR 提取以及空间坐标/元素定位（Spatial Grounding）上表现极佳，7B 满血版在 4090 上可获得极高的推理吞吐和响应速度。  
2. **推理/服务框架**：Ollama  
   * **理由**：开箱即用，完美原生支持多模态（文本 \+ 图像输入），提供 OpenAI 兼容的 API 接口。  
3. **浏览器控制底座**：Playwright (Python)  
   * **理由**：比 Selenium 更现代、稳定，原生支持异步、全屏截图、精准坐标点击及 DOM 注入。  
4. **Agent 编排与反思架构**：自主实现的 **ReAct (Reasoning \+ Acting) \+ Dynamic Plan-Check Loop** 架构  
   * **理由**：不依赖臃肿且经常报错的外部黑盒框架，采用轻量级闭环控制：`观察页面 -> 评估变化 -> 动态生成/修正下一步行动 -> 执行 -> 循环`。

---

## 二、 系统架构图与核心工作流

\[Playwright 浏览器\]&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;│ (捕获当前截图 & 简化 DOM)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;▼

\[Python 核心控制循环 (ReAct)\] ◄──────┐

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;│                            │

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;▼                            │ 动态调整/反思

\[本地 Ollama (Qwen2.5-VL-7B)\] ───────┘

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;│ (输出 JSON 指令：click / type / finished / update\_plan)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;▼

\[执行动作并等待页面状态刷新\]

---

## 三、 完整代码实现 (`web_agent_local.py`)

在本地环境中安装依赖：

pip install playwright requests pillow

playwright install

确保你的 Ollama 已经拉取并运行了多模态模型：`ollama run qwen2.5-vl:7b`。

创建并运行以下 Python 脚本：

import base64

import json

import os

import time

from io import BytesIO

from PIL import Image

import requests

from playwright.sync\_api import sync\_playwright

&nbsp;

\# 配置参数

OLLAMA\_API\_URL \= "http://localhost:11434/api/chat"

MODEL\_NAME \= "qwen2.5-vl:7b"

TARGET\_GOAL \= "在目标网站上搜索并完成指定表单的填写与提交"

&nbsp;

&nbsp;

def encode\_image\_to\_base64(image\_bytes):

&nbsp;&nbsp;return base64.b64encode(image\_bytes).decode("utf-8")

&nbsp;

&nbsp;

def ask\_local\_agent(screenshot\_bytes, current\_dom, goal, history\_steps):

&nbsp;&nbsp;"""将当前页面截图、DOM摘要及历史步骤发送给本地 Qwen-VL 模型，获取下一步决策。"""

&nbsp;&nbsp;base64\_img \= encode\_image\_to\_base64(screenshot\_bytes)

&nbsp;

&nbsp;&nbsp;prompt \= f"""

你是一个精通网页自动化的智能 Web Agent。

当前总目标是：{goal}

&nbsp;

历史执行步骤：

{json.dumps(history\_steps, ensure\_ascii=False, indent=2)}

&nbsp;

请结合提供的网页截图和简化 DOM 信息，进行「反思与动态编排」：

1\. 分析当前页面相比上一步发生了什么变化。

2\. 评估总目标进展，如果需要调整后续计划，请在思考中说明。

3\. 决定下一步动作（支持动态规划调整）。

&nbsp;

你必须且只能输出标准的 JSON 格式，不要包含额外的 Markdown 标记（如 \`\`\`json），格式如下：

{{

&nbsp;&nbsp;"thought": "你的详细观察、反思与动态编排思考过程",

&nbsp;&nbsp;"plan\_updated": true/false,

&nbsp;&nbsp;"action": "click" 或 "type" 或 "scroll" 或 "wait" 或 "finish",

&nbsp;&nbsp;"selector": "CSS选择器（优先）",

&nbsp;&nbsp;"x": 绝对像素横坐标（若无法使用选择器定位，可基于 1280x800 分辨率估算坐标）,

&nbsp;&nbsp;"y": 绝对像素纵坐标（若无法使用选择器定位，可基于 1280x800 分辨率估算坐标）,

&nbsp;&nbsp;"text": "如果是输入框，这里填写要输入的内容，否则为空串",

&nbsp;&nbsp;"is\_finished": false

}}

"""

&nbsp;

&nbsp;&nbsp;payload \= {

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"model": MODEL\_NAME,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"messages": \[{

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"role":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"user",

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"content":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;prompt,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"images": \[base64\_img\],

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;}\],

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"options": {"temperature": 0.1},

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"stream": False,

&nbsp;&nbsp;}

&nbsp;

&nbsp;&nbsp;try:

&nbsp;&nbsp;&nbsp;&nbsp;response \= requests.post(OLLAMA\_API\_URL, json=payload, timeout=60)

&nbsp;&nbsp;&nbsp;&nbsp;res\_json \= response.json()

&nbsp;&nbsp;&nbsp;&nbsp;content \= res\_json.get("message", {}).get("content", "")

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;\# 清洗返回内容，防止大模型带上 markdown 符号

&nbsp;&nbsp;&nbsp;&nbsp;content \= content.replace("\`\`\`json", "").replace("\`\`\`", "").strip()

&nbsp;&nbsp;&nbsp;&nbsp;return json.loads(content)

&nbsp;&nbsp;except Exception as e:

&nbsp;&nbsp;&nbsp;&nbsp;print(f"\[-\] 模型推理或 JSON 解析出错: {e}")

&nbsp;&nbsp;&nbsp;&nbsp;return None

&nbsp;

&nbsp;

def run\_web\_agent(start\_url, goal):

&nbsp;&nbsp;history\_steps \= \[\]

&nbsp;

&nbsp;&nbsp;with sync\_playwright() as p:

&nbsp;&nbsp;&nbsp;&nbsp;\# 启动浏览器（有头模式，方便实时观察调试）

&nbsp;&nbsp;&nbsp;&nbsp;browser \= p.chromium.launch(headless=False, slow\_mo=500)

&nbsp;&nbsp;&nbsp;&nbsp;page \= browser.new\_page(viewport={"width": 1280, "height": 800})

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;print(f"\[\*\] 正在打开初始页面: {start\_url}")

&nbsp;&nbsp;&nbsp;&nbsp;page.goto(start\_url)

&nbsp;&nbsp;&nbsp;&nbsp;time.sleep(3)  \# 等待首屏加载

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;max\_steps \= 15

&nbsp;&nbsp;&nbsp;&nbsp;step\_count \= 0

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;while step\_count \< max\_steps:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;step\_count \+= 1

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print(f"\\n--- \[执行第 {step\_count} 步\] \---")

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 1\. 截取全屏

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;screenshot\_bytes \= page.screenshot(full\_page=False)

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 2\. 提取页面关键简化 DOM（文本内容）

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;try:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page\_text \= page.evaluate(

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"() \=\> document.body.innerText.substring(0, 2000)"

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;except:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page\_text \= ""

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 3\. 让本地大模型决策

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;decision \= ask\_local\_agent(screenshot\_bytes, page\_text, goal, history\_steps)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if not decision:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print("\[-\] 未能获取有效决策，重试...")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;time.sleep(2)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;continue

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print(f"\[思考\]: {decision.get('thought')}")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print(

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;f"\[动作\]: {decision.get('action')} | 选择器: {decision.get('selector')}"

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;f" | 坐标: ({decision.get('x')}, {decision.get('y')})"

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;)

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 4\. 检查是否完成

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if decision.get("is\_finished") or decision.get("action") \== "finish":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print("\[+\] 目标任务已圆满完成！")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;break

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 5\. 执行对应动作

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;action \= decision.get("action")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;selector \= decision.get("selector")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;x \= decision.get("x")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;y \= decision.get("y")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;text \= decision.get("text")

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;try:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if action \== "click":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if selector and page.locator(selector).count() \> 0:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page.locator(selector).first.click()

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;elif x is not None and y is not None:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page.mouse.click(x, y)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;else:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print("\[-\] 点击失败：既无有效选择器也无坐标")

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;elif action \== "type":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if selector and page.locator(selector).count() \> 0:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page.locator(selector).first.fill(text)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;elif x is not None and y is not None:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page.mouse.click(x, y)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page.keyboard.type(text)

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;else:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print("\[-\] 填表失败：无法定位输入框")

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;elif action \== "scroll":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;page.mouse.wheel(0, 500\)

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;elif action \== "wait":

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;time.sleep(3)

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 记录历史

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;history\_steps.append({

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"step": step\_count,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"thought": decision.get("thought"),

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"action": action,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"success": True,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;})

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;except Exception as ex:

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;print(f"\[-\] 动作执行抛出异常: {ex}")

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;history\_steps.append({

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"step": step\_count,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"error": str(ex),

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"success": False,

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;})

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;\# 等待页面因交互产生的动态刷新

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;time.sleep(3)

&nbsp;

&nbsp;&nbsp;&nbsp;&nbsp;print("\[\*\] 任务生命周期结束，关闭浏览器。")

&nbsp;&nbsp;&nbsp;&nbsp;browser.close()

&nbsp;

&nbsp;

if \_\_name\_\_ \== "\_\_main\_\_":

&nbsp;&nbsp;\# 测试入口

&nbsp;&nbsp;target\_url \= "https://example.com"  \# 替换为你实际需要操作的网页

&nbsp;&nbsp;run\_get\_agent \= run\_web\_agent(target\_url, TARGET\_GOAL)

---

## 五、 核心设计亮点（如何做到动态编排）

1. **状态闭环反馈（ReAct Loop）**：每次操作后，代码会强制截取最新的网页画面和部分文本 DOM，绝不盲目按既定死步骤走。  
2. **动态反思机制**：Prompt 中要求模型显式输出 `thought`（思考过程）和 `plan_updated`（计划是否需要修正）。如果模型发现当前页面弹出了广告、或者表单多出了字段，它会在思考中自我修正，并在下一步更改操作策略。  
3. **双保险定位（DOM \+ 视觉坐标）**：代码在执行点击时，优先寻找稳定的 `CSS Selector`；如果前端结构高度动态变化导致找不到选择器，则自动回退到基于 1280x800 分辨率的像素坐标（`x, y`）模拟点击，极大增强了鲁棒性。

&nbsp;