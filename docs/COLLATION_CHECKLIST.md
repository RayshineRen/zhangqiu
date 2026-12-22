# 章丘语料校勘原则与长期校勘清单架构

本文档定义「AI 章丘」多卷地方文献语料库的**三项核心校勘原则**、**长期校勘清单（Living Collation Checklist）数据结构**、**公开仓库与私有数据平面边界**，以及后续新书目（当前 `ZQ-S001`–`ZQ-S110` 共 110 卷及未来持续入库批次）接入时的动态回访机制。

---

## 1. 三项核心校勘原则（Collation Principles）

在跨册检索、精编抽取与结构化知识入库全流程中，所有年代、人名、地名、统计数字及叙事分歧均严格遵循以下三项一等原则（在 Schema 与校验器中以 `P1` / `P2` / `P3` 显式编码）：

### P1 — 多源互证纠错留痕（Corroborated Correction with Visible Mark）
- **适用条件**：当多部**相互独立**的文献（排除同源重收后）或同篇内部确凿上下文与历表共同印证某一事实，而单一条目或段落明显存在讹误时。
- **处置准则**：在衍生知识层予以订正，但**严禁静默覆盖（No Silent Overwrites）**。必须同步生成结构化显式校勘记（`visible_mark_spec`），完整保留：
  1. 原始误读字词或数值（`erroneous_reading`）；
  2. 拟订正读法（`proposed_reading`）；
  3. 涉事卷次与物理页码/段落定位（`target_source_id`、`target_locus`）；
  4. 多源互证依据（`corroborating_sources`、`corroborating_basis`）；
  5. 错因层级定性（`ocr_or_refine` 扫描识别/精编转写/索引归并失真 vs. `source_typo` 原书排印/算术/历算笔误；未核原书书影前标 `undetermined_pending_image`）。
- **底本红线**：底层解析归档文件（`AI-Cloud-Hub/datasets/zhangqiu/parsed/<book_slug>/full.md`）作为流水线原始证据保存，不在未核原书页面影像的情况下直接篡改。

### P2 — 单证与歧说并存保留出处（Preserve Single-Witness & Competing Variants）
- **适用条件**：当某一记载仅有孤证、各书存在不同史料来源或阶段口径分歧（如批复日与挂牌日、不同测绘或抽样分母、考古假说争鸣、口述记忆差异），或涉及**正史/考古记录（`historical_record`）与民间传说（`folklore`）分轨**而证据不足以强行归一时。
- **处置准则**：**严禁强行折中、平均或单边抹除异说**。必须在清单与知识库中登记开放问题，并列保留全部异文（`variants`），逐条附齐来源卷号（`ZQ-S001`..）、`book_slug`、1 起算 PDF 物理页码（`physical_pages`）及证据层级（`record_layer`）。

### P3 — 长期动态清单与新卷回访（Long-Lived Living Checklist）
- **适用条件**：校勘不是一次性静态清洗，而是伴随语料扩充持续演进的长期工程。跨册同源派生关系（如政协文史选辑重收、民间故事同刊源流播）、空间文化走廊与全库页码偏移规则，同样纳入清单持续维护。
- **处置准则**：每条校勘与关联记录均须维护稳定的 `id`、当前处置状态（`resolution_status`）及显式回访触发条件（`revisit_tags` + `revisit_triggers`）。每当新一批地方文献完成解析与精编（例如 `ZQ-S020`–`ZQ-S029` 文史资料后续卷次落地、或新增碑刻拓片与档案原件）时，按触发标签定向重访未决条目，不重跑无目标的盲目覆写。

---

## 2. 公开 Git 仓库与 Google Drive 数据平面边界

遵循 [README.md](../README.md)、[AGENTS.md](../AGENTS.md) 与 [WORKFLOW.md](WORKFLOW.md) 的公开仓库红线，校勘体系采用**架构/校验公开、语料清单私有**的双层分离设计：

| 层级 | 路径位置 | 存放内容 | 边界约束 |
| --- | --- | --- | --- |
| **Google Drive 数据平面（私有）** | `AI-Cloud-Hub/research/zhangqiu/corpus_collation_checklist.jsonl` | 机器可读的全量跨册校勘与内在联系记录（每行一个 UTF-8 JSON 对象） | 可含具体条目摘要、页码定位与私有数据平面元数据；不进入公开 Git |
| **Google Drive 数据平面（私有）** | `AI-Cloud-Hub/research/zhangqiu/CORPUS_COLLATION_CHECKLIST.md` | 由 JSONL 渲染生成的人类可读校勘总表、统计核对面板与新卷回访操作手册 | 与 `CORPUS_INDEX.md` 并列存放，**绝不覆盖或修改 `CORPUS_INDEX.md`** |
| **Google Drive 原始报告（只读）** | `AI-Cloud-Hub/research/zhangqiu/` 下各模型独立交叉比对报告 | `codex`（`gpt-6.2-astra`）与 `agy`（`gemini-4-neon-xhigh`）独立产出的跨册比对报告 | 作为只读导入源保存，保留各自检索底座差异说明 |
| **本地规范工作副本（私有，Git 忽略）** | `data/private/collation/corpus_collation_checklist.jsonl`、`CORPUS_COLLATION_CHECKLIST.md` | 与 Drive 对齐的本地唯一无版本号基线（历史批次快照归档于 `archive/`），由 `scripts/render_collation_markdown.py` 确定性渲染 | 不进入公开 Git；更新后回传 Drive 保持云地一致 |
| **GitHub 公开仓库（本仓）** | `schemas/corpus_collation_checklist.schema.json`、`docs/COLLATION_CHECKLIST.md`、`scripts/catalog_specs.py`、`scripts/validate_collation_checklist.py`、`scripts/render_collation_markdown.py`、`tests/` | 校勘原则规范、JSON Schema、书目单一事实源、一致性与边界校验/渲染脚本、合成脱敏测试样例及单元测试 | **严禁包含** 原始 PDF、大段受版权保护的 OCR 原文摘录、Google Drive 私有文件 ID、服务器 IP 或任何凭据 |

---

## 3. 清单 Schema 核心结构说明

完整机器可读定义见 [`schemas/corpus_collation_checklist.schema.json`](../schemas/corpus_collation_checklist.schema.json)（JSON Schema Draft 2020-12）。核心字段设计如下：

1. **标识与分类**
   - `id`：稳定唯一标识（支持 3–4 位编号 `ZQ-CL-001`..`ZQ-CL-9999`；公开测试夹具使用 `ZQ-CL-EXAMPLE-001`）。
   - `item_type`：
     - `variant_conflict`：跨册或同书内部的纪年、人名、地名、统计口径、世系或排印/OCR 异文冲突；
     - `cross_book_link`：跨册研究史演进链、同源互文去重网、地理走廊或三维民俗互证联系；
     - `index_or_seed_audit`：针对二级索引（`CORPUS_INDEX.md`）或种子草稿（`首批知识条目草稿.json`）的二手归并偏差审计记录（独立建类以避免在只读阶段误改索引原件）。
   - `principle` / `applicable_principles`：主控原则（`P1` / `P2` / `P3`）及共同适用原则列表。当 `principle == "P1"` 时，Schema 强制要求 `visible_mark_spec` 非空且 `disposition == "correct_with_visible_mark_after_image_check"`。

2. **实体、出处与证据分层**
   - `volumes_involved`：涉及的语料卷号列表（`ZQ-S001`..`ZQ-S999`，当前已登记 110 卷，规范 `book_slug` 由单一事实源 [`scripts/catalog_specs.py`](../scripts/catalog_specs.py) 统一维护）。
   - `variants`：异文或关联节点数组。每项包含 `label`、非原文照搬的分析性短摘要 `summary`、证据层级 `record_layer`（区分一手考古碑刻、官修正志档案、通史与三亲口述、民间传说 `folklore_or_legend`、二级精编索引 `secondary_digest_or_index`），以及精确到 `source_id`、`book_slug`、`source_layer` 与 1 起算 `physical_pages` 的引用列表 `citations`（未核书影前 `printed_pages` 保持 `null`）。

3. **错因分类与核验状态机**
   - `error_classification`：
     - `ocr_or_refine`：OCR 识别讹误，或精编简报/总索引转述压缩失真；
     - `source_typo`：原书编校笔误、算术误差、历朔换算错误或纪年倒植；
     - `variant_account`：史料来源、测绘/统计口径、事件阶段、口述视角或正史与传说分轨差异；
     - `undetermined`：现有文本层或精编层不足以断定错因（如无法区分原书误印与 OCR 误识），待查原书页面影像或外部一手书证；
     - `complementary_link`：仅限 `item_type == "cross_book_link"` 的跨册互补证据链与同源关系记录。
   - `verification_status`（严格区分模型推论与影像实核）：
     - `model_conclusion_unverified`：**Step 1 导入默认值**——来自模型跨册比对报告（基于解析文本或精编摘要），**尚未核对原书 PDF 扫描页影像**；
     - `text_verified_pending_image`：已人工复核 `full.md` 上下文，仍待核对原书扫描图；
     - `image_verified`：已核对原书 PDF 扫描图像确认字形与版式；
     - `externally_corroborated`：已结合原书影像及外部金石拓片、原始档案或权威年表双重坐实。

4. **多代理与人工复核归属及材料底座溯源**
   - `model_attribution`：`both`（Codex + agy 双报告归并）、`codex_only`（仅 Codex 检出）、`agy_only`（仅 agy 检出）、`human_only`（纯人工史料/影像复核）或 `multi_source`（人工与一个及以上模型共同复核）。
   - `source_reports`：每条支持 1–3 份来源报告，逐份记录 `agent`（`codex` / `agy` / `human`）、按代理前缀校验的 `model`（如 `gpt-6.2-astra`、`gemini-4-neon-xhigh`、`gemini-4-carbon-high`、`human-editor`）、原报告条目编号 `report_item_ids` 及检索底座 `evidence_basis`：
     - `parsed_full_md_and_digests`：同时核对了索引、精编及 `full.md` 物理页上下文；
     - `digests_index_and_seeds_no_full_md`：在未落盘 `full.md` 条件下基于总索引、种子草稿与精编报告排查，并列出待核原文清单。
   - 合并重叠条目时保留两侧各自的报告编号与细粒度发现，绝不丢弃任一代理或人工复核的独有判断。

5. **处置状态与回访触发器**
   - `resolution_status`：`pending_image_check`（待核原书影像/全文定位）、`open`（歧说并存或待外部书证）、`revisit_with_s020_s029`（历史批次文史回访）、`revisit_on_new_ingest`（随任意后续新批次文献入库定向回访）、`resolved_with_visible_mark`、`resolved_variants_preserved`。
   - `revisit_tags` / `revisit_triggers`：除保留 6 个标准化基础标签（`s020_s029_wenshi_ingest`、`pdf_page_image_check`、`full_md_locator_check`、`external_primary_source`、`corpus_index_rebuild`、`gazetteer_or_survey_update`）外，支持可扩展命名空间标签 `batch:<slug>`、`topic:<slug>`、`vol:<slug>`，配合逐条具体核查条件做定向回访。

---

## 4. 新书目（含 `ZQ-S020`–`ZQ-S029`）动态回访流程

当后续批次文献（如章丘政协文史资料 `ZQ-S020`–`ZQ-S029`）在云端完成 MinerU GPU 解析与 Phase 2 精编简报后，按以下四步增量更新校勘清单：

1. **定向筛选待回访条目**：筛选 `corpus_collation_checklist.jsonl` 中 `resolution_status == "revisit_with_s020_s029"` 或 `revisit_tags` 含 `"s020_s029_wenshi_ingest"` 的记录（重点覆盖近现代工运、长白山抗战、民国地方武装与案件、旧军孟氏商号、五音戏班社与灌片、同姓宗族谱系及政协文史同篇重收识别）。
2. **先做同源互文去重**：依据清单中的同源派生规则，先核查新卷篇目是否与 `ZQ-S008`–`ZQ-S010` 存在底本重收或节选关系；同源文本仅补充版本异文，不虚增为独立互证源。
3. **分原则更新状态**：
   - 若新卷提供独立一手证据并结合原书页面影像坐实某处确系讹误，按 **P1** 补充 `visible_mark_spec` 并将 `verification_status` 推进至 `image_verified`；
   - 若新卷带来新的口述视角或不同日期/统计口径，按 **P2** 追加至该条目的 `variants` 数组，保留完整卷页出处；
   - 若发现全新跨册冲突或关联线索，按顺序分配新 `ZQ-CL-xxx` 编号追加，保持既有 ID 永久稳定。
4. **重新渲染与一致性校验**：通过 `scripts/render_collation_markdown.py` 由更新后的 `data/private/collation/corpus_collation_checklist.jsonl` 确定性渲染 `data/private/collation/CORPUS_COLLATION_CHECKLIST.md`，运行下方校验脚本通过后再同步回 `AI-Cloud-Hub/research/zhangqiu/`。

---

## 5. 本地校验与测试命令

仓库提供轻量级 Schema 与一致性校验脚本 [`scripts/validate_collation_checklist.py`](../scripts/validate_collation_checklist.py)（纯标准库实现，不扫描或修改任何解析书稿）：

```bash
# 1. 校验公开脱敏示例夹具（启用公开仓边界检查，禁止包含任何私有文件 ID）
python3 scripts/validate_collation_checklist.py \
  tests/fixtures/collation_checklist_sample.jsonl \
  --forbid-private-ids

# 2. 校验私有数据平面导出件（强制要求未影像核验状态，并与配套 Markdown 核对条目及统计数）
python3 scripts/validate_collation_checklist.py \
  /path/to/corpus_collation_checklist.jsonl \
  --markdown /path/to/CORPUS_COLLATION_CHECKLIST.md \
  --require-unverified

# 3. 运行全仓单元测试与站点公开边界检查
python3 -m unittest discover -s tests -p "test_*.py"
python3 scripts/validate_public.py
```
