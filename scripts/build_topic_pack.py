#!/usr/bin/env python3
"""Assemble a compact, collation-guarded topic material pack (.md) from local cards, checklist, and parsed pages."""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from entity_aliases import (  # noqa: E402
    CANONICAL_PLACE_ALIASES,
    expand_topic_terms,
    normalize_place_name,
)
from merge_entry_shards import (  # noqa: E402
    discover_default_collation_jsonl,
    load_full_md_pages,
)
from validate_collation_checklist import CANONICAL_BOOK_SLUGS  # noqa: E402

WHITESPACE_RE = re.compile(r"\s+")
DETAILS_BLOCK_RE = re.compile(r"<details\b[^>]*>.*?</details>", re.IGNORECASE | re.DOTALL)
SMALL_TAG_RE = re.compile(r"<small\b[^>]*>.*?</small>", re.IGNORECASE | re.DOTALL)
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\r\n]+)\)")
CAPTION_LINE_RE = re.compile(
    r"^(?:图|圖|照片|插图|彩版|图版|附图|Fig\.?)\s*[\d一二三四五六七八九十零〇]+.*$",
    re.IGNORECASE,
)


def _clean_page_text_for_excerpt(raw_page: str) -> str:
    cleaned = DETAILS_BLOCK_RE.sub(" ", raw_page)
    cleaned = SMALL_TAG_RE.sub(" ", cleaned)
    cleaned = MD_IMAGE_RE.sub(" ", cleaned)
    return WHITESPACE_RE.sub(" ", cleaned).strip()


def _extract_page_figures(raw_page: str) -> list[tuple[str, str]]:
    """Extract (images/<file>, caption) pairs from one parsed full.md page."""
    without_details = DETAILS_BLOCK_RE.sub("\n", raw_page)
    lines = without_details.splitlines()
    figures: list[tuple[str, str]] = []
    for idx, line in enumerate(lines):
        m = MD_IMAGE_RE.search(line)
        if not m:
            continue
        alt = m.group(1).strip()
        img_rel = m.group(2).strip()
        if not img_rel.startswith("images/"):
            continue
        caption = ""
        for nxt in lines[idx + 1 :]:
            cand = nxt.strip()
            if not cand:
                continue
            if MD_IMAGE_RE.search(cand) or cand.startswith("#"):
                break
            if CAPTION_LINE_RE.match(cand) or (len(cand) <= 80 and not cand.startswith("<")):
                caption = cand
            break
        figures.append((img_rel, caption or alt))
    return figures


def _resolve_figure_path(img_file: Path, output_dir: Path | None) -> str:
    if output_dir is not None:
        try:
            rel = os.path.relpath(img_file.resolve(), start=output_dir.resolve())
            return rel.replace("\\", "/")
        except ValueError:
            return img_file.resolve().as_uri()
    return img_file.as_posix()


def _slugify_filename(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "-", text.strip())
    return cleaned[:60].strip("-") or "topic"


def _entry_sort_key(entry: dict[str, Any]) -> tuple[int, int, str]:
    sy = entry.get("start_year")
    if isinstance(sy, int) and not isinstance(sy, bool):
        return (0, sy, entry.get("entry_id", ""))
    return (1, 99999, entry.get("entry_id", ""))


def score_entry_for_topic(
    entry: dict[str, Any],
    strict_terms: list[str],
    cluster_terms: list[str],
) -> int:
    """Return relevance score (>0 means matched; strict identity hits outrank cluster context hits)."""
    title = str(entry.get("title") or "")
    places = [str(p).strip() for p in (entry.get("place_names") or []) if str(p).strip()] + [
        str(p).strip() for p in (entry.get("canonical_places") or []) if str(p).strip()
    ]
    places_set = set(places)
    summary = str(entry.get("summary") or "")
    body = str(entry.get("body") or "")
    tags = " ".join(str(t) for t in (entry.get("tags") or []))
    place_blob = " ".join(places)

    score = 0
    for term in strict_terms:
        if term in places_set:
            score += 14
        elif len(term) >= 3 and term in place_blob:
            score += 8
        if term in title:
            score += 10
        if term in summary or term in tags:
            if (
                len(term) == 2
                and term == "龙山"
                and "龙山文化" in summary
                and "龙山" not in places_set
                and "龙山镇" not in places_set
            ):
                score += 2
            else:
                score += 5
        elif len(term) >= 3 and term in body:
            score += 3

    if score == 0 and cluster_terms:
        for term in cluster_terms:
            if term in places_set or term in title:
                score += 4
            elif len(term) >= 3 and (term in summary or term in body):
                score += 2
            elif len(term) == 2 and term in summary:
                score += 2

    return score


def select_relevant_collations(
    collation_items: list[dict[str, Any]],
    matched_entries: list[dict[str, Any]],
    all_terms: list[str],
) -> list[dict[str, Any]]:
    page_linked_ids: set[str] = set()
    for entry in matched_entries:
        for note in entry.get("collation_notes") or []:
            if isinstance(note, dict) and note.get("id") and note.get("match_basis") == "page":
                page_linked_ids.add(str(note["id"]))

    query_tokens = [t for t in all_terms if len(t) >= 2 and t not in {"章丘", "章丘县", "章丘市", "章丘区"}]
    if not query_tokens:
        query_tokens = [t for t in all_terms if len(t) >= 2]

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in collation_items:
        cid = item.get("id")
        if not isinstance(cid, str) or cid in seen:
            continue
        if item.get("item_type") == "index_or_seed_audit":
            continue

        vm = item.get("visible_mark_spec") if isinstance(item.get("visible_mark_spec"), dict) else {}
        haystack = " ".join(
            [
                str(item.get("topic") or ""),
                " ".join(str(e) for e in (item.get("entities") or [])),
                " ".join(str(v.get("label") or "") for v in (item.get("variants") or []) if isinstance(v, dict)),
                str(vm.get("erroneous_reading") or ""),
                str(vm.get("proposed_reading") or ""),
            ]
        )
        term_hit = any(t in haystack for t in query_tokens)
        if term_hit or (cid in page_linked_ids and not query_tokens):
            seen.add(cid)
            selected.append(item)

    p_order = {"P1": 0, "P2": 1, "P3": 2}
    selected.sort(key=lambda it: (p_order.get(it.get("principle"), 9), it.get("id", "")))
    return selected


def build_topic_pack_markdown(
    *,
    topic: str,
    catalog: dict[str, Any],
    entries: list[dict[str, Any]],
    collation_items: list[dict[str, Any]],
    include_cluster: bool = True,
    max_cards: int = 60,
    parsed_root: Path | None = None,
    include_excerpts: bool = False,
    max_excerpts: int = 12,
    max_figures: int = 12,
    output_dir: Path | None = None,
) -> tuple[str, dict[str, Any]]:
    strict_terms = expand_topic_terms(topic, include_thematic_cluster=False)
    all_terms = expand_topic_terms(topic, include_thematic_cluster=include_cluster)
    cluster_only = [t for t in all_terms if t not in strict_terms]

    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in entries:
        sc = score_entry_for_topic(entry, strict_terms, cluster_only)
        if sc > 0:
            scored.append((sc, entry))
    scored.sort(key=lambda pair: (-pair[0], *_entry_sort_key(pair[1])))
    matched_entries = [e for _, e in scored[:max_cards]]

    relevant_cl = select_relevant_collations(collation_items, matched_entries, all_terms)

    source_titles = {
        s["source_id"]: s.get("title") or s["source_id"]
        for s in catalog.get("sources", [])
        if isinstance(s, dict) and s.get("source_id")
    }
    cited_books = sorted(
        {
            c.get("source_id")
            for e in matched_entries
            for c in (e.get("citations") or [])
            if isinstance(c, dict) and c.get("source_id")
        }
    )
    by_rtype = Counter(e.get("record_type") or "historical_record" for e in matched_entries)

    now_str = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    lines: list[str] = [
        f"# 「{topic}」写作选题素材包（Topic Material Pack）",
        "",
        f"- **生成时间**：`{now_str}`",
        f"- **严格同义词展开**：{', '.join(f'`{t}`' for t in strict_terms)}",
    ]
    if cluster_only:
        lines.append(f"- **主题关联词展开**：{', '.join(f'`{t}`' for t in cluster_only)}")
    lines.extend(
        [
            f"- **命中知识卡**：共 **{len(matched_entries)}** 条（匹配总池 {len(scored)} 条；史料记载 `{by_rtype.get('historical_record', 0)}`、口述回忆 `{by_rtype.get('oral_history', 0)}`、民间传说 `{by_rtype.get('folklore', 0)}`）",
            f"- **涉及来源文献**：共 **{len(cited_books)}** 部（{', '.join(f'`{b}`' for b in cited_books) if cited_books else '无'}）",
            f"- **关联跨卷校勘提示**：共 **{len(relevant_cl)}** 条",
            "",
            "> **写作使用约定**：请仅依据下方核验过物理页码的卡片与原文切片组织叙述；遇到 `P1` 讹误条目须采用订正值（勿抄原书/OCR 错字），遇到 `P2` 分歧须并存交代不同口径，遇到 `folklore`（民间传说）须使用“相传”“民间流传”等提示词与信史分开。",
            "",
            "---",
            "",
            "## 一、跨卷校勘与写作避坑护栏（Collation Guardrails）",
            "",
        ]
    )

    if not relevant_cl:
        lines.extend(["当前选题未命中已知的跨卷异文或排印讹误记录。", ""])
    else:
        for p_code, heading in (
            ("P1", "1.1 P1 纠错留痕（必避讹误）"),
            ("P2", "1.2 P2 歧说与不同统计口径并存"),
            ("P3", "1.3 P3 同源母本去重与跨卷线索"),
        ):
            group = [it for it in relevant_cl if it.get("principle") == p_code]
            if not group:
                continue
            lines.extend([f"### {heading}（{len(group)} 条）", ""])
            for it in group:
                vols = ", ".join(f"`{v}`" for v in (it.get("volumes_involved") or []))
                lines.append(f"- **`{it['id']}` {it['topic']}**（涉卷：{vols}｜状态：`{it['resolution_status']}`）")
                vm = it.get("visible_mark_spec")
                if isinstance(vm, dict):
                    lines.append(
                        f"  - **纠错对照**：误读 `{vm.get('erroneous_reading')}` → 订正 **`{vm.get('proposed_reading')}`**（位置：`{vm.get('target_source_id')}` {vm.get('target_locus')}）"
                    )
                for var in (it.get("variants") or [])[:4]:
                    lines.append(f"  - [{var.get('record_layer')}] **{var.get('label')}**：{var.get('summary')}")
            lines.append("")

    lines.extend(["---", "", "## 二、分层知识卡片汇编（Chronological Cards）", ""])

    sections = [
        ("2.1 史料记载（`historical_record`）", [e for e in matched_entries if e.get("record_type") == "historical_record"]),
        ("2.2 口述回忆（`oral_history`）", [e for e in matched_entries if e.get("record_type") == "oral_history"]),
        ("2.3 民间传说与风物掌故（`folklore` · 非信史）", [e for e in matched_entries if e.get("record_type") == "folklore"]),
    ]

    for sec_title, group in sections:
        if not group:
            continue
        group_sorted = sorted(group, key=_entry_sort_key)
        lines.extend([f"### {sec_title}（{len(group_sorted)} 条）", ""])
        for idx, entry in enumerate(group_sorted, 1):
            places_str = "、".join(entry.get("place_names") or [])
            cits_str = "；".join(
                f"`{c.get('source_id')}`《{source_titles.get(c.get('source_id', ''), c.get('source_id', ''))}》p.{c.get('physical_page')}"
                + (f"（{c.get('section')}）" if c.get("section") else "")
                for c in (entry.get("citations") or [])
                if isinstance(c, dict)
            )
            lines.extend(
                [
                    f"#### {idx}. {entry.get('title')}（`{entry.get('entry_id')}`）",
                    f"- **时间**：{entry.get('time_label') or '年代待考'} ｜ **类型**：{entry.get('type')} ｜ **地点**：{places_str}",
                    f"- **出处**：{cits_str}",
                    f"- **内容**：{entry.get('body') or entry.get('summary')}",
                ]
            )
            if entry.get("collation_notes"):
                cl_tags = "；".join(
                    f"`{n['id']}`({n['principle']}) {n.get('warning') or n['topic']}"
                    for n in entry["collation_notes"]
                )
                lines.append(f"- **校勘提示**：{cl_tags}")
            if entry.get("uncertainties"):
                lines.append(f"- **待核说明**：{'；'.join(entry['uncertainties'])}")
            lines.append("")

    excerpts_included = 0
    figures_included = 0
    if include_excerpts and parsed_root is not None and parsed_root.is_dir():
        pages_cache: dict[str, dict[int, str]] = {}
        seen_pages: set[tuple[str, int]] = set()
        excerpt_blocks: list[str] = []

        strict_fig_terms = [t for t in strict_terms if len(t) >= 2 and t not in {"章丘", "章丘县", "章丘市", "章丘区"}]
        cluster_fig_terms = [t for t in cluster_only if len(t) >= 2 and t not in {"章丘", "章丘县", "章丘市", "章丘区"}]
        matched_figures: list[tuple[int, str, int, str, str, str]] = []
        seen_figs: set[tuple[str, str]] = set()

        for entry in matched_entries:
            for cit in entry.get("citations") or []:
                sid = cit.get("source_id")
                pg = cit.get("physical_page")
                if not isinstance(sid, str) or not isinstance(pg, int) or (sid, pg) in seen_pages:
                    continue
                slug = CANONICAL_BOOK_SLUGS.get(sid)
                if not slug:
                    continue
                if sid not in pages_cache:
                    md_path = parsed_root / slug / "full.md"
                    pages_cache[sid] = load_full_md_pages(md_path) if md_path.is_file() else {}
                raw_page = pages_cache[sid].get(pg, "").strip()
                if not raw_page:
                    continue
                seen_pages.add((sid, pg))

                for img_rel, caption in _extract_page_figures(raw_page):
                    fig_key = (slug, img_rel)
                    if fig_key in seen_figs or not caption:
                        continue
                    fig_score = 0
                    if any(t in caption for t in strict_fig_terms):
                        fig_score = 10
                    elif any(t in caption for t in cluster_fig_terms):
                        fig_score = 4
                    if fig_score <= 0:
                        continue
                    img_abs = parsed_root / slug / img_rel
                    if not img_abs.is_file():
                        continue
                    seen_figs.add(fig_key)
                    matched_figures.append(
                        (fig_score, sid, pg, caption, _resolve_figure_path(img_abs, output_dir), img_rel)
                    )

                if excerpts_included < max_excerpts:
                    compact = _clean_page_text_for_excerpt(raw_page)
                    if compact:
                        excerpts_included += 1
                        snippet = compact[:420] + ("…" if len(compact) > 420 else "")
                        excerpt_blocks.extend(
                            [
                                f"- **`{sid}`《{source_titles.get(sid, sid)}》物理第 {pg} 页**（关联条目：`{entry.get('entry_id')}`）：",
                                f"  > {snippet}",
                                "",
                            ]
                        )

        matched_figures.sort(key=lambda item: (-item[0], item[1], item[2], item[5]))
        selected_figures = matched_figures[: max(0, max_figures)]
        figures_included = len(selected_figures)

        lines.extend(["---", "", "## 三、重点原书图版与物理页原文切片（Source Figures & Excerpts）", ""])
        if selected_figures:
            lines.extend([f"### 3.1 关联原书图版预览（共 {figures_included} 幅）", ""])
            for _, sid, pg, caption, resolved_path, _ in selected_figures:
                safe_alt = caption.replace("[", "（").replace("]", "）")
                lines.extend(
                    [
                        f"- **`{sid}`《{source_titles.get(sid, sid)}》物理第 {pg} 页** — {caption}",
                        "",
                        f"  ![{safe_alt}]({resolved_path})",
                        "",
                    ]
                )
        if excerpt_blocks:
            lines.extend(["### 3.2 重点原书物理页原文切片（Primary Page Excerpts）", ""])
            lines.extend(excerpt_blocks)

    stats = {
        "topic": topic,
        "strict_terms": strict_terms,
        "cluster_terms": cluster_only,
        "total_matched_pool": len(scored),
        "cards_included": len(matched_entries),
        "collations_included": len(relevant_cl),
        "books_covered": len(cited_books),
        "figures_included": figures_included,
        "excerpts_included": excerpts_included,
    }
    return "\n".join(lines).rstrip() + "\n", stats


def print_canonical_place_summary(entries: list[dict[str, Any]], top_n: int = 40) -> None:
    canon_counts: Counter[str] = Counter()
    raw_variants_by_canon: dict[str, Counter[str]] = {}
    for entry in entries:
        seen_in_entry: set[str] = set()
        for raw in entry.get("place_names") or []:
            if not isinstance(raw, str) or not raw.strip():
                continue
            canon = normalize_place_name(raw)
            raw_variants_by_canon.setdefault(canon, Counter())[raw.strip()] += 1
            if canon not in seen_in_entry:
                seen_in_entry.add(canon)
                canon_counts[canon] += 1

    print(f"Top {top_n} canonical places across {len(entries)} entries:")
    for canon, cnt in canon_counts.most_common(top_n):
        variants = ", ".join(f"{k}({v})" for k, v in raw_variants_by_canon[canon].most_common(5))
        known_aliases = len(CANONICAL_PLACE_ALIASES.get(canon, ()))
        alias_tag = f" [alias-table={known_aliases}]" if known_aliases else ""
        print(f"  {canon}: {cnt} entries <- {variants}{alias_tag}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default=None, help="Topic, place, person, or shop brand to assemble")
    parser.add_argument(
        "--list-places",
        action="store_true",
        help="List ranked canonical places and merged raw variants across entries.local.json",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=ROOT / "site" / "data" / "catalog.local.json",
    )
    parser.add_argument(
        "--entries",
        type=Path,
        default=ROOT / "site" / "data" / "entries.local.json",
    )
    parser.add_argument(
        "--collation-jsonl",
        type=Path,
        default=None,
        help="Optional corpus_collation_checklist.jsonl (auto-detected if omitted)",
    )
    parser.add_argument(
        "--parsed-root",
        type=Path,
        default=ROOT / "data" / "private" / "drive_mirror" / "parsed",
    )
    parser.add_argument("--no-cluster", action="store_true", help="Disable thematic cluster term expansion")
    parser.add_argument("--include-excerpts", action="store_true", help="Append bounded full.md page excerpts")
    parser.add_argument("--max-cards", type=int, default=60)
    parser.add_argument("--max-excerpts", type=int, default=12)
    parser.add_argument(
        "--output",
        default=None,
        help="Output Markdown path (pass '-' for stdout; default: data/private/topic_packs/<topic>.md)",
    )
    args = parser.parse_args(argv)

    if not args.entries.is_file():
        print(f"ERROR: Entries file not found: {args.entries}", file=sys.stderr)
        return 1
    entries_payload = json.loads(args.entries.read_text(encoding="utf-8"))
    entries = entries_payload.get("entries", [])

    if args.list_places:
        print_canonical_place_summary(entries)
        return 0

    if not args.topic or not args.topic.strip():
        parser.error("pass --topic <name> or --list-places")

    catalog = (
        json.loads(args.catalog.read_text(encoding="utf-8"))
        if args.catalog.is_file()
        else {"sources": []}
    )
    collation_path = args.collation_jsonl or discover_default_collation_jsonl(ROOT)
    collation_items: list[dict[str, Any]] = []
    if collation_path and collation_path.is_file():
        collation_items = [
            json.loads(ln)
            for ln in collation_path.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]

    out_path: Path | None = None
    if args.output != "-":
        out_path = (
            Path(args.output)
            if args.output
            else ROOT / "data" / "private" / "topic_packs" / f"{_slugify_filename(args.topic)}.md"
        )

    md_text, stats = build_topic_pack_markdown(
        topic=args.topic.strip(),
        catalog=catalog,
        entries=entries,
        collation_items=collation_items,
        include_cluster=not args.no_cluster,
        max_cards=args.max_cards,
        parsed_root=args.parsed_root if args.include_excerpts else None,
        include_excerpts=args.include_excerpts,
        max_excerpts=args.max_excerpts,
        output_dir=out_path.parent if out_path is not None else None,
    )

    if out_path is None:
        print(md_text)
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md_text, encoding="utf-8")
    print(
        f"Assembled topic pack '{stats['topic']}': {stats['cards_included']}/{stats['total_matched_pool']} cards "
        f"across {stats['books_covered']} books, {stats['collations_included']} collation guardrails, "
        f"{stats['figures_included']} source figures, {stats['excerpts_included']} page excerpts -> {out_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
