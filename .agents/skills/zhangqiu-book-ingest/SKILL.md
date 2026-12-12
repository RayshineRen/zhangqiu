---
name: zhangqiu-book-ingest
description: >-
  Standard operating procedure for ingesting new Zhangqiu historical books,
  refreshing HD PDF scans, extracting verified per-book knowledge shards,
  running P1-P3 cross-volume collation updates, and keeping local private
  artifacts synchronized with Google Drive AI-Cloud-Hub. Use whenever the user
  uploads or adds new PDFs to Drive "章丘/" or inbox-drop, replaces a blurry
  PDF with an HD scan, asks to extract knowledge cards from newly parsed books,
  or asks to update and sync the collation checklist and local catalog.
---

# Zhangqiu Book Ingest, Shard Extraction & Collation Sync SOP

Follow this end-to-end procedure whenever new Zhangqiu source books arrive or an existing PDF is refreshed with a higher-resolution scan.

## Phase 0: Pre-Flight Baseline Check (Prevent Split-Brain & Clashes)

1. **Check active workspace & cloud baseline first**:
   - Inspect `git status --short -b` and local `data/private/collation/`, `data/private/shards/`, and Google Drive `gdrive:AI-Cloud-Hub/research/zhangqiu/` (`rclone lsf --format pst ...`).
   - Confirm which side holds the newest `corpus_collation_checklist*.jsonl` (highest `ZQ-CL-xxx` ID). **Never append new `ZQ-CL-xxx` IDs onto an outdated baseline**—sync from the newer side first so IDs never fork.
2. **If refreshing an existing `ZQ-Sxxx` with an HD PDF**:
   - Complete GPU MinerU parsing and `CORPUS_INDEX.md` refresh **before** running collation merges that cite that volume.
   - Compare old vs. new `page_count` and `source_sha256` in `metadata.json`. If physical page count shifted, audit physical-page offsets in `data/private/shards/ZQ-Sxxx.entries.jsonl` and `corpus_collation_checklist.jsonl`, and re-check whether legacy `ocr_or_refine` misreadings resolved in the HD scan.

## Phase 0.5: Bulk GPU Parsing & Two-Phase Mirroring (`scripts/batch_gpu_ingest.py`)

When ingesting multiple new PDFs at once via `ky-4090` (4× RTX 4090 D), use `scripts/batch_gpu_ingest.py` (configurable via env vars `ZHANGQIU_RCLONE_BIN`, `ZHANGQIU_GPU_HOST`, `ZHANGQIU_REMOTE_INCOMING`, `ZHANGQIU_REMOTE_OUTPUT`, `ZHANGQIU_REMOTE_PARSER_BIN`):

1. **Drive parity & no-proxy rule for `rclone`**:
   - Run `python scripts/batch_gpu_ingest.py sync-raw` using the default environment — **never override `HTTP_PROXY`/`HTTPS_PROXY` on `rclone`**, as forcing local proxy ports causes large media transfers to time out.
2. **Single-SSH remote 4-GPU dynamic scheduling**:
   - Avoid launching multiple simultaneous local `ssh` sessions over WAN/FRP tunnels (simultaneous handshakes can stall). Run `python scripts/batch_gpu_ingest.py parse-remote --source-ids ZQ-Sxxx ... --gpus 0,1,2,3`, which pushes a single LF-only remote Python dispatcher over one SSH connection, skips already-valid outputs (`parsed_pages == page_count` and `broken_image_links == 0`), and dynamically fills idle GPUs.
3. **Two-phase pull (start shard extraction immediately) + tar pipe-drain**:
   - First run `python scripts/batch_gpu_ingest.py pull-text --source-ids ...` (~10s for text + metadata only, excluding `.chunks/` and `images/`) so Phase 2 shard extraction can begin immediately.
   - In parallel, run `python scripts/batch_gpu_ingest.py pull-images --source-ids ...` (explicitly drains trailing tar bytes from `stdout` before `wait()` to prevent SSH pipe deadlocks), then mirror complete parsed folders to Google Drive via `python scripts/batch_gpu_ingest.py sync-drive --source-ids ...` and audit all local volumes via `python scripts/batch_gpu_ingest.py audit-images`.

## Phase 1: Register Volumes & Sync Local Catalog

1. **Register new volumes in the single source of truth**:
   - Register every new `(ZQ-Sxxx, <nn>-<book-slug>)` once in `BOOK_CATALOG_SPECS` inside `scripts/catalog_specs.py` (populate `publication_year` only when explicitly attested on copyright page/title; otherwise `None`). Both `scripts/sync_mineru_to_local.py` and `scripts/validate_collation_checklist.py` import `catalog_specs.py` automatically.
   - Register newly attested Zhangqiu villages, towns, and landmarks in **both** `scripts/entity_aliases.py` (strictly collision-free) **and** `scripts/places_registry.py` (WGS84 coordinates inside `ZHANGQIU_WGS84_BOUNDS`), then pass `--gazetteer data/private/places_gazetteer.jsonl` to the merge. An optional `--export` snapshot of the code registry needs a new file. Never replace the private overrides.
   - Update `docs/DATA_PIPELINE.md`, `docs/PROJECT_CONTEXT.md`, and canonical slug coverage in `tests/test_collation_checklist.py`.
2. **Refresh `site/data/catalog.local.json` safely**:
   ```bash
   # From local mirror (fastest when full.md/metadata.json already mirrored locally):
   python scripts/sync_mineru_to_local.py --parsed-root data/private/drive_mirror/parsed

   # Or single-command batch fetch directly from Drive:
   python scripts/sync_mineru_to_local.py
   ```
   - `sync_mineru_to_local.py` preserves existing non-empty `site/data/entries.local.json` by default and records `source_sha256` + `parsed_at`. Pass `--overwrite-entries` only when intentionally resetting local entries.
3. **Inspect new books quickly without dumping raw `full.md` into context**:
   ```bash
   python scripts/merge_entry_shards.py --parsed-root data/private/drive_mirror/parsed --inspect-book ZQ-Sxxx
   python scripts/merge_entry_shards.py --parsed-root data/private/drive_mirror/parsed --inspect-book ZQ-Sxxx --keyword "关键词"
   python scripts/merge_entry_shards.py --parsed-root data/private/drive_mirror/parsed --inspect-book ZQ-Sxxx --read-pages "12-15,30"
   ```

## Phase 2: Per-Book Knowledge Shard Extraction

Author one private JSONL shard per book at `data/private/shards/ZQ-Sxxx.entries.jsonl` (never hand-edit `site/data/entries.local.json`). Every citation MUST include a verbatim `anchor` (>= 2 chars) verified against that exact 1-based physical page in `full.md`.

### Domain Pitfall Guardrails for New Books

1. **Spatial scope filter for provincial/municipal anthologies**: For multi-region books (e.g., provincial archaeology collections or municipal surveys), extract **only** chapters/reports covering modern Zhangqiu jurisdiction or historically affiliated seats and corridors (东平陵, 高唐, 章历, 齐长城章丘段). Do not create Zhangqiu cards from unrelated counties.
2. **Historical jurisdiction continuity**: Do not mechanically filter out texts missing the modern string “章丘” (e.g., pre-1949 reports referencing “历城县龙山镇” for 城子崖 / 龙山遗址). Keep the attested `place_names` verbatim; if a new historical/village alias appears, add it to `scripts/entity_aliases.py`.
3. **Traditional Chinese / vertical-layout scans**: Keep `citation.anchor` in exact source characters (Traditional Chinese if `full.md` is Traditional) so mechanical page-anchor checks pass, while writing card `title`, `summary`, and `body` in standardized Simplified Chinese. Record recurring archaic character OCR errors in the collation checklist.
4. **Evidence layer & radiocarbon separation**: Separate `record_type` (`historical_record`, `oral_history`, `folklore`), keep `status="draft"` and `verification_status="source_checked"`, and keep uncalibrated radiocarbon `BP` dates distinct from tree-ring calibrated `cal. BC` dates under P2.

### Validate & Merge Shards

```bash
# Validate a single new shard against full.md physical pages & anchors:
python scripts/merge_entry_shards.py \
  --catalog site/data/catalog.local.json \
  --parsed-root data/private/drive_mirror/parsed \
  --validate-shard data/private/shards/ZQ-Sxxx.entries.jsonl \
  --require-anchors

# Merge all shards + seed entries (auto-normalizes canonical_places & attaches collation_notes):
python scripts/merge_entry_shards.py \
  --catalog site/data/catalog.local.json \
  --parsed-root data/private/drive_mirror/parsed \
  --seed-entries data/private/drive_mirror/research/首批知识条目草稿.json \
  --shards-dir data/private/shards \
  --gazetteer data/private/places_gazetteer.jsonl \
  --require-anchors \
  --output site/data/entries.local.json
```

## Phase 3: Cross-Volume Collation (P1 / P2 / P3) & Rendering

1. Follow `docs/COLLATION_CHECKLIST.md`:
   - **P1**: Multi-source corroborated error -> record `visible_mark_spec`; **never silently modify `parsed/<slug>/full.md`**.
   - **P2**: Single-witness, competing figures, or fact-vs-folklore split -> preserve all `variants` with citations.
   - **P3**: Deduplicate reprints/compilations (e.g., local monograph -> 政协文史集粹) so reprints are never counted as independent corroboration.
   - Unchecked LLM findings MUST stay `verification_status="model_conclusion_unverified"` with `printed_pages=null`; upgrade to `image_verified` only after inspecting rendered original PDF page images. Use `resolution_status="revisit_on_new_ingest"` and extensible `batch:*` / `topic:*` / `vol:*` `revisit_tags` for future batches.
2. **Update affected existing `ZQ-CL-*` items in-place (living checklist)**:
   - Whenever new volumes resolve, narrow, or corroborate an existing checklist item (e.g., area/date/person disambiguation), update that existing `ZQ-CL-*` item in-place (`volumes_involved`, `locus_summary`, `variants`, `proposed_action`, `resolution_status`) in addition to appending new `ZQ-CL-xxx` IDs. Preserve existing `image_verified` statuses and keep `source_reports` within `maxItems: 3` aligned with `model_attribution`.
3. Render companion Markdown deterministically to the canonical unversioned local baseline (`data/private/collation/corpus_collation_checklist.jsonl` and `CORPUS_COLLATION_CHECKLIST.md`; archive any historical dated snapshots under `data/private/collation/archive/`) and validate both files sequentially (never run render and validate concurrently):
   ```bash
   python scripts/render_collation_markdown.py \
     data/private/collation/corpus_collation_checklist.jsonl \
     data/private/collation/CORPUS_COLLATION_CHECKLIST.md \
     --preserve-header-from data/private/collation/CORPUS_COLLATION_CHECKLIST.md

   python scripts/validate_collation_checklist.py \
     data/private/collation/corpus_collation_checklist.jsonl \
     --markdown data/private/collation/CORPUS_COLLATION_CHECKLIST.md
   ```
   - Mirror the updated `.jsonl` and `.md` to `data/private/drive_mirror/research/` as well so no stale local mirror copy lingers.
4. **Re-run `scripts/merge_entry_shards.py`** once the updated canonical checklist lands at `data/private/collation/corpus_collation_checklist.jsonl` (`discover_default_collation_jsonl` picks it up automatically) so `site/data/entries.local.json` links all new high-signal `ZQ-CL-xxx` notes and WGS84 places. Note: `scripts/serve_local_rag.py` supports mtime-based hot-reload and automatically picks up refreshed catalog, entries, collations, and parsed books on the next request without manual restart. If the private curated edition exists, refresh it with `python scripts/prepare_local_reader.py`. Re-index the private original PDFs after source changes as described in `docs/LOCAL_READER.md`. Optionally run `python scripts/curate_canonical_entries.py --discover-clusters` to inspect multi-book topics ready for Tier-2 curation.

## Phase 4: Cloud Alignment Sync & Public Boundary Gates (Mandatory)

1. **Sync private research artifacts back to Google Drive** (`gdrive:AI-Cloud-Hub/research/zhangqiu/`) so local disk and Drive never diverge:
   - Updated `corpus_collation_checklist.jsonl` and `CORPUS_COLLATION_CHECKLIST.md`
   - New/updated `shards/ZQ-S*.entries.jsonl` -> `gdrive:AI-Cloud-Hub/research/zhangqiu/shards/`
   - Updated `CORPUS_INDEX.md`, Phase-2 Chinese digests (`inbox-processed/YYYY-MM/`), and any new collation revisit reports (`*.md`)
   - Verify local image parity across all volumes with `python scripts/batch_gpu_ingest.py audit-images` (0 mismatches, 0 broken links).
2. **Ensure local pre-commit hook & run all four public repository gates before any Git commit/push** (every command must exit 0):
   ```bash
   python scripts/install_git_hooks.py  # once per clone
   python scripts/check_repo_boundary.py
   python scripts/validate_public.py
   python scripts/validate_collation_checklist.py tests/fixtures/collation_checklist_sample.jsonl --require-unverified --forbid-private-ids
   python -m unittest discover -s tests -p "test_*.py" -v
   ```
