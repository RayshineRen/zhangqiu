# PDF 资料解析

本工具生成可回查到原件和物理页码的私有解析包。`done` 表示所有页面已尝试并成功完成文字提取 / OCR，嵌入图像及页码映射完整，图像包 CRC 检查通过。**它不表示 OCR 准确、历史事实已核实，或允许把整本书公开。**

## 安装

OCR 脚本支持跨平台文件锁（Linux/macOS/WSL 使用 `fcntl`，Windows 原生使用 `msvcrt`），Windows 与 Linux 均可直接运行静态站点及全部脚本工具。

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Ubuntu / Debian 系统依赖示例
sudo apt-get install tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-eng
```

运行前检查 `tesseract --list-langs`。没有对应语言模型时，扫描页记录为 `needs_ocr`；程序保留图像但不会报告 `done`。也可将语言模型放到一个目录，并传入 `--tessdata-dir /path/to/tessdata`。

中文扫描资料可选用 RapidOCR，并先抽样核对识别质量。它使用本地 ONNX 模型，不把书页发送到在线 OCR 服务：

```bash
pip install -r requirements-ocr.txt
```

每个工作进程只初始化一次模型，ONNX 推理的内部 / 进程间线程数及 OpenCV 线程数均固定为 1，由 `--workers` 控制并行数，避免 8 个工作进程各自开启 9 条图像处理线程。`manifest.json` 记录 RapidOCR、ONNX Runtime、OpenCV 版本、线程设置和每个模型的 SHA256。调整纯线程限制不改变 OCR 参数及缓存指纹。

本地资料处理不需要推理遥测。程序在任何 ONNX Runtime / RapidOCR 导入前强制设置 `ORT_DISABLE_TELEMETRY=1`，并在主进程预检及每个工作进程中调用 `onnxruntime.disable_telemetry_events()`，之后才创建推理会话；该状态写入 manifest。依据 [ONNX Runtime 官方隐私说明](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md)。模型来自本地安装包，无需运行中下载。

## 运行

原件和解析结果均放在仓库外，或被 `.gitignore` 排除的私有目录中：

```bash
python scripts/ingest_pdf.py /path/to/ZQ-EXAMPLE.pdf \
  --source-id ZQ-EXAMPLE \
  --title '示例资料' \
  --original-name '示例资料.pdf' \
  --output /path/to/private-data/processed/ZQ-EXAMPLE \
  --workers 6 \
  --ocr-engine rapidocr \
  --force-ocr \
  --dpi 180
```

其他参数：

| 参数 | 用途 |
| --- | --- |
| `--source-url`、`--drive-file-id` | 记录私有来源关联；不应把这些解析包提交公共仓库 |
| `--tessdata-dir` | 自备 Tesseract 语言模型目录 |
| `--ocr-engine` | `tesseract`（默认）或 `rapidocr` |
| `--force-ocr` | 即使已有文字层也重新 OCR；已有文字层错漏明显时可启用 |
| `--force-ocr-pages` | 只对指定的 1 起算物理页强制 OCR，支持逗号与闭区间，如 `1-3,8,12-14`；其他无可用文字层的页面仍会自动 OCR |
| `--native-needs-review` | 将复用的原文字层标为 `needs_review`，附 `existing_text_layer_unverified`；不把文字层存在误当内容已核实 |
| `--preserve-native-text` | 在每页记录的 `native_text` 中保留原文字层，包括重新 OCR 的页面，供逐页对照 |
| `--ocr-lang` | Tesseract 默认 `chi_sim+eng`；中文扫描书建议先比较 `chi_sim` 与混合语言样本质量；RapidOCR 使用随包的中文 / 英文模型 |
| `--dpi` | 页面渲染分辨率，默认 200；低清扫描建议先在 180 / 220 / 300 间抽样比较 |
| `--render-always` | 强制按指定 DPI 渲染；默认对宽度至少 1200 像素的充分覆盖单扫描图直接 OCR 原图 |
| `--psm` | Tesseract 页面布局模式，默认 3；可按原件版式试验 6 |
| `--ocr-timeout` | Tesseract 每页秒数上限，默认 180；RapidOCR 为进程内调用，此参数不强行中止其推理 |
| `--min-native-chars` | 选择已有文字层的最少字母 / 数字 / 汉字数，默认 32；已有文字层同样未人工校验 |
| `--min-ocr-confidence` | 低于此引擎置信度的页面标 `needs_review`，默认 65；置信度不等同正确率 |
| `--min-line-confidence` | RapidOCR 单行低置信度阈值，默认 80 / 100；保留低置信行及其编号供复核 |

可选 OCR 模式应由原图与输出的人工对照决定，不能单靠高置信度判断中文是否正确。历史专名、竖排文字、多栏、表格、模糊页和低分辨率扫描需要额外复核。

已有可用文字层时，可采用混合提取：复用文字底稿，对检查发现的异常页指定 OCR，并同时启用 `--native-needs-review --preserve-native-text`。选择页码须依据用户自己的资料检查，不应将真实来源页码写进公开程序或示例。选定页发生 OCR 错误时，整份资料仍不能记为完成；保留的原层不被用于掩盖 OCR 失败。

上述三个可选策略只有启用时才写入配置。默认模式的配置及缓存指纹保持兼容；改变策略会使用独立缓存，旧检查点保留供审计，不混用不同提取规则。

## 输出与状态

| 文件 | 内容 |
| --- | --- |
| `manifest.json` | 来源 SHA256、原文件名、页数、OCR 引擎及模型哈希、处理状态、质量问题和输出校验值 |
| `text.txt` | 全文，逐页标 `PDF PAGE 0001` 等物理页码 |
| `text.md` | 同一全文的 Markdown 包装，逐页附来源及状态注释 |
| `pages.jsonl` | 每行一页：正文、物理页码、未核对的印刷页码 `null`、方法、置信度、图像关联及问题 |
| `image_index.json` | 嵌入图像的哈希、原图格式、页内边界框、页码关系与提取错误 |
| `images.zip` | 去重后的提取图像及同一 `image_index.json`；保留透明蒙版，不自动裁剪或解释插图 |
| `.cache/` | 私有逐页检查点和提取图像，保留可恢复；不用上传给站点或公共 Git |

扫描整页的图像标为 `page_scan`，其余标为 `embedded_image`，透明蒙版标为 `alpha_mask`。`embedded_image` 不等于经过识别的插图；图片标题、主体和公开许可仍需人工整理。位图提取使用 PyMuPDF：JPEG 等通常保留对应编码，JBIG2 等可能转换为无损 PNG。向量图保留在原 PDF，不被冒称为已提取的位图。

`physical_page` 从 1 开始，包含封面和空白页；`printed_page` 在核对前保持 `null`。不要把 PDF 第 25 页直接当成书内第 25 页。

RapidOCR 额外保留 `ocr_lines`（原始行 ID、四角坐标、文本、单行置信度）与 `layout.reading_order`。程序只有在中部存在可信分栏、两侧都有足够行数且纵向范围重叠时，才按“左栏后右栏”整理正文，并标 `two_column_reading_order_needs_review`。它不是完整排版恢复器；跨栏标题、表格、目录和复杂版式仍要核对。坐标属于 OCR 输入图像像素，不是 PDF 点坐标。

表格一律不宣称已结构化。疑似含大量数字的表页另标 `possible_table_structure_not_reconstructed`，保留原图、原行与坐标，防止线性化正文被当成准确的行列对应关系。

页面状态：

- `complete`：本页已有文字层或 OCR 已生成文本，仍待内容核对。
- `needs_review`：OCR 已完成但置信度低，或非空白图像没有识别出文字；保留原图便于人工检查。
- `blank`：空 PDF 页，或 OCR 无字且像素近乎空白；仍保留页面记录。
- `needs_ocr`：OCR 引擎或所需语言不可用；整本不能记为 `done`。
- `failed`：OCR 失败、超时或工作进程异常；整本不能记为 `done`。

整本 `manifest.status` 为 `done / needs_ocr / failed / processing`。即使是 `done`，也有独立的 `verification_status=pending_review` 和 `public_status=not_cleared`；查看 `quality_review_pages`、`empty_nonblank_pages` 和 `pages_with_text` 来判断待核对工作量。对非空白却无文本的页，不能据 `done` 推断它没有内容。

## 断点续跑与防错

原件 SHA256 和提取配置共同决定缓存。中断后用**同一命令**再跑，已成功页面会复用，缺失、失败和 `needs_ocr` 页面会重试。改变 DPI、布局模式、语言或提供的语言模型后会使用新缓存，不混用旧结果。更换原件后须使用新的版本输出目录；程序拒绝覆盖不同 SHA256 的已有来源。

单输出目录有排他锁，防止两次任务互相覆盖。完成文件原子替换，`manifest` 最后写完成状态；只在命令返回 0 且 `manifest.parsing_complete=true` 后，将私有解析包移入 Drive `inbox/done/<source_id>/`。返回 2 表示输出已生成但仍有缺失 OCR / 错误；返回 1 表示输入或流程错误；返回 3 表示输出目录被另一任务锁定。

当前公共仓库仅保留程序、通用流程和空模板。真实来源目录、处理统计、内容草稿和解析产物留在私有区；公开内容须取得相应授权。不要让整个 `processed` 或 Drive `inbox` 成为静态站点目录。

## 为文件大小限制准备图像分卷

如果上传工具有单文件上限，可先准备独立 ZIP 分卷，再生成包内说明：

```bash
python scripts/prepare_upload_parts.py /path/to/private-data/processed/ZQ-EXAMPLE \
  --max-file-mb 100
python scripts/prepare_private_package.py /path/to/private-data/source_registry.json \
  --processed /path/to/private-data/processed
```

`--max-file-mb` 默认 100，单位为 MiB（1 MiB = 1,048,576 字节）；每卷严格小于此限额。脚本只接受机械解析完成的包，并使用同一输出目录锁。超限 `images.zip` 按约限额 75% 的原图字节分组，生成 `images.part01.zip` 等独立 ZIP，每卷附完整 `image_index.json`，各图像只出现一次且字节不变。完成前验证分卷 CRC、全量图像覆盖和每图 SHA256。单张图像连同完整索引仍超限时报告错误，不切断图像。

原始 `images.zip` 和 `manifest.outputs` 保留本地不变；`manifest.transport` 记录原 ZIP 的 SHA256、单文件上限、分卷文件名 / 字节数 / SHA256 / 图像数，并标明 `canonical_file_uploaded=false`。准备分卷只生成本地文件，不代表已完成远程上传。上传时使用 `transport.parts` 列出的图像卷替代 `images.zip`，另上传文本、索引、manifest、source 和 README。每个 ZIP 可独立解压；下载全部卷并解压到同一目录后，才得到完整图像集合。重复的完整索引内容相同，可保留或覆盖。

`prepare_private_package.py` 读取已有 `transport` 生成对应说明，后续重复执行仍保留分卷操作指引。原 ZIP 未超限时不分卷，不改 manifest。不同上限重新生成后，以 manifest 中当前列出的分卷为准。

## 生成私有批次报告

`report_batch.py` 从私有 `catalog.local.json` 读取来源列表、书目证据和质量备注，再读取各来源的 `manifest.json` 汇总状态。脚本不内置实际书目、页数、出版信息或本批处理结论。

```bash
python scripts/report_batch.py \
  --processed /path/to/private-data/processed \
  --catalog /path/to/private-data/catalog.local.json \
  --batch-id local-batch
```

| 参数 | 用途 |
| --- | --- |
| `--processed` | 必填，私有解析目录；其中每份资料位于 `<source_id>/manifest.json` |
| `--catalog` | 可选，私有输入清单；默认读取仓库 `site/data/catalog.local.json` |
| `--root` | 可选，仓库根目录；默认是脚本所在仓库 |
| `--batch-id` | 可选，默认 `local-batch`；仅允许字母、数字、点、下划线和连字符，不接受路径 |

输入清单须为含 `sources` 数组的 JSON；每份资料至少有稳定的 `source_id`。可填 `title`、`author_or_editor`、`publisher`、`edition`、`publication_year`、`publication_year_basis`、`bibliographic_status`、`verification_status`、`bibliographic_evidence` 和 `quality_notes`。书目证据可采用 `{"pdf_page": 1, "note": "示例证据说明"}`，质量备注可用字符串数组。书目事实只按清单转录，不被脚本自动视为已核实。

输出路径固定为：

- `site/data/catalog.local.json`：更新本地来源状态和机械统计，仅供明确启用的本地模式读取。
- `docs/private/FIRST_BATCH.md`：本地处理表、书目证据和质量备注。
- `data/private/batches/<batch-id>.json`：机器可读的私有批次记录。

这些实际载荷必须保留在 Git 忽略范围内。脚本不会写公开 `site/data/catalog.json` 或公开文档，也不会上传或验证远程归档；即使指定另一份输入清单，输出仍进入上述私有路径。清单为空时报告 `empty`，没有 manifest 的来源报告 `queued`。

## 验证

```bash
python -m unittest discover -s tests -p 'test_ingest_pdf.py' -v
```

测试使用临时 PDF 和受控 OCR 进程，验证物理页完整性、扫描图像去重与映射、OCR 缺失 / 失败不会误报完成、失败恢复、已完成页面复用，以及原件 / 配置变化的隔离。真实中文识别质量需另做原图抽样对照。

## 校验长期校勘清单（Schema 与配套 Markdown 一致性）

`validate_collation_checklist.py` 为纯标准库实现的轻量级 Schema 与一致性检查工具（不扫描或修改任何已解析书稿），用于校验 `corpus_collation_checklist.jsonl` 的三原则约束、模型归属、未影像核验状态及配套 `CORPUS_COLLATION_CHECKLIST.md` 计数一致性（详见 [`../docs/COLLATION_CHECKLIST.md`](../docs/COLLATION_CHECKLIST.md)）：

```bash
# 校验仓库内公开脱敏测试样例
python3 scripts/validate_collation_checklist.py \
  tests/fixtures/collation_checklist_sample.jsonl \
  --require-unverified \
  --forbid-private-ids
```

## 单书知识卡分片校验与合并

在多会话持续补充新书时，可按单书独立生成私有分片 `data/private/shards/ZQ-Sxxx.entries.jsonl`（Git 忽略），使用 `merge_entry_shards.py` 对照 `full.md` 物理页码锚点完成机械校验并汇总为本地 `site/data/entries.local.json`：

```bash
# 1. 校验单个分片（强制核对原书物理页码文本锚点与公开边界敏感词）
python3 scripts/merge_entry_shards.py \
  --catalog site/data/catalog.local.json \
  --parsed-root data/private/drive_mirror/parsed \
  --validate-shard data/private/shards/ZQ-S001.entries.jsonl \
  --require-anchors

# 2. 合并种子草稿与全部单书分片到本地预览库（自动剥离内部校验 anchor，自动做地名同义归并、WGS84 坐标关联并挂接 ZQ-CL 校勘记）
python3 scripts/merge_entry_shards.py \
  --catalog site/data/catalog.local.json \
  --parsed-root data/private/drive_mirror/parsed \
  --seed-entries data/private/drive_mirror/research/首批知识条目草稿.json \
  --shards-dir data/private/shards \
  --gazetteer data/private/places_gazetteer.jsonl \
  --require-anchors \
  --output site/data/entries.local.json
```

### 标准地名 WGS84 坐标注册表（`places_registry.py`）与自动地理编码

- `scripts/places_registry.py` 维护章丘境内（WGS84 边界 `117.15..117.75, 36.35..37.20`）的标准地名坐标表 `PLACES_REGISTRY`，覆盖现行 18 个镇街、历史并入镇乡、历代县治/郡治故城、考古遗址与古村落、泉群水系及齐长城关隘；宏观泛指的“章丘”明确不打伪坐标（`MACRO_UNPINNED_PLACES`）。
- 无参数执行只显示帮助。导出 A 使用未占用的快照路径，禁止覆盖人工维护的 B 表。
  ```bash
  python3 scripts/places_registry.py --export data/private/registry-snapshot.jsonl
  ```
- `merge_entry_shards.py` 在 `enrich_entry_metadata(...)` 阶段自动调用 `resolve_entry_places(...)`（叠加可选 `--gazetteer` JSONL），为 `places[]` 为空的条目补齐带 `crs: "WGS84"`、`precision`、`evidence` 与 `location_note` 的坐标点位（已有手工 `places[]` 原样保留）；同时将跨年条目的 `time_precision: "year"` 规范为 `"range"`、计算 `span_years`，并在汇总日志中输出 `entries_with_coordinates` 与 `unique_geocoded_places`。

## 本地回环循证问答与预览服务（`serve_local_rag.py`）

基础预览和文本检索通过 Python 标准库运行。书影核对另需 `requirements-preview.txt` 及本机 PDF 索引。完整步骤见[本机试读与独立版本](../docs/LOCAL_READER.md)。

```bash
# 默认仅监听 127.0.0.1:8080，启动后访问 http://127.0.0.1:8080/?local=1
python3 scripts/serve_local_rag.py \
  --host 127.0.0.1 \
  --port 8080 \
  --site site \
  --parsed-root data/private/drive_mirror/parsed
```

| 参数 / 端点 | 说明 |
| --- | --- |
| `--host` / `--port` | 强制回环门禁：仅允许 `127.0.0.1`、`localhost`、`::1`，传入非回环地址（如 `0.0.0.0` 或局域网 IP）直接拒绝绑定并以退出码 `2` 结束 |
| `--site` / `--parsed-root` / `--collation` | 静态站点目录、私有 MinerU `parsed/<slug>/full.md` 目录，以及自动探测或指定的规范校勘清单 JSONL；亦支持 `--no-fts` 强制切换纯 Python Okapi BM25 回退索引 |
| `GET /api/health` | 返回只读服务健康状态与索引统计（`indexed_books`、`indexed_pages`、`loaded_entries`、`collation_items`），响应头固定携带 `X-Content-Type-Options: nosniff` 与 `Cache-Control: no-store` |
| `--open` | 索引就绪后打开默认浏览器。在指定端口检测到本机阅读服务时复用该服务。 |
| `POST /api/citation` | 以 `source_id` 和 `physical_page` 回查已索引引文，返回限长摘录和页级提示。 |
| `POST /api/page` | 仅在本机启用书影后可用。只接受上述两个字段，返回指定单页 JPEG，拒绝文件路径及汇编逻辑页。 |
| `POST /api/ask` | 请求体上限 `8 KiB`；支持 `question` 及可选 `era_id`（读取 `site/data/eras.json`）、`place_name`、`record_type`、`max_citations`。通过 CJK 关键词抽取与 `entity_aliases` 别名展开检索 `entries.local.json`（回退 `entries.json`）及内存 SQLite FTS5（CJK 二元切词 + 纯 Python BM25 自动回退）页级索引，自动跳过 `excluded_from_knowledge_pages`、剔除 Markdown 图片引用与私有来源标记、严格截断每条 `excerpt <= 160` 字、挂接 P1/P2 `collation_warnings`、分轨呈现 `historical_record`/`oral_history`/`folklore`，无直接证据时严格拒答（`abstained: true`） |

```bash
# 运行回环安全门禁、FTS5/BM25 检索、校勘警示、拒答与 127.0.0.1:0 实时 HTTP 往返测试
python3 -m unittest discover -s tests -p "test_local*.py" -v
```

## 渲染长期校勘总表与拼装写作选题素材包

```bash
# 1. 由规范 JSONL 确定性渲染配套 CORPUS_COLLATION_CHECKLIST.md 并自动执行双向计数/ID 一致性校验
python3 scripts/render_collation_markdown.py \
  data/private/collation/corpus_collation_checklist.jsonl \
  data/private/collation/CORPUS_COLLATION_CHECKLIST.md

# 2. 查看全库知识卡经同义归并后的高频地点分布（如 明水/明水镇、芽庄湖/浒山泊、绣惠/旧章丘城）
python3 scripts/build_topic_pack.py --list-places

# 3. 按主题/地点/商号一键拼装写作素材包（自动展开历史别名、附 P1-P3 校勘避坑护栏与原书物理页切片）
python3 scripts/build_topic_pack.py \
  --topic "旧军孟氏" \
  --include-excerpts \
  --output data/private/topic_packs/旧军孟氏.md
```

## 单一书目注册表、Tier-2 跨卷策展与公开边界门禁

- **书目单一事实源**：`scripts/catalog_specs.py` 统一维护全部卷次的 `BOOK_CATALOG_SPECS`（含已证实 `publication_year`）并自动派生 `CANONICAL_BOOK_SLUGS` 与 `BOOK_TITLES_SET`，供 `sync_mineru_to_local.py`、`validate_collation_checklist.py`、`merge_entry_shards.py` 和 `check_repo_boundary.py` 共用。
- **Tier-2 跨卷策展总条目（`scripts/curate_canonical_entries.py`）**：
  ```bash
  # 发现多书覆盖的候选策展主题聚簇
  python3 scripts/curate_canonical_entries.py --discover-clusters

  # 为指定主题生成 Tier-2 草稿骨架（可追加写入 data/private/curated/canonical_entries.jsonl）
  python3 scripts/curate_canonical_entries.py --scaffold "城子崖" --gazetteer data/private/places_gazetteer.jsonl --dry-run

  # 预检人工复核且授权公开的候选条目。正式输出到独立版本，仓库模板始终为空
  python3 scripts/curate_canonical_entries.py --compile-public --dry-run
  ```
- **公开边界检查与本地 Git 钩子**：
  ```bash
  # 安装本地 pre-commit 钩子（提交前自动检查暂存区边界 + 公开模板）
  python3 scripts/install_git_hooks.py

  # 仅扫描 Git 暂存区（或默认扫描已跟踪 + 暂存 + 未忽略的新建文件）
  python3 scripts/check_repo_boundary.py --staged
  python3 scripts/check_repo_boundary.py
  ```

## 一手老照片与实景图库管线（`manage_photos.py`）

用于从 Google Photos Takeout（目录或 `.zip`）、本地照片目录或 Google Drive 无损建档、按批考证、压制去 EXIF 轻量 WebP 并挂接到 Tier-1 / Tier-2 知识卡（原始母本与未审照片永不进入 Git）：

```bash
# 1. 无损盘点、SHA-256 去重、EXIF/Takeout/GPS 提取与纸质正反面配对
python3 scripts/manage_photos.py scan --source "<Takeout目录或ZIP或gdrive路径>"

# 2. 按 10-15 张切分待审批次并生成编号缩略图拼版（子代理 5 张/组并行看图）
python3 scripts/manage_photos.py prepare-batch --batch-name batch-001 --batch-size 10

# 3. 写入视觉 OCR 考证并结合本地语料与地名表匹配候选知识卡，输出极简核对表
python3 scripts/manage_photos.py cross-check \
  --findings-json data/private/photos/review_batches/batch-001_findings.json \
  --use-corpus
python3 scripts/manage_photos.py render-review \
  --batch-json data/private/photos/review_batches/batch-001.json \
  --output data/private/photos/review_batches/batch-001.md

# 4. 收到用户一句话拍板后批量落盘（支持 #1/#2 序号）、导出 100-250 KiB 去 EXIF WebP 并自动注入条目库
python3 scripts/manage_photos.py apply-review \
  --batch-json data/private/photos/review_batches/batch-001.json \
  --decisions-json data/private/photos/review_batches/batch-001_decisions.json
python3 scripts/manage_photos.py export-web
python3 scripts/merge_entry_shards.py --require-anchors --parsed-root data/private/drive_mirror/parsed \
  --seed-entries data/private/drive_mirror/research/首批知识条目草稿.json \
  --gazetteer data/private/places_gazetteer.jsonl
python3 scripts/manage_photos.py sync-curated
python3 scripts/prepare_local_reader.py

# 5. 查看入库进度、全量一致性审计与备份清单至 Google Drive
python3 scripts/manage_photos.py status
python3 scripts/manage_photos.py audit
python3 scripts/manage_photos.py sync-drive --direction push
```
