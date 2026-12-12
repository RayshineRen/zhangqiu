---
name: zhangqiu-photo-archive
description: >-
  End-to-end 4-stage SOP for collecting, deduplicating, visually verifying against
  the Zhangqiu local corpus, getting one-line user approval, compressing EXIF-free
  WebP derivatives, and linking first-hand old photos / original photography
  (Google Photos Takeout, local folders, or Google Drive) to AI Zhangqiu Tier-1
  and Tier-2 knowledge cards. Use whenever the user shares a Google Photos export,
  Drive photo directory, or local photo folder to add to AI Zhangqiu, asks to review
  the next batch of photos, or asks to export/sync approved photos.
---

# AI 章丘 · 一手老照片与自有实景图库标准操作规程（SOP）

坚持**「省力优先（AI 承担 95% 机械整理与考证，用户只做一句话口头拍板）、无损留底、公开边界零泄漏」**四阶段流程。

- **默认开源协议**：`CC BY 4.0`
- **默认署名格式**：`摄影：rayshine / 来源：AI章丘（github.com/RayshineRen/zhangqiu）`
- **单一事实源（私有，Git 忽略）**：`data/private/photos/photo_manifest.jsonl`（Schema：`schemas/photo_manifest.schema.json`）
- **云端对齐目录**：`gdrive:AI-Cloud-Hub/research/zhangqiu/photos/`

---

## Stage 0: 盘点前云地基线检查（防重号分叉）

1. 检查本地是否已有 `data/private/photos/photo_manifest.jsonl`：
   ```bash
   python scripts/manage_photos.py status
   ```
2. 若在跨设备续跑或本地清单为空，先从 Google Drive 拉取最新基线，避免 `ZQ-IMG-xxxx` 编号分叉：
   ```bash
   python scripts/manage_photos.py sync-drive --direction pull
   ```

## Stage 1: 无损盘点、去重建档与正反面配对（绝不动母本）

支持 Google Photos Takeout（解压目录或直接传 `.zip` 压缩包，自动读取 `.supplemental-metadata.json`/`.json` 侧车时间、GPS 与描述）、本地文件夹或 `gdrive:...` 远端目录（自动经 `rclone copy --ignore-existing` 只读镜像）；已安装 `ffmpeg` 或 `pillow-heif` 时自动解码 iPhone `.heic`/`.heif`：

```bash
python scripts/manage_photos.py scan --source "<Takeout目录或ZIP或gdrive路径>"
```

扫描后立即向用户简要汇报：新增照片数、精确去重跳过的重复件数、EXIF/Takeout 时间与 GPS 覆盖率、检测到的纸质老照片正反面配对数、以及任何无法解码的相机 RAW 文件列表。

## Stage 2: 小批次视觉 OCR + 45 本章丘语料交叉考证（每次 10–15 张）

1. 切分下一批待审照片并生成带编号的私有缩略图拼版与 5 张/组子代理切片：
   ```bash
   python scripts/manage_photos.py prepare-batch --batch-name batch-001 --batch-size 10
   ```
2. **并行只读子代理看图（防止撑爆主上下文）**：
   - 读取 `data/private/photos/review_batches/batch-001.json` 中的 `subagent_chunks`（每组最多 5 张）。
   - 为每组启动一个只读 `research` 子代理，**只读取 `data/private/photos/proxies/ZQ-IMG-xxxx.jpg`（1024px 代理图，严禁直接读取十几 MB 原图）**，要求返回紧凑 JSON 数组，每项包含：
     - `asset_id`
     - `side`（`single` / `front` / `back` / `album_page`）与发现的 `paired_asset_id`
     - `visible_text_ocr`（路牌、店招、横幅、碑刻、照相馆印章原文）
     - `back_inscription_ocr`（若为纸质背面，逐字抄录手写年月/地点/备注）
     - `visual_clues`（建筑风貌、服饰车辆、地貌、相纸色偏）
     - `has_identifiable_portraits`（画面是否含清晰亲友/私人近景肖像；**保守判定，绝不猜测私人身份**）
     - `title`、`caption`、`captured_year`、`time_label`、`proposed_place_terms`、`roles`、`uncertainties`
3. **融合 45 本语料与地名注册表交叉考证**：
   - 将各子代理返回的 JSON 合并写入 `data/private/photos/review_batches/batch-001_findings.json`，执行：
   ```bash
   python scripts/manage_photos.py cross-check \
     --findings-json data/private/photos/review_batches/batch-001_findings.json \
     --use-corpus
   ```
   - 自动叠加章丘行政断代标尺（「公社/大队」1958–1984、「章丘县」<1992.8、「章丘市」1992.8–2016.9、「章丘区」>2016.9、「明水古城」>2023.9）、`scripts/entity_aliases.py`、`scripts/places_registry.py`（117 个 WGS84 地点）及 45 本本地 `full.md` 逐页互证。

## Stage 3: 输出极简核对表，等用户一句话拍板

```bash
python scripts/manage_photos.py render-review \
  --batch-json data/private/photos/review_batches/batch-001.json \
  --output data/private/photos/review_batches/batch-001.md
```

- 将核对表（含 `#1..#N` 编号、文件名、时空初判与依据、拟定标题简述、公私建议、拟挂接条目 ID、存疑点）及缩略图拼版路径直接呈给用户；
- **暂停等待用户一句话批复**（如“#1-#5 是1994年明水汇泉路，#6改绣惠老城门，#8含家人不公开，其余按此入库”），严禁跳过人工确认直接把照片置为 `approved`。

## Stage 4: 批量落盘、去 EXIF 压图、知识卡挂接与云地同步

收到用户批复后，按 `#1..#N` 序号或 `ZQ-IMG-xxxx` 生成 `batch-001_decisions.json`，顺序执行：

```bash
# 1. 回写用户拍板结论（支持 batch_index: 1 或 "#1"）
python scripts/manage_photos.py apply-review \
  --batch-json data/private/photos/review_batches/batch-001.json \
  --decisions-json data/private/photos/review_batches/batch-001_decisions.json

# 2. 仅为 approved + reviewed_by_user=True 照片导出 100-250 KiB 去 EXIF/GPS WebP（自动清理撤权图）
python scripts/manage_photos.py export-web

# 3. 重跑 Tier-1 合并自动注入脱敏 assets[] 到 site/data/entries.local.json（不手改 45 卷分片）
python scripts/merge_entry_shards.py \
  --catalog site/data/catalog.local.json \
  --parsed-root data/private/drive_mirror/parsed \
  --seed-entries data/private/drive_mirror/research/首批知识条目草稿.json \
  --shards-dir data/private/shards \
  --gazetteer data/private/places_gazetteer.jsonl \
  --require-anchors \
  --output site/data/entries.local.json

# 4. 如有 Tier-2 策展库，同步刷新
python scripts/manage_photos.py sync-curated
python scripts/prepare_local_reader.py

# 5. 全量审计与备份清单回 Google Drive
python scripts/manage_photos.py audit
python scripts/manage_photos.py sync-drive --direction push
```

## Mandatory Public Boundary Gates（提交任何公开改动前必跑）

```bash
python scripts/check_repo_boundary.py
python scripts/validate_public.py
python scripts/validate_collation_checklist.py tests/fixtures/collation_checklist_sample.jsonl --require-unverified --forbid-private-ids
python -m unittest discover -s tests -p "test_*.py" -v
```
