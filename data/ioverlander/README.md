# iOverlander 本地 / 在线数据

官网**无公开开发者 API**。过夜点、评论与设施以 [iOverlander](https://ioverlander.com/) 最全。

## 两种用法（均须遵守其 ToS：个人使用、勿二次分发）

### A. L3 在线代查（推荐自动化）

智能体打开 `explore?center=lat,lng`，遇登录则 **pause_for_login**（你本人登录），然后抽取附近地点：

- 类别、坐标
- 电 / 水 / 上下水（排污）
- 价格、熊/野生动物提示
- WiFi / 淋浴 / 厕所 / Big Rig
- 评论摘要与近期 check-in

并导出到本目录 `live/*.gpx` + `live/*.csv` + `live/*.json`，供 `ioverlander_search` 本地检索。

```powershell
rv ui   # 另开终端提供 /demo/ioverlander
rv ioverlander-near --demo --lat 37.75 --lng -119.59
# 真实站点（有头浏览器 + 你的账号）：
rv ioverlander-near --lat 37.75 --lng -119.59 --headed
```

UI：`/ioverlander demo 37.75 -119.59` 或 `/ioverlander 37.75 -119.59`

### B. 官方按国导出（Unlimited）

1. 订阅 Unlimited → https://ioverlander.com/countries/
2. 邮件下载 GPX/CSV，放入本目录（或子目录）
3. `ioverlander_search` / `overnight_candidates` 读取本地索引

环境变量：`IOVERLANDER_DATA_DIR`（可选）

**勿把真实导出提交到 git**（已 gitignore）。
