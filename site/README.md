# AI 章丘静态站点模板

这是不依赖构建工具、外部字体、外部地图瓦片或在线大模型接口的静态站点模板。公开版本的资料目录和故事条目均为空，不包含私人资料的书名、版本、页数、识别结果或处理批次。

## 启动与两种模式

### 1. 纯静态预览（标准库 HTTP 服务）

在仓库根目录执行：

```bash
python3 -m http.server 8080 --bind 127.0.0.1 --directory site
```

默认打开 `http://127.0.0.1:8080/`：加载公开的 `data/catalog.json` 空目录、公开断代配置 `data/eras.json` 及 4 组公开基础地理矢量图层（`layers/*.geojson`），展示导入说明并允许探索基础地理底图与历代治所迁徙。

需要查看私有资料与本地知识卡时，先生成 gitignored 的 `site/data/catalog.local.json` 与 `site/data/entries.local.json`（没有条目时使用 `{"schema_version":1,"entries":[]}`），然后打开：

```text
http://127.0.0.1:8080/?local=1#map
```

### 2. 解锁全库已解析文献页级全文循证问答（可选本地回环服务）

在仓库根目录执行仅绑定回环地址的本地循证检索服务：

```bash
python3 scripts/serve_local_rag.py --host 127.0.0.1 --port 8080
```

再打开 `http://127.0.0.1:8080/?local=1`，点击顶部或地点详情中的「循证问答」即可通过 `GET /api/health` 与 `POST /api/ask` 检索全库已解析文献页级原文片段、知识卡与 P1/P2 校勘告警。若使用普通 `http.server`，本地模式会自动降级为基于已加载知识卡与校勘注记的客户端离线检索（无命中严格拒答）。

### 严格本地模式边界

本地模式必须同时满足以下两个条件：

1. 主机名严格等于 `localhost`、`127.0.0.1` 或 IPv6 回环地址 `::1`（`[::1]`）。
2. URL 查询参数为 `local=1`。

其他主机名即使带有 `local=1`，加载器也只请求公开的 `catalog.json` 与 `entries.json`，绝不请求任何 `*.local.json` 或 `/api/*` 接口。本地目录或条目文件缺失、格式无效时显示错误，不把未加载的数据标成完成。

**本地模式选择不是文件访问控制。** 请仅绑定回环地址启动带私人资料的工作目录，切勿将 `*.local.json`、私有附件或处理报告复制到公网服务器、公开仓库或静态托管产物中。正式公开版本须通过 `scripts/build_public.py` 生成独立目录。JSON 与 GeoJSON 使用相对路径加载，需要 HTTP 服务，不支持直接双击 `index.html`。

## 当前功能

- `#sources`（资料书房）：书目目录、题名/来源 ID/主题搜索、分类筛选、来源详情弹窗及一键跳转至对应知识卡列表；空目录显示本地导入指引。
- `#map`（章丘时空舆图，`site/js/spacetime-map.js` + `site/css/spacetime.css`）：
  - 零外部依赖的 WGS84 本地矢量投影 SVG 地图（`cos(36.72°)` 等距校准），支持滚轮指哪缩哪、鼠标拖拽、双指触控缩放平移、键盘方向键/`+`/`-`/`0` 交互、指北针、动态公制比例尺与实时 WGS84 坐标读数。
  - 5 组可切换图层：`18镇街分区`（`layers/zhangqiu_townships.geojson`）、`泉群与水系`（`layers/water_and_springs.geojson`）、`古齐长城`（`layers/qi_great_wall.geojson`）、`历代治所迁徙`（`layers/ancient_seats.geojson`）与 `文献故事点位`。
  - 朝代与年份控制栏：支持 10 个历史断代标签（`data/eras.json`）、跳过公元 0 年的分段年份滑块（`-6500..2026`）、`▶ 演变巡礼` 自动演示，以及「仅看焦点事件 / 含跨代长存遗址」跨度聚焦开关。
  - 地点索引与详情检查器：聚合 `places[]` 坐标点位，视觉区分实心「已核验坐标」与 `?local=1` 虚线光环「草稿坐标 · 待复核」；公开空模板模式如实显示 `已核验文献地点 0`，同时支持点击公开底图要素查看镇街、古治所与山河介绍。
- `#stories`（地方故事）：支持关键词、记录性质（史料/口述/民间传说）、资料来源、宏观时段及 `eras.json` 细粒度历史断代筛选；故事详情支持点击带坐标地点跳转地图、跨卷校勘提示展示、深链复制与分享卡片生成。
- 深度链接（Hash 参数）：
  - `#map?era=<era_id>&place=<place_id>`（亦支持 `year=<非零整型>`）。镇街与治所重叠时，底图深链以 `township:`、`seat:` 等图层前缀区分；原有地点 ID 深链继续可用。
  - `#stories?story=<entry_id>&q=<关键词>&era=<era_id>&source=<source_id>&record=<record_type>`
- 选择断代或记录性质后，原书摘录仅取自匹配知识卡引用的物理页。地点筛选只缩小检索范围，问题本身须有文献支持。
- 循证问答抽屉（`site/js/rag-assistant.js`）：预置章丘高频示例问题，支持断代/地点/记录性质限定、P1/P2 校勘提醒、可点击书目与物理页码出处以及无证据严格拒答。
- 宣纸分享卡片生成器（`site/js/share-card.js`）：在故事详情与地图地点检查器中提供「生成分享卡片」与「复制带出处摘要」，使用原生 Canvas 渲染 2× 高清宣纸卡片（含朱砂方印「章丘记忆」、记录性质徽章、年代地点、文献物理页码出处、P1 校勘提示；本地 `draft` 自动在底部加注「本地整理草稿 · 仅作学习交流，尚未核对公开发布」）。
- `#about`（关于计划）：项目说明、资料三态分离（`done` / `reviewed` / `published`）与核验约定。

## 私有来源目录接口

`catalog.local.json` 使用与公开空模板相同的结构（`schema_version: 1`），`status` 支持 `queued / processing / done / needs_ocr / needs_review / failed`。`done` 仅指解析完成。`page_count` 指 PDF 物理页数；`images_count` 指提取图像数。来源详情支持 `original_title`、`alternate_title` / `alternate_titles`、`edition`、`publisher`、`bibliographic_status` 与 `bibliographic_evidence`。

## 条目与地点接口

公开的 `data/entries.json` 初始内容为 `{"schema_version":1,"entries":[]}`。公开模式只有同时满足 `status=published`、`verification_status=reviewed` 且 `citations` 非空的条目才会显示；在严格本地模式中，`entries.local.json` 允许阅读具有引用、`status=draft` 且 `verification_status=source_checked` 或 `pending_review` 的条目，所有草稿均醒目标注「整理草稿 · 待复核」且不计入已核验统计。

`places[]` 每项支持 `place_id`、`name`、`aliases`、`category`、`township`、`coordinates`（WGS84 `[lon, lat]`）、`crs`、`precision`、`evidence`、`location_note`、`verification_status`；条目另可携带 `span_years` 支持地图焦点筛选。内容一律以纯文本转义渲染，外部链接仅允许 HTTP(S)。

## 开发与发布边界

此目录是本地开发基础，本轮未部署。公开仓库仅保存程序、通用流程、空数据模板及公开基础地理/断代配置；真实资料目录、识别产物与私有知识卡草稿通过 `.gitignore` 严格隔离，不在公开构建中输出。
