# 内容数据结构

用少量明确对象支持资料书房、地点列表、地图、时间线和未来的带出处问答。

## 来源 Source

`source_id` 是稳定标识，文件改名不变。私有清单含 `drive_file_id`、`source_url`、`original_filename`、`source_sha256` 和处理产物位置；公开目录只含书目及必要的处理统计。

书目字段：`title`、`alternate_title`、`author_or_editor`、`publisher`、`publication_year`、`edition`、`bibliographic_evidence`。未知值使用 `null`。年份必须附核对依据，不能把会议举办年份、前言日期或文件上传日期混为出版年。

## 页面 Page 与图片 Asset

页键为 `(source_id, physical_page)`，其中 `physical_page` 是从 1 起的 PDF 页码。`printed_page` 未核对时为空。保留 `text`、`method`、`status`、`warnings`、`verification_status`、图片映射和 OCR 诊断。

图片具有 `asset_id`、`sha256`、`path`、`roles` 和 `public_status`。同一图像可以出现在不同页；因此图片本体与页上出现位置分别记录。`page_scan` 不能被当成独立文物照片；透明遮罩不作为独立内容展示。

对于一手老照片与自有实景拍摄图库，统一使用稳定编号 `ZQ-IMG-0001..`，私有全量台账存于被 Git 忽略的 `data/private/photos/photo_manifest.jsonl`（Schema 见 [`schemas/photo_manifest.schema.json`](../schemas/photo_manifest.schema.json)）。仅经用户确认 `public_status == "approved"` 且 `reviewed_by_user == true` 的照片，才经 `scripts/manage_photos.py export-web` 剥离全部 EXIF/GPS 并压制为 `100–250 KiB` 轻量 WebP 写入 `site/assets/photos/ZQ-IMG-xxxx.webp`，其进入 `entry.assets[]` 的公开脱敏投影字段如下：

```json
{
  "asset_id": "ZQ-IMG-0001",
  "sha256": "<64位导出WebP的SHA-256>",
  "path": "assets/photos/ZQ-IMG-0001.webp",
  "roles": ["historical_photo"],
  "public_status": "approved",
  "title": "照片标题",
  "caption": "简明图注",
  "captured_year": 1994,
  "time_label": "1994年",
  "place_id": "zq-place-mingshui",
  "place_name": "明水",
  "license": "CC BY 4.0",
  "attribution": "摄影：rayshine / 来源：AI章丘（github.com/RayshineRen/zhangqiu）",
  "width": 1600,
  "height": 1067
}
```

原始文件名、云盘路径、原始 EXIF GPS 与翻拍背面私人手写备注仅保留于私有清单，严禁投影到 `entry.assets[]` 或公开构建包中。

## 条目 Entry

```json
{
  "entry_id": "zq-entry-stable-slug",
  "title": "待填写的条目标题",
  "summary": "根据来源整理的短摘要",
  "type": "村镇",
  "record_type": "historical_record",
  "status": "draft",
  "verification_status": "pending_review",
  "time_label": "资料中的原始时间表述",
  "start_year": null,
  "end_year": null,
  "time_precision": "unknown",
  "place_names": ["地点名"],
  "places": [],
  "citations": [{"source_id": "ZQ-EXAMPLE", "physical_page": 1, "printed_page": null}],
  "uncertainties": [],
  "assets": []
}
```

上例是字段模板，不是一条史实。年份采用普通历史纪年：公元前年份为负数，公元后为正数；没有公元 0 年，未知用 `null`。跨区间、约数、朝代、传说年代要保留原文标签，不能强迫变成精确日期。

未来渲染层只读取允许公开的条目，并根据 地点记录中的 `coordinates` 决定是否绘制地图点。没有坐标并不意味着条目不可读。坐标如果来自不同地图体系，先规范转换再显示，不能混用 WGS84、GCJ02、BD09。

## 两层知识架构（Tier 1 证据分片 vs Tier 2 策展总条目）

随着语料扩展至数十卷，同一地点、人物或事件会在多部方志、文史资料与考古报告中反复出现。为兼顾「逐卷忠实留痕」与「未来站点/时空地图单一真值展示」，数据模型明确分为两层：

1. **Tier 1：单书证据分片（Evidence Shards）**
   - **落盘位置**：`data/private/shards/ZQ-Sxxx.entries.jsonl`（私有，Git 忽略），经 `scripts/merge_entry_shards.py --require-anchors` 校验物理页码与逐字锚点后汇总至 `site/data/entries.local.json`。
   - **职责**：忠实抽取单卷文献内的史实、口述与民间传说，**允许不同卷次对同一主题并列存在多条分片卡片**，不在此层强行合并覆盖，以便追踪各书口径演变与源流。
   - **自动增强**：合并时自动补齐 `canonical_places`（规范地名）、`search_aliases` 与高信噪比 `collation_notes`（仅挂接直接相关的异文冲突与同源转引链）。

2. **Tier 2：跨卷策展总条目（Curated Canonical Entries）**
   - **落盘位置**：`data/private/curated/canonical_entries.jsonl`（私有策展库，Git 忽略），由 `scripts/curate_canonical_entries.py` 辅助发现多书聚簇（`--discover-clusters`）、生成跨卷草稿脚手架（`--scaffold <主题>`），并在人工核验授权后编译发布至公开层（`--compile-public`）。
   - **职责**：将多条 Tier 1 证据卡片与相关 `ZQ-CL-xxx` 校勘结论综合为面向站点、双轴时空地图与问答的唯一规范条目。
   - **核心扩展字段**：
     - `evidence_entry_ids`：所综合的 Tier 1 分片 `entry_id` 列表，确保每条策展总条目可回溯至原始书证卡片。
     - `collation_ids`：关联的 `ZQ-CL-xxx` 校勘清单编号，显式承接 P1 留痕订正与 P2 歧说并存。
     - `places`：结构化坐标数组；一旦填入 `coordinates`（`[经度, 纬度]`），**必须**为 `crs: "WGS84"` 且附 `precision` 与 `evidence`（未核验时保持 `null`）。
   - **公开晋级门禁**：只有同时满足 `status == "published"` 与 `verification_status == "reviewed"`、通过私有边界检查且所引用来源已列入公开 `catalog.json` 的 Tier 2 条目，才会被 `--compile-public` 写入 `site/data/entries.json`；任何 `draft` 或 `source_checked` 条目严禁进入公开文件。

## 站点当前数据

- `site/data/catalog.json`：公开来源目录，本轮为空模板。真实目录为被忽略的 `catalog.local.json`，由本地模式读取。
- `site/data/entries.json`：已进入公开站点数据层的 Tier 2 策展总条目列表；初始化为空，只由 `scripts/curate_canonical_entries.py --compile-public` 写入已核验且明确授权公开的条目。
- `site/data/entries.local.json`：明确启用的本地模式所用的 Tier 1 私有候选条目汇总，可包含有出处的待复核草稿；不计入已核验内容，也不进入公开构建。
- `data/private/`（含 `shards/`、`collation/`、`curated/`、`photos/`、`topic_packs/`）、本地 `inbox/`：被 Git 忽略的私有材料区。

## 地名表分层（A 注册表 / B 覆写 / C 底表 / 文保图层）

项目存在三套地名表与一套独立文保名录，协作与脚本调用必须严格区分 ID 命名空间：

1. **A — 代码层注册表（`scripts/places_registry.py` / `PLACES_REGISTRY`）**：
   - 使用语义 slug 命名空间 `zq-place-<slug>`（如 `zq-place-chengziya`），为代码层与公开基础图层（`site/layers/*.geojson`）的单一事实源。
2. **B — 本地扩展覆写表（`data/private/places_gazetteer.jsonl`）**：
   - 复用 A 的 `zq-place-<slug>` 命名空间，包含 A 的条目及私有扩充/坐标覆写（合并 Tier-1 时经 `merge_entry_shards.py --gazetteer data/private/places_gazetteer.jsonl` 载入）。
   - **重要陷阱**：直接运行不带参数的 `python scripts/places_registry.py` 会默认用 A 覆盖 B，导致 B 中的扩充记录丢失；如仅需导出 A 供检查，必须显式传 `--export <临时路径>`。
3. **C — P0-02 全量参考底表（`data/private/geo/zhangqiu_places_gazetteer_wgs84_full.jsonl`）**：
   - 使用纯数字 ID `zq-place-001`…`zq-place-191`，**与 A/B 命名空间互不互通**；仅作离线坐标参考与对账（经 `data/private/geo/gazetteer_crosswalk.csv` 按名称/别名映射），**严禁把数字 ID 写入知识卡、Tier-2 条目或地图图层**。
4. **文保单位图层（`site/data/heritage_sites.local.json`，仅本地预览）**：
   - 以只读的 `data/private/heritage/zhangqiu_wenbao_209.json` 为输入，叠加 `data/private/heritage/heritage_coord_overrides.jsonl` 坐标覆写，经 `scripts/build_heritage_layer.py` 生成；单位主键为 `zq-wb-001`… / `zq-wb-x1..x4`，关联地名统一使用 A/B 命名空间的 `place_id`，不进入 `build_public.py` 公开构建产物。

完整 OCR 不是用于直接发布的网站内容，也不是“事实数据库”。未来问答需要检索页级证据、回答后给出处，未覆盖的问题明确说明缺少材料。

地点记录置于 `places` 数组：`place_id`、`name`、`aliases`、`coordinates`（[经度, 纬度]，未知为null）、`crs`（公开坐标强制 `WGS84`）、`precision`、`evidence`、`verification_status`。执行 `python scripts/validate_public.py` 校验来源引用、页码范围和公开状态。
