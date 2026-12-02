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

## Phase 1: Register Volumes & Sync Local Catalog

1. **Register new volumes in the single source of truth**:
   - Register every new `(ZQ-Sxxx, <nn>-<book-slug>)` once in `BOOK_CATALOG_SPECS` inside `scripts/catalog_specs.py` (populate `publication_year` only when explicitly attested on copyright page/title; otherwise `None`). Both `scripts/sync_mineru_to_local.py` and `scripts/validate_collation_checklist.py` import `catalog_specs.py` automatically.
   - Update `docs/DATA_PIPELINE.md` and `docs/PROJECT_CONTEXT.md` volume mapping and totals.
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
  --require-anchors \
  --output site/data/entries.local.json
```

## Phase 3: Cross-Volume Collation (P1 / P2 / P3) & Rendering

1. Follow `docs/COLLATION_CHECKLIST.md`:
   - **P1**: Multi-source corroborated error -> record `visible_mark_spec`; **never silently modify `parsed/<slug>/full.md`**.
   - **P2**: Single-witness, competing figures, or fact-vs-folklore split -> preserve all `variants` with citations.
   - **P3**: Deduplicate reprints/compilations (e.g., local monograph -> 政协文史集粹) so reprints are never counted as independent corroboration.
   - Unchecked LLM findings MUST stay `verification_status="model_conclusion_unverified"` with `printed_pages=null`; upgrade to `image_verified` only after inspecting rendered original PDF page images. Use `resolution_status="revisit_on_new_ingest"` and extensible `batch:*` / `topic:*` / `vol:*` `revisit_tags` for future batches.
2. Render companion Markdown deterministically to the canonical unversioned local baseline (`data/private/collation/corpus_collation_checklist.jsonl` and `CORPUS_COLLATION_CHECKLIST.md`; archive any historical dated snapshots under `data/private/collation/archive/`) and validate both files:
   ```bash
   python scripts/render_collation_markdown.py \
     data/private/collation/corpus_collation_checklist.jsonl \
     data/private/collation/CORPUS_COLLATION_CHECKLIST.md \
     --preserve-header-from data/private/collation/CORPUS_COLLATION_CHECKLIST.md

   python scripts/validate_collation_checklist.py \
     data/private/collation/corpus_collation_checklist.jsonl \
     --markdown data/private/collation/CORPUS_COLLATION_CHECKLIST.md
   ```
3. **Re-run `scripts/merge_entry_shards.py`** once the updated canonical checklist lands at `data/private/collation/corpus_collation_checklist.jsonl` (`discover_default_collation_jsonl` picks it up automatically) so `site/data/entries.local.json` links all new high-signal `ZQ-CL-xxx` notes. Optionally run `python scripts/curate_canonical_entries.py --discover-clusters` to inspect multi-book topics ready for Tier-2 curation.

## Phase 4: Cloud Alignment Sync & Public Boundary Gates (Mandatory)

1. **Sync private research artifacts back to Google Drive** (`gdrive:AI-Cloud-Hub/research/zhangqiu/`) so local disk and Drive never diverge:
   - Updated `corpus_collation_checklist.jsonl` and `CORPUS_COLLATION_CHECKLIST.md`
   - New/updated `shards/ZQ-S*.entries.jsonl` -> `gdrive:AI-Cloud-Hub/research/zhangqiu/shards/`
   - Updated `CORPUS_INDEX.md` and any new collation revisit reports (`*.md`)
2. **Ensure local pre-commit hook & run all four public repository gates before any Git commit/push** (every command must exit 0):
   ```bash
   python scripts/install_git_hooks.py  # once per clone
   python scripts/check_repo_boundary.py
   python scripts/validate_public.py
   python scripts/validate_collation_checklist.py tests/fixtures/collation_checklist_sample.jsonl --require-unverified --forbid-private-ids
   python -m unittest discover -s tests -p "test_*.py" -v
   ```
