---
prompt_id: web.escalate_human
version: 0.1.0
agent: web
variables:
  goal: string
  reason: string
  attempts_summary: array
max_retrieved_tokens: 400
---
目标：{{goal}}
升级原因：{{reason}}
尝试摘要：{{attempts_summary}}

请用一两句中文写出给用户的提示（如何在截图上帮忙）。
只输出纯文本，不要 JSON。
