---
prompt_id: web.verify_effect
version: 0.1.0
agent: web
variables:
  action: string
  expected_effect: string
  changed: boolean
  diff_score: number
  page_text_after: string
max_retrieved_tokens: 800
---
你在做网页动作的意图验效（L2）。

动作：{{action}}
期望效果：{{expected_effect}}
像素是否变化（L0）：changed={{changed}} diff_score={{diff_score}}

动作后页面文本（截断）：
{{page_text_after}}

判断该动作是否达到意图（不是「有没有像素变化」）。
例如：误点广告也算 intent_matched=false。

只输出 JSON：
{
  "intent_matched": true,
  "notes": "简短说明"
}
