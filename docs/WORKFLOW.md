# 资料工作流

## 目标与入口

既有总线设计与标准目录以 [DATA_PIPELINE.md](DATA_PIPELINE.md) 为准：`AI-Cloud-Hub/inbox-drop/` 接收新材料，`cloud-hub-01` 巡检并调度 `ky-4090` GPU（MinerU 4.2.3 / Whisper）与 Vertex AI 完成解析精编，`AI-Cloud-Hub/datasets/zhangqiu/parsed/<book_slug>/` 保存标准解析产物，`AI-Cloud-Hub/research/zhangqiu/CORPUS_INDEX.md` 保存跨书目索引。

原有离线本地脚本 `scripts/ingest_pdf.py`（RapidOCR，已支持 POSIX `fcntl` 与 Windows `msvcrt` 跨平台目录锁）保留作为无远端 GPU 时的应急兜底。在日常开发中，书目目录由单一事实源 `scripts/catalog_specs.py` 统一登记，再通过 `scripts/sync_mineru_to_local.py` 将 `ky-4090` MinerU 产物同步为本地 gitignored 的 `site/data/catalog.local.json`，避免重复 OCR。

| Drive 目录 | 用途 |
| --- | --- |
| `章丘/` | 用户收藏原版 PDF 与后续可能产出的整理区；新增 PDF 后告知代理“更新了”，即自动同步增量至 `raw-pdfs/` 与 `inbox-drop/` |
| `AI-Cloud-Hub/inbox-drop/` | 云端自动化巡检统一投料口（PDF、链接、音视频、图片直接放入此目录即自动解析） |
| `AI-Cloud-Hub/datasets/zhangqiu/raw-pdfs/` | 原始章丘 PDF 归档（`章丘/` 根目录原件保留不动） |
| `AI-Cloud-Hub/datasets/zhangqiu/parsed/<book_slug>/` | 主力 MinerU 4.2.3 标准化解析产物（`full.md`、`content_list.json`、`toc.json`、`metadata.json`、`images/`） |
| `AI-Cloud-Hub/inbox-processed/` | `cloud-ops-bus` 自动投递精编报告（`.md`）与单条解析副本 |
| `AI-Cloud-Hub/research/zhangqiu/` | 跨书目语料总索引 `CORPUS_INDEX.md`、长期校勘清单 `CORPUS_COLLATION_CHECKLIST.md` / `corpus_collation_checklist.jsonl` 与首批手工草稿 `首批知识条目草稿.json` |

上表对应云端总线真实目录，`AI-Cloud-Hub` 数据平面权限受个人 Google 账号控制；公开 Git 仓库严禁包含 Drive ID、私有清单或整本 OCR 文本。若离线运行 `scripts/ingest_pdf.py`，生成的 `inbox/done/<source_id>/`（含 `source.json`、`pages.jsonl`、`images.zip`、`manifest.json`）同样保留原件哈希与 `ZQ-Sxxx` 映射，并通过 `sync_mineru_to_local.py` 统一接入站点原型。

每个来源保留 `source_id`（`ZQ-S001..ZQ-S110`，当前 110 卷）、`book_slug` 与总线 `item_id` 对应关系（统一登记在 `scripts/catalog_specs.py`；非书目古舆图辅源如 `AMS-NJ50-15` 独立登记，详见 [DATA_MODEL.md](DATA_MODEL.md)）；原版 PDF 保留在「章丘」目录并在 `raw-pdfs/` 存有归档副本。处理状态分别由 `cloud-ops-bus` `projects/zhangqiu/INBOX.md`（解析完成 `DONE`）与本工程私有清单三态字段协同管理。

## 本机试读与版本隔离

刷新书目后，以 `--require-anchors` 和 `--gazetteer data/private/places_gazetteer.jsonl` 重建单书层，再运行 `python scripts/prepare_local_reader.py`。本机阅读版可从引文回到书目、核对页、校勘异说和双点位置。书影索引保存在 `data/private/`，书影按需读取。`#roam`（时空穿行预录片段，索引 `site/local/genie/roam-clips.json`）为仅本地实验功能（`?local=1#roam`），默认不进入公开导航或公开构建。完整命令和可选地理图层见[本机试读与独立版本](LOCAL_READER.md)。

公开构建只通过 `scripts/build_public.py`，授权数据放在单独的版本目录，仓库模板始终为空。归档、校验和上传分开执行，构建脚本不连接服务器。

## 三种状态分别记

| 对象 | 状态 | 含义 |
| --- | --- | --- |
| 接收与解析 | `new` / `processing` / `done` / `needs_ocr` / `failed` | 文件是否完整接收、每页是否处理、产物是否写完 |
| 页质量及知识核对 | `pending_review` / `reviewed`，页上可有 `needs_review` | OCR、人名、地名、时间、引用是否检查 |
| 公开 | `not_cleared` / `approved`，条目 `draft` / `reviewed` / `published` | 是否可以进入面向读者的站点 |

`done` 不等于“全书文字完全准确”，也不等于“每一条历史叙述都已证实”。解析成功但存在低置信度、空识别的非空白页、表格或版式问题时，必须在清单列明页码，并保留原图供复核。缺失 OCR 引擎、OCR 执行失败、页面遗漏、图片抽取错误或输出校验失败时不能记 `done`。

## PDF 一次处理的步骤

1. **登记**：核对 MIME、大小、文件 ID、来源 URL、原文件名；下载完整原件，计算 SHA256。相同哈希复用已有结果，不因换文件名重复 OCR；不同哈希作为新版本。
2. **预检**：统计物理页数、文字层与图片；检查封面、版权页、目录、正文样本。书名、出版年不能仅从文件名推断；会议年和后记年不能直接当出版年。
3. **解析**：可靠文字层可抽取；扫描页或不可靠文字层使用 OCR。保留识别方式、引擎/模型版本、参数、行位置和质量问题。双栏及表格需保留版式信息。
4. **图片**：保留嵌入图或解码后的页图，按 SHA256 去重，并记录每次出现的页码与位置。整页扫描图标作 `page_scan`；不能把一页里所有图文都称为独立插图。
5. **验证**：页码必须从 1 到总页数连续；文本记录、图片索引一一可追溯；验证 ZIP CRC 和产物哈希。保存每页检查点便于中断恢复。
6. **归档**：产物上传成功并核对远程条目后，将新建来源包归入 `inbox/done`，原件保留原位置并以 source.json 关联；解析未完成的包保留原状态，记录失败原因。
7. **更新项目**：本轮公开提交仅含程序、通用流程和空模板；真实书目、批次统计、问题列表、草稿、Drive ID、完整扫描内容和认证文件保留私有区。

## 解析包内容

| 文件 | 内容 |
| --- | --- |
| `source.json` | 原 PDF 的 Drive ID、链接、原文件名和 SHA256；原件保留原位置 |
| `text.txt` | 完整抽取文本，逐页分隔 |
| `text.md` | 可读的逐页 Markdown，显示来源 ID 和 PDF 页码 |
| `pages.jsonl` | 每页一个记录，包含文本、方法、状态、图片映射及 OCR 诊断 |
| `image_index.json` | 图片 SHA256、类型、页码、包内路径 |
| `images.zip` | 抽取图像和内嵌索引；批量保存，避免数千次小文件上传 |
| `manifest.json` | 原件/产物哈希、页数、引擎参数、质量告警和完成状态 |

页码以 **PDF 物理页码（从 1 开始）** 为主键。印刷页码先留空；核对后可记录映射，但不能套用全书统一偏移，因为扉页、插页和附录可能打断对应关系。

## 链接和照片

链接可直接写进 `.txt`、`.md`、Google Doc 或 [`templates/link-inbox.md`](../templates/link-inbox.md) 的副本。先记录精确 URL、标题、收集日期、拍摄/发生年代与用户备注，再获取可访问正文与来源信息。无法访问时标 `unavailable`，不能仅凭标题补正文；付费或登录限制交由用户提供有权使用的内容。

照片先保留原图与拍摄时间/地点（若用户提供），不从人脸或背景猜私人身份。识别文字、图注、裁剪图与原件分别保存。是否用于网站由公开字段控制。

一手老照片与自有实景图库遵循「四阶段无损入库与开源授权」流程（工具：`scripts/manage_photos.py`，Schema：`schemas/photo_manifest.schema.json`）：
1. **无损盘点与去重建档（`scan`）**：只读读取本地目录、Google Photos Takeout（自动解析 `.supplemental-metadata.json`/`.json` 侧车及 ZIP 导出包）或 `gdrive:...` 目录，不动母本；按完整 64 位 `original_sha256` 自动去重并计算 `dhash`，提取 EXIF 时间/设备/GPS，自动识别纸质老照片正反面配对，分配稳定标识 `ZQ-IMG-0001..`，写入 `data/private/photos/photo_manifest.jsonl` 并在 `data/private/photos/proxies/` 生成 1024px 私有检视代理图。
2. **小批次视觉 + 语料交叉考证（`prepare-batch` / `cross-check`）**：每次按 10–15 张切片并输出编号缩略图拼版，调度子代理分批检视代理图 OCR 路牌/店招/碑刻/背面备注，结合本地文献库、`scripts/entity_aliases.py`、`scripts/places_registry.py`（A 表 136 个 WGS84 地点；B 表 `data/private/places_gazetteer.jsonl` 183 个扩展地点）及章丘行政沿革标尺生成时空与挂接初判；纯街景/古迹/建筑/民俗默认建议 `approved` 候选，含清晰亲友近景肖像或背面私人手写备注默认 `not_cleared`，绝不猜测私人身份。
3. **极简核对表与一句拍板（`render-review` / `apply-review`）**：输出编号核对表供用户口头批复修正，一键回写 `reviewed_by_user=true`、`public_status`、开源协议（默认 `CC BY 4.0`）与署名（默认 `摄影：rayshine / 来源：AI章丘（github.com/RayshineRen/zhangqiu）`）。
4. **去 EXIF 网页图导出与知识卡挂接（`export-web` / `merge_entry_shards.py` / `sync-curated` / `audit`）**：仅对 `approved` 且已人工确认的照片自动旋正、彻底剥离全部 EXIF/GPS/XMP，自适应压制为 `100–250 KiB`（硬帽 `<480 KiB`）轻量 WebP 写入 `site/assets/photos/ZQ-IMG-xxxx.webp`；`scripts/merge_entry_shards.py` 自动从 `photo_manifest.jsonl` 注入脱敏 `assets[]` 至 `entries.local.json`，`scripts/curate_canonical_entries.py` 跨卷继承并严控公开晋级；私有清单同步备份至 `gdrive:AI-Cloud-Hub/research/zhangqiu/photos/photo_manifest.jsonl`。

音视频与抖音/B 站图文素材须执行“三查 + 专名热词转写 + 预挂接”流程：投料按 `(platform, video_id)`、规范化 URL 与关键帧 dHash 去重；使用 `scripts/transcribe_zhangqiu_media.py` 加载源自 `scripts/entity_aliases.py` 与章丘专名库的 Whisper `hotwords` 及 `initial_prompt` 执行转写与留痕同音校对（原始识别文本保留在 `raw_text`）；对 `is_image_note` 图文轮播配乐或纯 BGM 视频强制隔离至 `bgm_raw_segments`，避免将歌曲歌词/网络热梗误入逐字稿；同步在私有区生成 `data/private/media/media_manifest.jsonl`（Schema：[`schemas/media_manifest.schema.json`](../schemas/media_manifest.schema.json)）记录三查结论、`captured_year`、`canonical_places` 与候选条目挂接关系，并默认保持 `license="copyrighted_reference_only"` / `public_status="not_cleared"`。

### 高空航拍全景素材的本机一键同步与 `?local=1` 预览

对于未获公开授权但具备空间方位参考价值的高空航拍全景组图（例如 `AI-Cloud-Hub/datasets/zhangqiu/media/20261229-102207-01-20261229-zhangqiu-douyin-aerial-/` 中的 6 帧章丘高空全景 `slide_01.jpg`–`slide_06.jpg`），一律保留在被 Git 忽略的本机私有区，不裁切、不抹除原图内嵌地名标注，默认强制 `license="copyrighted_reference_only"` 与 `public_status="not_cleared"`，仅通过 `site/local/aerial/` 供本机回环 `?local=1` 模式预览。

在仓库根目录依次执行以下命令（不含任何 Google Drive File ID 或密钥）：

```bash
# 1. 从个人 Google Drive 归档目录同步 6 张航拍原图至本地私有区
rclone copy \
  "gdrive:AI-Cloud-Hub/datasets/zhangqiu/media/20261229-102207-01-20261229-zhangqiu-douyin-aerial-" \
  "data/private/media/items/20261229-102207-01-20261229-zhangqiu-douyin-aerial-" \
  --include "slide_*.jpg" --include "metadata.json"

# 2. 登记至 data/private/media/media_manifest.jsonl 并一步生成 site/local/aerial/ 预览数据
python scripts/prepare_local_reader.py --register-aerial --aerial-only \
  --item-id "20261229-102207-01-20261229-zhangqiu-douyin-aerial-" \
  --title "章丘高空航拍全景组图（6帧）" \
  --author "🌍我在地球的日子✈️" \
  --source-url "https://v.douyin.com/N2H1wI4li5w/" \
  --platform douyin \
  --captured-year unknown \
  --landmarks "章丘全域,山大章丘龙山校区,小清河章丘港区,绣江河公园,明水古城,大站水库,万达广场,唐人中心" \
  --original-annotations "章丘全域,山大章丘龙山校区,小清河章丘港区,绣江河公园,明水古城,大站水库,万达广场,唐人中心"

# 3. 启动本机回环服务并打开“影像志 -> 高空全景”
python scripts/serve_local_rag.py --open
```

如需为 `slide_01.jpg`–`slide_06.jpg` 逐帧细化各自对应的地标与原图地名标注，可在私有区准备一份 `data/private/media/aerial_slides.local.json` 并通过 `--slides-json data/private/media/aerial_slides.local.json` 传入（或直接编辑 `data/private/media/media_manifest.jsonl` 中该条目的 `slides[]` 数组，再运行 `python scripts/prepare_local_reader.py` 或 `python scripts/prepare_local_reader.py --aerial-only`）：

```json
[
  {"index": 1, "filename": "slide_01.jpg", "title": "章丘全域高空俯瞰", "landmarks": ["章丘全域"], "original_annotations": ["章丘"]},
  {"index": 2, "filename": "slide_02.jpg", "title": "山大章丘龙山校区航拍", "landmarks": ["山大章丘龙山校区"], "original_annotations": ["山大章丘龙山校区"]},
  {"index": 3, "filename": "slide_03.jpg", "title": "小清河章丘港区航拍", "landmarks": ["小清河章丘港区"], "original_annotations": ["小清河章丘港区"]},
  {"index": 4, "filename": "slide_04.jpg", "title": "绣江河公园与明水古城航拍", "landmarks": ["绣江河公园", "明水古城"], "original_annotations": ["绣江河公园", "明水古城"]},
  {"index": 5, "filename": "slide_05.jpg", "title": "大站水库高空航拍", "landmarks": ["大站水库"], "original_annotations": ["大站水库"]},
  {"index": 6, "filename": "slide_06.jpg", "title": "明水古城、万达广场与唐人中心城区航拍", "landmarks": ["明水古城", "万达广场", "唐人中心"], "original_annotations": ["明水古城", "万达广场", "唐人中心"]}
]
```

服务启动后，在浏览器访问 `http://127.0.0.1:8080/?local=1#photos?group=高空全景` 即可按地标筛选、左右切换 6 帧全景、使用滚轮或 `＋` / `－` / `0` 放大拖动核对原图地名标注，并查看署名作者、抖音原链接、年份未知（`unknown`）与版权受限提示。非 `?local=1` 公开模式不请求 `local/aerial/`，`scripts/build_public.py` 与 `scripts/check_repo_boundary.py` 亦严格阻断私有媒体入库或进入公开构建包。

## 从材料变成知识条目

一条内容至少要能回答：讲什么、与章丘哪个地点有关、发生在什么时间或时期、依据哪本书哪一页、有哪些不确定性。先写短摘要再写详述。语料采用两层知识模型（详见 [DATA_MODEL.md](DATA_MODEL.md)）：**Tier 1 单书证据分片**（`data/private/shards/ZQ-Sxxx.entries.jsonl` -> `scripts/merge_entry_shards.py --require-anchors` -> `site/data/entries.local.json`）逐卷忠实留痕；**Tier 2 跨卷策展总条目**（`data/private/curated/canonical_entries.jsonl` -> `scripts/curate_canonical_entries.py --compile-public` -> 独立版本的 `data/entries.json`）经人工复核与 `WGS84` 坐标核验且授权公开后方能晋级至公开站点。存在矛盾时保留不同来源和分歧，不自动合并为一个肯定结论；跨册校勘三原则（多源互证纠错留痕、单证与歧说并存、长期清单动态回访）及校验流程详见 [COLLATION_CHECKLIST.md](COLLATION_CHECKLIST.md)。

民间故事记录为 `folklore`，口述为 `oral_history`，史料叙述为 `historical_record`。古地名与今地名的对应需要证据；无法定位的条目仍可进入列表，但不出现在地图上。坐标须记录坐标系、精度和依据。

## 触发与自动化

1. **云端常驻管线（主路）**：`cloud-hub-01` 通过系统定时巡检 `AI-Cloud-Hub/inbox-drop/`（每 2 分钟执行 `hub/inbox/process_inbox.py`），对大 PDF / 扫描件通过安全隧道调用 `ky-4090` 运行 MinerU 4.2.3，再用 Vertex AI 生成精编摘要并写入 `projects/zhangqiu/INBOX.md` 与推送 Webhook。
2. **站点同步、边界钩子与研发派单**：本地首次克隆后运行 `python scripts/install_git_hooks.py` 安装 `pre-commit` 公开边界检查钩子；日常运行 `python scripts/sync_mineru_to_local.py` 将 MinerU 解析结果刷新到 `site/data/catalog.local.json`。后续站点工程开发通过 `cloud-ops-bus` Dual-Agent Dev Relay 派单推进（`agy` 负责特性/架构/重构/文档，`codex` 负责 bugfix/审查/测试修复；禁用 `claude`）。
3. **离线兜底**：若在无远端 GPU 环境下需要紧急解析单个 PDF，可在 Windows 或 Linux/容器环境中调用 `scripts/ingest_pdf.py` 作为离线 RapidOCR 应急路径。密钥与服务配置仅存放在云端/本机环境文件，绝不提交 Git，公开构建（`scripts/build_public.py`）继续只纳入明确标注为 `published` 且 `approved` 的内容。
