# 内容数据结构

用少量明确对象支持资料书房、地点列表、地图、时间线和未来的带出处问答。

## 来源 Source

`source_id` 是稳定标识，文件改名不变。私有清单含 `drive_file_id`、`source_url`、`original_filename`、`source_sha256` 和处理产物位置；公开目录只含书目及必要的处理统计。

书目字段：`title`、`alternate_title`、`author_or_editor`、`publisher`、`publication_year`、`edition`、`bibliographic_evidence`。未知值使用 `null`。年份必须附核对依据，不能把会议举办年份、前言日期或文件上传日期混为出版年。

非书目古舆图辅源（如 1954 美军 AMS 1:25 万实测图 `AMS-NJ50-15`）采用独立稳定 ID 规范，在 `scripts/catalog_specs.py` 的 `AUX_SOURCE_SPECS` / `AUX_SOURCE_SPECS_BY_ID` 中与 110 卷 `BOOK_CATALOG_SPECS` 分离登记（不计入 MinerU 书目卷数），并在本地与预览/导出目录中统一使用 `AMS-NJ50-15`（替代旧局部 ID `P1-03-AMS-NJ50-15`）。

## 页面 Page 与图片 Asset

页键为 `(source_id, physical_page)`，页码从 1 起算。来源的 `page_kind=pdf` 表示 PDF 物理页，`page_kind=logical` 表示 Markdown 汇编逻辑页。未核原书时 `printed_page` 保持为空。图版锚点使用 `anchor_kind=image` 并校验解析目录内的图片引用，不能把图片文件名当作逐字引文。

专题中的页码分为单书摘记直接支持、校勘异文涵盖的旁证（`basis=collation`）和本机待查引文（`local_review.unlinked`）。旁证保留关联校勘号。本机待查引文阻止相应文章通过公开编译，不产生自动认定的书证。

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
   - 编译要求 `status=published`、`verification_status=reviewed`、可回溯的单书依据和独立版本中已列出的来源。带坐标的地点还须独立核准。公开导出按字段筛选，不带内部摘记 ID、校勘原件、审稿笔记或原件指纹。
   - **公开 `collation_notes` 投影规则（Decision 3A）**：公开导出保留面向读者的 `principle`、`topic` 与简明 `warning`（异说/存疑提示），**剔除**内部 `ZQ-CL-*` 编号（`id` 字段）；本机试读版（`?local=1` 与 `#checks`）继续保留 `ZQ-CL-*` 以便回查校勘总表。

## 站点当前数据

- Git 中的 `site/data/catalog.json` 与 `site/data/entries.json` 始终为空模板。独立授权版本从 `<edition>/data/` 加载书目、文章及其引用的分片，构建方式见[本机试读与独立版本](LOCAL_READER.md)。在 `data/private/curated/canonical_entries.jsonl` 及审阅文档形成正式 Tier-2 人工审定记录之前，`data/private/public-edition/` 与 `dist/ai-zhangqiu-v2.0.1.tar.gz` 仅作**内测预览包**定位，不得视为已获正式审定通过的公开版本。
- 本机 `site/data/catalog.local.json` 和 `site/data/entries.local.json` 分别来自同步与单书合并流程，`site/local/reading/` 由 `prepare_local_reader.py` 生成。后者只保留阅读所需的专题、地点、校勘异文和核对线索。
- 小型条目集沿用 `schema_version=1` 的 `entries` 数组。大集合用 `schema_version=2`，`entries.json` 记录总条数及分片路径、完整 SHA-256 和记录数。分片限制为 512 KiB，共享地点只存一次。先写新分片，再原子替换索引。公开构建重算各分片摘要，拒绝重复、缺失和未引用的地点。
- `data/private/`（含 `shards/`、`collation/`、`curated/`、`photos/`、`topic_packs/`）、本地 `inbox/`：被 Git 忽略的私有材料区。

## 地名表分层（A 注册表 / B 覆写 / C 底表 / 文保图层）

项目存在三套地名表与一套独立文保名录，协作与脚本调用必须严格区分 ID 命名空间：

1. **A — 代码层注册表（`scripts/places_registry.py` / `PLACES_REGISTRY`）**：
   - 使用语义 slug 命名空间 `zq-place-<slug>`（如 `zq-place-chengziya`），为代码层与公开基础图层（`site/layers/*.geojson`）的单一事实源。
2. **B — 本地扩展覆写表（`data/private/places_gazetteer.jsonl`）**：
   - 复用 A 的 `zq-place-<slug>` 命名空间，包含 A 的条目及私有扩充/坐标覆写（合并 Tier-1 时经 `merge_entry_shards.py --gazetteer data/private/places_gazetteer.jsonl` 载入）。
   - 无参数运行 `python scripts/places_registry.py` 仅显示帮助。`--export data/private/registry-snapshot.jsonl` 只在目标文件不存在时导出 A，拒绝写入 B。合并及生成策展草稿时显式传 `--gazetteer data/private/places_gazetteer.jsonl`。试读时未核坐标保留原稿与当前表的差值，已核地点不以参考点替换。
3. **C — P0-02 全量参考底表（`data/private/geo/zhangqiu_places_gazetteer_wgs84_full.jsonl`）**：
   - 使用纯数字 ID `zq-place-001`…`zq-place-191`，**与 A/B 命名空间互不互通**；仅作离线坐标参考与对账（经 `data/private/geo/gazetteer_crosswalk.csv` 按名称/别名映射），**严禁把数字 ID 写入知识卡、Tier-2 条目或地图图层**。
4. **文保单位图层（`site/data/heritage_sites.local.json`，仅本地预览）**：
   - 以只读的 `data/private/heritage/zhangqiu_wenbao_209.json` 为输入，叠加 `data/private/heritage/heritage_coord_overrides.jsonl` 坐标覆写，经 `scripts/build_heritage_layer.py` 生成；单位主键为 `zq-wb-001`… / `zq-wb-x1..x4`，关联地名统一使用 A/B 命名空间的 `place_id`，不进入 `build_public.py` 公开构建产物。

完整 OCR 不是用于直接发布的网站内容，也不是“事实数据库”。未来问答需要检索页级证据、回答后给出处，未覆盖的问题明确说明缺少材料。

地点记录置于 `places` 数组：`place_id`、`name`、`aliases`、`coordinates`（[经度, 纬度]，未知为null）、`crs`（公开坐标强制 `WGS84`）、`precision`、`evidence`、`verification_status`。执行 `python scripts/validate_public.py` 校验来源引用、页码范围和公开状态。
