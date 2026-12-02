#!/usr/bin/env python3
"""Deterministically render CORPUS_COLLATION_CHECKLIST.md from corpus_collation_checklist.jsonl."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from validate_collation_checklist import (  # noqa: E402
    compute_summary_stats,
    validate_checklist_files,
)

ITEM_TYPE_LABELS = {
    "variant_conflict": "异文与冲突组 (`variant_conflict`)",
    "index_or_seed_audit": "总索引与种子审计 (`index_or_seed_audit`)",
    "cross_book_link": "跨册内在联系与同源规则 (`cross_book_link`)",
}
PRINCIPLE_LABELS = {
    "P1": "`P1`（多源互证纠错留痕）",
    "P2": "`P2`（单证与歧说并存保留出处）",
    "P3": "`P3`（长期清单、同源去重与跨册关联）",
}
ERROR_CLASS_LABELS = {
    "ocr_or_refine": "`ocr_or_refine`（OCR 识别或精编/索引归并失真）",
    "source_typo": "`source_typo`（原书排印、算术或历算笔误）",
    "variant_account": "`variant_account`（史料、测绘统计、阶段或正史/传说分歧）",
    "undetermined": "`undetermined`（待外部一手书证或扫描页定性）",
    "complementary_link": "`complementary_link`（跨册互补链与同源结构关系）",
}
VERIFICATION_LABELS = {
    "image_verified": "`image_verified`（已完成原书 PDF 扫描影像像素级核验与印刷页码登记）",
    "externally_corroborated": "`externally_corroborated`（已结合原书影像及外部一手文献双重坐实）",
    "text_verified_pending_image": "`text_verified_pending_image`（已完成 `full.md` 跨册全文回访，待查书影）",
    "model_conclusion_unverified": "`model_conclusion_unverified`（模型检索归并结论，尚未核对原书影像）",
}
RESOLUTION_LABELS = {
    "resolved_with_visible_mark": "`resolved_with_visible_mark`（P1 留痕订正定案）",
    "resolved_variants_preserved": "`resolved_variants_preserved`（P2 异说/阶段口径并存定案）",
    "pending_image_check": "`pending_image_check`（待调阅原书扫描页核对）",
    "revisit_with_s020_s029": "`revisit_with_s020_s029`（随后续批次文献定向回访）",
    "revisit_on_new_ingest": "`revisit_on_new_ingest`（随新批次文献入库定向回访）",
    "open": "`open`（开放待考或长期跟踪规则）",
}


def _esc_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\r", "").replace("\n", " ").strip()


def _format_report_refs(source_reports: list[dict[str, Any]]) -> str:
    label_map = {"codex": "Codex", "agy": "agy", "human": "Human"}
    parts: list[str] = []
    for sr in source_reports:
        agent_label = label_map.get(sr["agent"], sr["agent"])
        ids = ",".join(sr.get("report_item_ids", []))
        parts.append(f"{agent_label}:`{ids}`")
    return " + ".join(parts)


def _format_volumes_short(volumes: list[str], max_show: int = 6) -> str:
    if len(volumes) <= max_show:
        return ", ".join(f"`{v}`" for v in volumes)
    shown = ", ".join(f"`{v}`" for v in volumes[:max_show])
    return f"{shown} 等{len(volumes)}册"


def _extract_data_plane_section(existing_md: str) -> str | None:
    match = re.search(
        r"(## 一、数据平面文件定位与元数据\s*\n.*?\n)(?=\n---\s*\n\s*## 二、)",
        existing_md,
        flags=re.DOTALL,
    )
    return match.group(1).strip() if match else None


def render_markdown(
    items: list[dict[str, Any]],
    *,
    data_plane_section: str | None = None,
) -> str:
    stats = compute_summary_stats(items)
    summary_json = json.dumps(stats, ensure_ascii=False, sort_keys=True)

    all_vols = sorted(
        {
            v
            for it in items
            for v in it.get("volumes_involved", [])
            if isinstance(v, str) and v.startswith("ZQ-S")
        }
    )
    vol_span = f"`{all_vols[0]}`–`{all_vols[-1]}`（共 {len(all_vols)} 册涉事语料）" if all_vols else "示例语料"

    ver_counts = stats["verification_status"]
    ver_summary = "、".join(
        f"**{ver_counts.get(k, 0)}** 条 `{k}`"
        for k in (
            "image_verified",
            "externally_corroborated",
            "text_verified_pending_image",
            "model_conclusion_unverified",
        )
        if ver_counts.get(k, 0) > 0 or k == "model_conclusion_unverified"
    )

    lines: list[str] = [
        "# 章丘语料长期校勘与跨册关联清单（CORPUS_COLLATION_CHECKLIST）",
        "",
        f"<!-- CHECKLIST_SUMMARY_JSON: {summary_json} -->",
        "",
        "> [!IMPORTANT]",
        "> **来源与核验状态声明（Provenance & Verification Status Banner）**",
        f"> 1. 本清单现共 **{stats['total_items']}** 条记录（覆盖 {vol_span}），按核验深度分层：{ver_summary}。",
        "> 2. 凡未完成原书扫描页核对的记录一律保持 `model_conclusion_unverified` 显式标记；所有修订均由 JSONL 主表确定性渲染生成。",
        "> 3. **底本硬护栏**：严禁静默修改任何 `datasets/zhangqiu/parsed/<slug>/full.md` 原始解析文件；衍生层纠错须按 `P1` 保留显式校勘记，孤证与歧说按 `P2` 并存保留出处，跨册同源与待考线索按 `P3` 动态回访。",
        "",
        "---",
        "",
    ]

    if data_plane_section:
        lines.extend([data_plane_section, "", "---", ""])
    else:
        lines.extend(
            [
                "## 一、数据平面与校验约定",
                "",
                "- **主数据文件**：`AI-Cloud-Hub/research/zhangqiu/corpus_collation_checklist.jsonl`（UTF-8 严格 JSONL）",
                "- **配套总览文件**：`AI-Cloud-Hub/research/zhangqiu/CORPUS_COLLATION_CHECKLIST.md`（由 `scripts/render_collation_markdown.py` 确定性生成）",
                "- **一致性校验**：`python scripts/validate_collation_checklist.py <jsonl> --markdown <md>`",
                "",
                "---",
                "",
            ]
        )

    lines.extend(
        [
            "## 二、三项核心校勘原则与 Schema 映射",
            "",
            "1. **`P1` 多源互证纠错留痕（Corroborated Correction with Visible Mark）**：多源独立文献（排除同源重收后）或历算/上下文铁证坐实单处讹误时，在衍生知识层订正并强制附带 `visible_mark_spec`（保留原误读、拟订正值、目标卷页、互证依据与错因层级），绝不静默覆盖。",
            "2. **`P2` 单证与歧说并存保留出处（Preserve Single-Witness & Competing Variants）**：孤证、不同史料/测绘/阶段口径分歧，或正史（`historical_record`）与民间传说（`folklore`）分轨时，完整并列保留各方 `variants` 与物理页码出处。",
            "3. **`P3` 长期动态清单与新卷回访（Long-Lived Living Checklist）**：维护永久稳定编号 `ZQ-CL-xxx`、跨册同源母本派生关系网及 `revisit_tags` / `revisit_triggers`，随新书目入库定向回访更新。",
            "",
            "---",
            "",
            "## 三、归并统计面板（Rendered from JSONL）",
            "",
            "### 3.1 按条目类型 × 模型归属交叉统计",
            "",
            "| 条目类型 (`item_type`) | 双报告重叠归并 (`both`) | 仅 Codex (`codex_only`) | 仅 agy (`agy_only`) | 合计 | 涉及 Codex 小计 | 涉及 agy 小计 |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )

    for itype in ("variant_conflict", "index_or_seed_audit", "cross_book_link"):
        sub = [it for it in items if it["item_type"] == itype]
        b_cnt = sum(1 for it in sub if it["model_attribution"] == "both")
        c_cnt = sum(1 for it in sub if it["model_attribution"] == "codex_only")
        a_cnt = sum(1 for it in sub if it["model_attribution"] == "agy_only")
        codex_sub = sum(
            1 for it in sub if any(sr.get("agent") == "codex" for sr in it.get("source_reports", []))
        )
        agy_sub = sum(
            1 for it in sub if any(sr.get("agent") == "agy" for sr in it.get("source_reports", []))
        )
        tot = len(sub)
        lines.append(
            f"| **{ITEM_TYPE_LABELS[itype]}** | {b_cnt} | {c_cnt} | {a_cnt} | **{tot}** | {codex_sub} | {agy_sub} |"
        )

    lines.append(
        f"| **总计 (`total_items`)** | **{stats['model_attribution'].get('both', 0)}** | "
        f"**{stats['model_attribution'].get('codex_only', 0)}** | "
        f"**{stats['model_attribution'].get('agy_only', 0)}** | "
        f"**{stats['total_items']}** | "
        f"**{stats['codex_total']}** | "
        f"**{stats['agy_total']}** |"
    )

    lines.extend(
        [
            "",
            "### 3.2 按主控原则、错因分类、核验与处置状态统计",
            "",
            "| 统计维度 | 枚举值 | 条目数 |",
            "| :--- | :--- | :---: |",
        ]
    )
    for p_key, p_lbl in PRINCIPLE_LABELS.items():
        lines.append(f"| **主控原则 (`principle`)** | {p_lbl} | {stats['principle'].get(p_key, 0)} |")
    for e_key, e_lbl in ERROR_CLASS_LABELS.items():
        lines.append(f"| **错因分类 (`error_classification`)** | {e_lbl} | {stats['error_classification'].get(e_key, 0)} |")
    for v_key, v_lbl in VERIFICATION_LABELS.items():
        if stats["verification_status"].get(v_key, 0) > 0 or v_key in ("image_verified", "model_conclusion_unverified"):
            lines.append(f"| **核验状态 (`verification_status`)** | {v_lbl} | {stats['verification_status'].get(v_key, 0)} |")
    for r_key, r_lbl in RESOLUTION_LABELS.items():
        if stats["resolution_status"].get(r_key, 0) > 0:
            lines.append(f"| **处置状态 (`resolution_status`)** | {r_lbl} | {stats['resolution_status'].get(r_key, 0)} |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 四、分项总览表（与 JSONL 逐条严格对应）",
            "",
        ]
    )

    sections = [
        ("4.1 跨册异文与冲突组（`variant_conflict`）", [it for it in items if it["item_type"] == "variant_conflict"]),
        ("4.2 二级索引与种子草稿审计（`index_or_seed_audit`）", [it for it in items if it["item_type"] == "index_or_seed_audit"]),
        ("4.3 跨册内在联系与同源去重规则（`cross_book_link`）", [it for it in items if it["item_type"] == "cross_book_link"]),
    ]
    for heading, group in sections:
        if not group:
            continue
        lines.extend(
            [
                f"### {heading}（共 {len(group)} 条）",
                "",
                "| ID | 原则 | 错因/类型 | 模型归属 | 涉及卷次 | 主题摘要 | 核验状态 | 处置状态 |",
                "| :--- | :---: | :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for it in group:
            lines.append(
                f"| `{it['id']}` | `{it['principle']}` | `{it['error_classification']}` | "
                f"{_esc_cell(_format_report_refs(it['source_reports']))} | "
                f"{_esc_cell(_format_volumes_short(it['volumes_involved']))} | "
                f"{_esc_cell(it['topic'])} | `{it['verification_status']}` | `{it['resolution_status']}` |"
            )
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## 五、逐条校勘与关联详录（Full Reconciled Ledger）",
            "",
        ]
    )

    for it in items:
        app_p = ", ".join(f"`{p}`" for p in it["applicable_principles"])
        vols = ", ".join(f"`{v}`" for v in it["volumes_involved"])
        ents = "、".join(f"`{e}`" for e in it["entities"])
        r_tags = ", ".join(f"`{t}`" for t in it["revisit_tags"])
        lines.extend(
            [
                f"#### `{it['id']}` {it['topic']}",
                f"- **条目类型**：`{it['item_type']}` ｜ **主控原则**：`{it['principle']}`（适用：{app_p}） ｜ **维度**：`{it['dimension']}`",
                f"- **错因分类**：`{it['error_classification']}` ｜ **核验状态**：`{it['verification_status']}` ｜ **处置状态**：`{it['resolution_status']}`（动作：`{it['disposition']}`）",
                f"- **模型归属**：`{it['model_attribution']}`（{_format_report_refs(it['source_reports'])}） ｜ **涉及卷次**：{vols}",
                f"- **核心实体**：{ents}",
                f"- **出处汇总**：{it['locus_summary']}",
                "- **来源报告结论对照**：",
            ]
        )
        for sr in it["source_reports"]:
            ids = ", ".join(sr["report_item_ids"])
            prio = f" [优先级 {sr['priority_hint']}]" if sr.get("priority_hint") else ""
            lines.append(
                f"  - `{sr['agent']}` (`{sr['model']}`, `{ids}`, `{sr['evidence_basis']}`){prio}：{sr['claim_note']}"
            )
        lines.append("- **异文／关联节点与出处**：")
        for idx, var in enumerate(it["variants"], 1):
            cit_parts: list[str] = []
            for cit in var["citations"]:
                slug_part = f" (`{cit['book_slug']}`)" if cit.get("book_slug") else ""
                pg_part = f" p.{cit['physical_pages']}" if cit.get("physical_pages") else ""
                prt_part = f"（印p.{cit['printed_pages']}）" if cit.get("printed_pages") else ""
                cit_parts.append(
                    f"`{cit['source_id']}`{slug_part}{pg_part}{prt_part} [{cit['locator']}; `{cit['source_layer']}`]"
                )
            lines.append(
                f"  {idx}. **{var['label']}**（`{var['record_layer']}`）：{var['summary']} —— 出处：{'；'.join(cit_parts)}"
            )
        vm = it.get("visible_mark_spec")
        if isinstance(vm, dict):
            corr = ", ".join(f"`{c}`" for c in vm["corroborating_sources"])
            lines.extend(
                [
                    "- **P1 留痕校勘记（衍生层按规留痕，不改动 `parsed/<slug>/full.md` 底本）**：",
                    f"  - 原文误读：`{vm['erroneous_reading']}` → 订正／拟订正：`{vm['proposed_reading']}`",
                    f"  - 目标位置：`{vm['target_source_id']}`（{vm['target_locus']}） ｜ 错因层假设：`{vm['error_layer_hypothesis']}`",
                    f"  - 互证来源：{corr} —— {vm['corroborating_basis']}",
                ]
            )
        lines.extend(
            [
                f"- **处置与校勘方案**：{it['proposed_action']}",
                f"- **回访触发标签**：{r_tags}",
                "- **具体回访条件**：" + "；".join(it["revisit_triggers"]),
                "",
            ]
        )

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path, help="Input corpus_collation_checklist.jsonl path")
    parser.add_argument("output_md", type=Path, help="Output CORPUS_COLLATION_CHECKLIST.md path")
    parser.add_argument(
        "--preserve-header-from",
        type=Path,
        default=None,
        help="Optional existing private Markdown file from which to preserve Section 1 Drive metadata table",
    )
    parser.add_argument(
        "--forbid-private-ids",
        action="store_true",
        help="Enforce public-repo boundary during post-render validation",
    )
    args = parser.parse_args(argv)

    items, load_errors = validate_checklist_files(
        args.jsonl,
        forbid_private_ids=args.forbid_private_ids,
    )
    if load_errors:
        for err in load_errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    data_plane_section: str | None = None
    if args.preserve_header_from and args.preserve_header_from.is_file():
        data_plane_section = _extract_data_plane_section(
            args.preserve_header_from.read_text(encoding="utf-8")
        )

    rendered = render_markdown(items, data_plane_section=data_plane_section)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.write_text(rendered, encoding="utf-8")

    _, verify_errors = validate_checklist_files(
        args.jsonl,
        markdown_path=args.output_md,
        forbid_private_ids=args.forbid_private_ids,
    )
    if verify_errors:
        for err in verify_errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print(f"Rendered and verified {len(items)} items -> {args.output_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
