---
name: zhangqiu-topic-writing
description: >-
  Evidence-backed writing workflow for AI Zhangqiu articles, village/township
  profiles, historical collation essays, and educational lectures. Use whenever
  the user asks to draft, expand, or revise any Zhangqiu-related article, short
  essay, village/township story, brand/lineage biography, or textbook lecture
  using the local corpus and knowledge cards.
---

# Zhangqiu Topic Material Pack & Evidence-Backed Writing SOP

Use this workflow whenever writing or revising Zhangqiu local-history articles, village profiles, collation essays, or lecture chapters so every draft leverages multi-volume evidence, avoids known OCR/source errors, and stays within lean context budgets.

## Step 1: Assemble a Topic Material Pack First (Do Not Brute-Force `full.md`)

1. Optional discovery — view ranked canonical places (already merged across historical suffixes and aliases) to choose or confirm a topic scope:
   ```bash
   python scripts/build_topic_pack.py --list-places
   ```
2. Build a focused, collation-guarded material pack under `data/private/topic_packs/`:
   ```bash
   python scripts/build_topic_pack.py \
     --topic "<地名/人物/老字号/遗址/主题>" \
     --include-excerpts
   ```
   - Use `--no-cluster` for strict identity aliases only (e.g., `芽庄湖` + `浒山泊` + `芽庄`, or `白云湖` + `白云湖镇` + `白云湖街道`), or keep default mode to also pull thematic cluster entities (e.g., `旧军孟氏` -> `瑞蚨祥`, `谦祥益`, `孟洛川`, `矜恕堂`).
   - Adjust `--max-cards` / `--max-excerpts` as needed for short posts vs. long essays.
3. **If a topic relies on a newly encountered historical alias or sub-village name** not yet in `scripts/entity_aliases.py`, add the verified alias mapping there first (and re-run `merge_entry_shards.py` if local preview search should also reflect it).
4. **Only read targeted primary pages when extra detail is needed**:
   ```bash
   python scripts/merge_entry_shards.py \
     --parsed-root data/private/drive_mirror/parsed \
     --inspect-book ZQ-Sxxx \
     --read-pages "16-17,31"
   ```
   Never dump multi-megabyte raw `full.md` files into conversation context.

## Step 2: Enforce the Four Evidence & Copyright Rules While Drafting

1. **Respect P1 Collation Guardrails (Section 1.1 of the topic pack)**:
   - Never copy an `erroneous_reading` flagged by a `P1` record (such as generational mix-ups, BP/BC slips, reign-year/arithmetic typos, or anthology merge contamination).
   - Use the corroborated `proposed_reading`; for collation-focused essays, briefly explain the error and its multi-source proof.
2. **Preserve P2 Competing Variants & Measurements (Section 1.2)**:
   - When independent books record different dates, figures, or survey endpoints (e.g., official approval date vs. inauguration ceremony, uncalibrated radiocarbon `BP` vs. calibrated `cal. BC`, or differing wall/site lengths), state the differing scope/figures clearly with sources instead of silently averaging or picking one without note.
3. **Avoid P3 Reprint Double-Counting (Section 1.3)**:
   - When an anthology volume reprints an earlier monograph or memoir, cite the earliest mother volume (and note the reprint if helpful) rather than claiming "two independent sources confirm this."
4. **Separate Fact from Folklore & Rewrite Originally**:
   - Entries marked `folklore` MUST be clearly framed with narrative cues (“民间相传”“地方传说”“老辈人口耳相传”), never asserted as archaeological or historical fact.
   - Synthesize facts across multiple cards into fresh, original prose—never copy long verbatim passages from in-copyright modern monographs or local gazetteers.

## Step 3: Output Structure, Storage & Cloud Backup

1. **Include a traceable citation footer**: Append a concise **「参考出处与物理页码核查表」** listing every cited `ZQ-Sxxx《书名》PDF 物理第 N 页` (and relevant `ZQ-CL-xxx` IDs; omit printed page numbers unless scan-verified).
2. **Keep drafts in gitignored private directories**: Save articles/lectures under `docs/private/articles/` or `docs/private/textbook/`. Never commit private drafts or large verbatim source quotes to tracked public directories without explicit clearance.
3. **Back up finished drafts to Google Drive**: Mirror completed drafts to `gdrive:AI-Cloud-Hub/research/zhangqiu/articles/` or `gdrive:AI-Cloud-Hub/research/zhangqiu/textbook/` via `rclone copy` so local disk is not a single point of failure.

## Step 4: Post-Draft Verification

- Confirm every `(ZQ-Sxxx, physical_page)` cited in the draft matches the topic pack or a directly inspected `--read-pages` output—never invent dates, coordinates, or page numbers.
- If `scripts/entity_aliases.py` or other tracked files were updated during drafting, run `python scripts/check_repo_boundary.py` and `python -m unittest discover -s tests -p "test_*.py"`.
