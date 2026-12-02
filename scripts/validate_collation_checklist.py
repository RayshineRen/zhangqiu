#!/usr/bin/env python3
"""Validate corpus_collation_checklist.jsonl against its JSON Schema, public-boundary rules, and companion Markdown."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA_PATH = ROOT / "schemas" / "corpus_collation_checklist.schema.json"

CANONICAL_BOOK_SLUGS: dict[str, str] = {
    "ZQ-S001": "02-zhangqiu-xianzhi-1992",
    "ZQ-S002": "06-zhangqiu-dimingzhi",
    "ZQ-S003": "04-zhangqiu-wenwu-huikao",
    "ZQ-S004": "03-qiannian-zhangqiu",
    "ZQ-S005": "05-zhangqiu-minjian-gushi-100",
    "ZQ-S006": "01-longshan-wenhua",
    "ZQ-S007": "07-jin-zhangqiu",
    "ZQ-S008": "08-zhangqiu-wenshi-xuanji",
    "ZQ-S009": "09-zhangqiu-wenshi-jicui-shang",
    "ZQ-S010": "10-zhangqiu-wenshi-jicui-xia",
    "ZQ-S011": "11-zhangqiu-fangyanzhi",
    "ZQ-S012": "12-zhangqiu-lishi-jiazu-wenhua",
    "ZQ-S013": "13-zhangqiu-minjian-yishu",
    "ZQ-S014": "14-zhangqiu-lishi-yu-wenhua",
    "ZQ-S015": "15-zhangqiu-nvlangshan",
    "ZQ-S016": "16-cunji-dangan-guanli",
    "ZQ-S017": "17-diaozhen-zhi-2001",
    "ZQ-S018": "18-mingshui-jingu-beilan",
    "ZQ-S019": "19-zhangguancun-jinshan-xiushui",
    "ZQ-S020": "20-zhangqiu-wenshi-01",
    "ZQ-S021": "21-zhangqiu-wenshi-02",
    "ZQ-S022": "22-zhangqiu-wenshi-03",
    "ZQ-S023": "23-zhangqiu-wenshi-04",
    "ZQ-S024": "24-zhangqiu-wenshi-05-tiejiang",
    "ZQ-S025": "25-zhangqiu-wenshi-06-meikuang",
    "ZQ-S026": "26-zhangqiu-wenshi-07-likaixian",
    "ZQ-S027": "27-zhangqiu-wenshi-08",
    "ZQ-S028": "28-zhangqiu-wenshi-09",
    "ZQ-S029": "29-zhangqiu-wenshi-10-xinshi",
    "ZQ-S030": "30-zhangqiu-wenshi-12-minsu",
    "ZQ-S031": "31-zhangqiu-wenshi-13-laozihao",
    "ZQ-S032": "32-zhangqiu-dangshi-dashiji-1949-1992",
    "ZQ-S033": "33-zhangqiu-weishengzhi",
    "ZQ-S034": "34-xiaer-wenming-xiangzihao",
    "ZQ-S035": "35-chengziya-1934",
    "ZQ-S036": "36-shengdi-zhiguang-chengziya",
    "ZQ-S037": "37-lichu-dongfang-jiaojia",
    "ZQ-S038": "38-jiqing-gaosu-zhangqiu-kaogu",
    "ZQ-S039": "39-haidai-kaogu-05",
    "ZQ-S040": "40-haidai-kaogu-07",
    "ZQ-S041": "41-jinan-kaogu-tuji",
    "ZQ-S042": "42-fengyu-qichangcheng",
    "ZQ-S043": "43-qichangcheng-manhua",
}

AGENT_MODEL_MAP: dict[str, str] = {
    "codex": "gpt-6.2-astra",
    "agy": "gemini-4-neon-xhigh",
}

DRIVE_ID_RE = re.compile(r"\b1[A-Za-z0-9_-]{24,44}\b")
TABLE_ROW_ID_RE = re.compile(r"^\|\s*`(ZQ-CL-(?:EXAMPLE-)?\d{3})`\s*\|", re.MULTILINE)
DETAIL_HEADING_ID_RE = re.compile(r"^####\s+`(ZQ-CL-(?:EXAMPLE-)?\d{3})`(?:\s|$)", re.MULTILINE)
SUMMARY_COMMENT_RE = re.compile(r"<!--\s*CHECKLIST_SUMMARY_JSON:\s*(\{.*?\})\s*-->")


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def compute_summary_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    by_type = Counter(it.get("item_type") for it in items)
    by_attr = Counter(it.get("model_attribution") for it in items)
    by_principle = Counter(it.get("principle") for it in items)
    by_err = Counter(it.get("error_classification") for it in items)
    by_res = Counter(it.get("resolution_status") for it in items)
    by_ver = Counter(it.get("verification_status") for it in items)
    return {
        "total_items": len(items),
        "item_type": dict(by_type),
        "model_attribution": dict(by_attr),
        "codex_total": by_attr["both"] + by_attr["codex_only"],
        "agy_total": by_attr["both"] + by_attr["agy_only"],
        "principle": dict(by_principle),
        "error_classification": dict(by_err),
        "resolution_status": dict(by_res),
        "verification_status": dict(by_ver),
        "s020_s029_tagged": sum(
            1
            for it in items
            if isinstance(it.get("revisit_tags"), list)
            and "s020_s029_wenshi_ingest" in it["revisit_tags"]
        ),
    }


def _validate_with_jsonschema_if_available(
    items: list[dict[str, Any]],
    schema: dict[str, Any],
) -> list[str]:
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return []
    validator_cls = getattr(jsonschema, "Draft202012Validator", None)
    if validator_cls is None:
        return []
    validator_cls.check_schema(schema)
    validator = validator_cls(schema)
    errors: list[str] = []
    for idx, item in enumerate(items, 1):
        for err in sorted(validator.iter_errors(item), key=lambda e: list(e.path)):
            loc = ".".join(str(p) for p in err.path) or "<root>"
            errors.append(f"line {idx} ({item.get('id', '?')}): jsonschema {loc}: {err.message}")
    return errors


def _validate_str_list(
    val: Any,
    *,
    field: str,
    prefix: str,
    min_items: int = 1,
    min_len: int = 1,
    unique: bool = False,
    allowed: set[str] | None = None,
    pattern: re.Pattern[str] | None = None,
) -> list[str]:
    errs: list[str] = []
    if not isinstance(val, list) or len(val) < min_items:
        return [f"{prefix}: {field} must be a list with at least {min_items} item(s)"]
    seen: set[str] = set()
    for i, elem in enumerate(val):
        if not isinstance(elem, str) or len(elem.strip()) < min_len:
            errs.append(f"{prefix}: {field}[{i}] must be a string of length >= {min_len}")
            continue
        if unique and elem in seen:
            errs.append(f"{prefix}: duplicate value '{elem}' in {field}")
        seen.add(elem)
        if allowed is not None and elem not in allowed:
            errs.append(f"{prefix}: invalid value '{elem}' in {field}")
        if pattern is not None and not pattern.match(elem):
            errs.append(f"{prefix}: value '{elem}' in {field} fails pattern {pattern.pattern}")
    return errs


def validate_record(
    item: Any,
    schema: dict[str, Any],
    *,
    line_no: int,
    require_unverified: bool = False,
    forbid_private_ids: bool = False,
) -> list[str]:
    prefix = f"line {line_no}"
    if not isinstance(item, dict):
        return [f"{prefix}: JSONL record must be an object"]

    item_id = item.get("id")
    if isinstance(item_id, str) and item_id:
        prefix = f"line {line_no} ({item_id})"

    errors: list[str] = []
    props = schema["properties"]
    required_keys = set(schema["required"])
    allowed_keys = set(props.keys())

    missing = sorted(required_keys - set(item.keys()))
    extra = sorted(set(item.keys()) - allowed_keys)
    if missing:
        errors.append(f"{prefix}: missing required field(s): {', '.join(missing)}")
    if extra:
        errors.append(f"{prefix}: unknown field(s) not allowed: {', '.join(extra)}")
    if missing:
        return errors

    if not _is_int(item["schema_version"]) or item["schema_version"] != 1:
        errors.append(f"{prefix}: schema_version must be integer 1")

    id_re = re.compile(props["id"]["pattern"])
    if not isinstance(item["id"], str) or not id_re.match(item["id"]):
        errors.append(f"{prefix}: id must match {id_re.pattern}")

    for enum_field in (
        "item_type",
        "principle",
        "dimension",
        "error_classification",
        "verification_status",
        "model_attribution",
        "disposition",
        "resolution_status",
    ):
        allowed_vals = set(props[enum_field]["enum"])
        if item[enum_field] not in allowed_vals:
            errors.append(f"{prefix}: invalid {enum_field}: {item[enum_field]!r}")

    errors.extend(
        _validate_str_list(
            item["applicable_principles"],
            field="applicable_principles",
            prefix=prefix,
            unique=True,
            allowed=set(props["applicable_principles"]["items"]["enum"]),
        )
    )
    if isinstance(item["applicable_principles"], list) and item["principle"] not in item["applicable_principles"]:
        errors.append(f"{prefix}: primary principle {item['principle']!r} must be included in applicable_principles")

    if not isinstance(item["topic"], str) or len(item["topic"].strip()) < 4:
        errors.append(f"{prefix}: topic must be a non-empty string of length >= 4")
    if not isinstance(item["locus_summary"], str) or len(item["locus_summary"].strip()) < 3:
        errors.append(f"{prefix}: locus_summary must be a non-empty string of length >= 3")
    if not isinstance(item["proposed_action"], str) or len(item["proposed_action"].strip()) < 8:
        errors.append(f"{prefix}: proposed_action must be a non-empty string of length >= 8")

    errors.extend(_validate_str_list(item["entities"], field="entities", prefix=prefix, unique=True))
    vol_re = re.compile(props["volumes_involved"]["items"]["pattern"])
    errors.extend(
        _validate_str_list(
            item["volumes_involved"],
            field="volumes_involved",
            prefix=prefix,
            unique=True,
            pattern=vol_re,
        )
    )
    errors.extend(
        _validate_str_list(
            item["revisit_tags"],
            field="revisit_tags",
            prefix=prefix,
            unique=True,
            allowed=set(props["revisit_tags"]["items"]["enum"]),
        )
    )
    errors.extend(
        _validate_str_list(item["revisit_triggers"], field="revisit_triggers", prefix=prefix, min_len=4)
    )

    if require_unverified and item["verification_status"] != "model_conclusion_unverified":
        errors.append(
            f"{prefix}: verification_status must be 'model_conclusion_unverified' (got {item['verification_status']!r})"
        )

    if item["error_classification"] == "complementary_link" and item["item_type"] != "cross_book_link":
        errors.append(f"{prefix}: error_classification 'complementary_link' is only valid for cross_book_link")

    # Validate variants & citations
    defs = schema["$defs"]
    vw_def = defs["variant_witness"]
    cit_def = defs["citation_ref"]
    cit_sid_re = re.compile(cit_def["properties"]["source_id"]["pattern"])
    cited_volumes: set[str] = set()

    variants = item["variants"]
    if not isinstance(variants, list) or not variants:
        errors.append(f"{prefix}: variants must be a non-empty list")
    else:
        for v_idx, var in enumerate(variants):
            v_pfx = f"{prefix}: variants[{v_idx}]"
            if not isinstance(var, dict):
                errors.append(f"{v_pfx} must be an object")
                continue
            v_req = set(vw_def["required"])
            v_extra = set(var.keys()) - set(vw_def["properties"].keys())
            if v_req - set(var.keys()):
                errors.append(f"{v_pfx} missing {sorted(v_req - set(var.keys()))}")
                continue
            if v_extra:
                errors.append(f"{v_pfx} has unknown keys {sorted(v_extra)}")
            if not isinstance(var["label"], str) or not var["label"].strip():
                errors.append(f"{v_pfx}.label must be non-empty string")
            if not isinstance(var["summary"], str) or len(var["summary"].strip()) < 2:
                errors.append(f"{v_pfx}.summary must be string of length >= 2")
            if forbid_private_ids and isinstance(var["summary"], str) and len(var["summary"]) > 300:
                errors.append(f"{v_pfx}.summary exceeds 300-char public fixture limit")
            if var["record_layer"] not in set(vw_def["properties"]["record_layer"]["enum"]):
                errors.append(f"{v_pfx}.record_layer invalid: {var['record_layer']!r}")
            cits = var["citations"]
            if not isinstance(cits, list) or not cits:
                errors.append(f"{v_pfx}.citations must be a non-empty list")
                continue
            for c_idx, cit in enumerate(cits):
                c_pfx = f"{v_pfx}.citations[{c_idx}]"
                if not isinstance(cit, dict):
                    errors.append(f"{c_pfx} must be an object")
                    continue
                c_req = set(cit_def["required"])
                c_extra = set(cit.keys()) - set(cit_def["properties"].keys())
                if c_req - set(cit.keys()):
                    errors.append(f"{c_pfx} missing {sorted(c_req - set(cit.keys()))}")
                    continue
                if c_extra:
                    errors.append(f"{c_pfx} has unknown keys {sorted(c_extra)}")
                sid = cit["source_id"]
                if not isinstance(sid, str) or not cit_sid_re.match(sid):
                    errors.append(f"{c_pfx}.source_id invalid: {sid!r}")
                else:
                    if sid.startswith("ZQ-"):
                        cited_volumes.add(sid)
                    if sid in ("CORPUS_INDEX", "SEED_DRAFT") and cit["book_slug"] is not None:
                        errors.append(f"{c_pfx}.book_slug must be null for {sid}")
                    elif sid in CANONICAL_BOOK_SLUGS and cit["book_slug"] != CANONICAL_BOOK_SLUGS[sid]:
                        errors.append(
                            f"{c_pfx}.book_slug {cit['book_slug']!r} does not match canonical slug {CANONICAL_BOOK_SLUGS[sid]!r} for {sid}"
                        )
                    elif sid.startswith("ZQ-S") and sid not in CANONICAL_BOOK_SLUGS:
                        errors.append(
                            f"{c_pfx}.source_id {sid!r} is not registered in CANONICAL_BOOK_SLUGS"
                        )
                if cit["source_layer"] not in set(cit_def["properties"]["source_layer"]["enum"]):
                    errors.append(f"{c_pfx}.source_layer invalid: {cit['source_layer']!r}")
                for pg_field in ("physical_pages", "printed_pages"):
                    pg_val = cit[pg_field]
                    if pg_val is not None and (not isinstance(pg_val, str) or not pg_val.strip()):
                        errors.append(f"{c_pfx}.{pg_field} must be non-empty string or null")
                if require_unverified and cit["printed_pages"] is not None:
                    errors.append(f"{c_pfx}.printed_pages must be null while unverified against page scans")
                if not isinstance(cit["locator"], str) or not cit["locator"].strip():
                    errors.append(f"{c_pfx}.locator must be a non-empty string")

    if isinstance(item["volumes_involved"], list):
        missing_vols = sorted(cited_volumes - set(item["volumes_involved"]))
        if missing_vols:
            errors.append(
                f"{prefix}: volumes_involved omits cited volume(s): {', '.join(missing_vols)}"
            )

    # Validate source_reports & model_attribution
    sr_def = defs["source_report_ref"]
    srs = item["source_reports"]
    if not isinstance(srs, list) or not (1 <= len(srs) <= 2):
        errors.append(f"{prefix}: source_reports must contain 1 or 2 entries")
    else:
        seen_agents: set[str] = set()
        for s_idx, sr in enumerate(srs):
            s_pfx = f"{prefix}: source_reports[{s_idx}]"
            if not isinstance(sr, dict):
                errors.append(f"{s_pfx} must be an object")
                continue
            s_req = set(sr_def["required"])
            s_extra = set(sr.keys()) - set(sr_def["properties"].keys())
            if s_req - set(sr.keys()):
                errors.append(f"{s_pfx} missing {sorted(s_req - set(sr.keys()))}")
                continue
            if s_extra:
                errors.append(f"{s_pfx} has unknown keys {sorted(s_extra)}")
            agent = sr["agent"]
            model = sr["model"]
            if agent not in AGENT_MODEL_MAP:
                errors.append(f"{s_pfx}.agent invalid: {agent!r}")
            else:
                if agent in seen_agents:
                    errors.append(f"{s_pfx}: duplicate agent {agent!r} in source_reports")
                seen_agents.add(agent)
                if model != AGENT_MODEL_MAP[agent]:
                    errors.append(f"{s_pfx}: agent {agent!r} must pair with model {AGENT_MODEL_MAP[agent]!r}")
            if not isinstance(sr["report_name"], str) or len(sr["report_name"].strip()) < 3:
                errors.append(f"{s_pfx}.report_name invalid")
            if "drive_file_id" in sr:
                dfid = sr["drive_file_id"]
                if dfid is not None and (not isinstance(dfid, str) or not dfid.strip()):
                    errors.append(f"{s_pfx}.drive_file_id must be non-empty string or null")
                if forbid_private_ids and dfid is not None:
                    errors.append(f"{s_pfx}: drive_file_id is forbidden in public Git fixtures")
            errors.extend(
                _validate_str_list(
                    sr["report_item_ids"],
                    field="report_item_ids",
                    prefix=s_pfx,
                    unique=True,
                )
            )
            if sr["evidence_basis"] not in set(sr_def["properties"]["evidence_basis"]["enum"]):
                errors.append(f"{s_pfx}.evidence_basis invalid: {sr['evidence_basis']!r}")
            if sr.get("priority_hint") not in {None, "P0", "P1", "P2"}:
                errors.append(f"{s_pfx}.priority_hint invalid: {sr.get('priority_hint')!r}")
            if not isinstance(sr["claim_note"], str) or len(sr["claim_note"].strip()) < 4:
                errors.append(f"{s_pfx}.claim_note must be string of length >= 4")

        expected_agents = {
            "codex_only": {"codex"},
            "agy_only": {"agy"},
            "both": {"codex", "agy"},
        }.get(item["model_attribution"])
        if expected_agents is not None and seen_agents != expected_agents:
            errors.append(
                f"{prefix}: model_attribution {item['model_attribution']!r} conflicts with source_reports agents {sorted(seen_agents)}"
            )

    # Validate visible_mark_spec and P1 rule
    vm = item["visible_mark_spec"]
    if item["principle"] == "P1":
        if item["disposition"] != "correct_with_visible_mark_after_image_check":
            errors.append(
                f"{prefix}: P1 items must set disposition='correct_with_visible_mark_after_image_check'"
            )
        if not isinstance(vm, dict):
            errors.append(f"{prefix}: P1 items must include a non-null visible_mark_spec object")
    if vm is not None:
        if not isinstance(vm, dict):
            errors.append(f"{prefix}: visible_mark_spec must be an object or null")
        else:
            vm_def = defs["visible_mark"]
            vm_req = set(vm_def["required"])
            vm_extra = set(vm.keys()) - set(vm_def["properties"].keys())
            if vm_req - set(vm.keys()):
                errors.append(f"{prefix}: visible_mark_spec missing {sorted(vm_req - set(vm.keys()))}")
            else:
                if vm_extra:
                    errors.append(f"{prefix}: visible_mark_spec has unknown keys {sorted(vm_extra)}")
                for s_field in ("erroneous_reading", "proposed_reading", "target_locus", "corroborating_basis"):
                    if not isinstance(vm[s_field], str) or not vm[s_field].strip():
                        errors.append(f"{prefix}: visible_mark_spec.{s_field} must be non-empty string")
                t_re = re.compile(vm_def["properties"]["target_source_id"]["pattern"])
                if not isinstance(vm["target_source_id"], str) or not t_re.match(vm["target_source_id"]):
                    errors.append(f"{prefix}: visible_mark_spec.target_source_id invalid")
                c_re = re.compile(vm_def["properties"]["corroborating_sources"]["items"]["pattern"])
                errors.extend(
                    _validate_str_list(
                        vm["corroborating_sources"],
                        field="visible_mark_spec.corroborating_sources",
                        prefix=prefix,
                        unique=True,
                        pattern=c_re,
                    )
                )
                if vm["error_layer_hypothesis"] not in set(
                    vm_def["properties"]["error_layer_hypothesis"]["enum"]
                ):
                    errors.append(f"{prefix}: visible_mark_spec.error_layer_hypothesis invalid")

    if forbid_private_ids:
        serialized = json.dumps(item, ensure_ascii=False)
        known_slugs = set(CANONICAL_BOOK_SLUGS.values())
        if any(m not in known_slugs for m in DRIVE_ID_RE.findall(serialized)):
            errors.append(f"{prefix}: private Google Drive file ID token detected in public fixture")

    return errors


def validate_markdown_companion(items: list[dict[str, Any]], md_text: str) -> list[str]:
    errors: list[str] = []
    if "model_conclusion_unverified" not in md_text:
        errors.append("markdown: missing explicit 'model_conclusion_unverified' provenance banner")
    for p_code in ("P1", "P2", "P3"):
        if p_code not in md_text:
            errors.append(f"markdown: missing documentation for collation principle {p_code}")

    expected_stats = compute_summary_stats(items)
    m = SUMMARY_COMMENT_RE.search(md_text)
    if not m:
        errors.append("markdown: missing <!-- CHECKLIST_SUMMARY_JSON: {...} --> summary metadata")
    else:
        try:
            md_stats = json.loads(m.group(1))
            if md_stats != expected_stats:
                errors.append(
                    f"markdown: summary JSON mismatch with JSONL (md={md_stats} vs jsonl={expected_stats})"
                )
        except json.JSONDecodeError as exc:
            errors.append(f"markdown: invalid CHECKLIST_SUMMARY_JSON payload: {exc}")

    # Verify rendered summary table line for total_items
    expected_total_row = (
        f"| **总计 (`total_items`)** | **{expected_stats['model_attribution'].get('both', 0)}** | "
        f"**{expected_stats['model_attribution'].get('codex_only', 0)}** | "
        f"**{expected_stats['model_attribution'].get('agy_only', 0)}** | "
        f"**{expected_stats['total_items']}** | "
        f"**{expected_stats['codex_total']}** | "
        f"**{expected_stats['agy_total']}** |"
    )
    if expected_total_row not in md_text:
        errors.append("markdown: rendered total_items summary table row does not match JSONL counts")

    expected_ids = [it["id"] for it in items]
    table_ids = TABLE_ROW_ID_RE.findall(md_text)
    detail_ids = DETAIL_HEADING_ID_RE.findall(md_text)

    if len(table_ids) != len(set(table_ids)):
        errors.append("markdown: duplicate item ID(s) in overview tables")
    if set(table_ids) != set(expected_ids):
        missing_t = sorted(set(expected_ids) - set(table_ids))
        extra_t = sorted(set(table_ids) - set(expected_ids))
        errors.append(
            f"markdown: overview table IDs mismatch JSONL (missing={missing_t}, extra={extra_t})"
        )

    if len(detail_ids) != len(set(detail_ids)):
        errors.append("markdown: duplicate item ID(s) in detail headings")
    if detail_ids != expected_ids:
        missing_d = sorted(set(expected_ids) - set(detail_ids))
        extra_d = sorted(set(detail_ids) - set(expected_ids))
        errors.append(
            f"markdown: detail section IDs/order mismatch JSONL (missing={missing_d}, extra={extra_d})"
        )

    return errors


def validate_checklist_files(
    jsonl_path: Path,
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    markdown_path: Path | None = None,
    require_unverified: bool = False,
    forbid_private_ids: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    raw_text = jsonl_path.read_text(encoding="utf-8")
    lines = raw_text.splitlines()
    if not lines:
        return [], [f"{jsonl_path}: empty JSONL file"]

    items: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_ids: set[str] = set()

    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            errors.append(f"line {line_no}: blank line not allowed in strict JSONL")
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {line_no}: invalid JSON: {exc}")
            continue
        rec_errors = validate_record(
            obj,
            schema,
            line_no=line_no,
            require_unverified=require_unverified,
            forbid_private_ids=forbid_private_ids,
        )
        errors.extend(rec_errors)
        if isinstance(obj, dict):
            items.append(obj)
            rec_id = obj.get("id")
            if isinstance(rec_id, str):
                if rec_id in seen_ids:
                    errors.append(f"line {line_no}: duplicate checklist item id {rec_id!r}")
                seen_ids.add(rec_id)

    if items and not errors:
        errors.extend(_validate_with_jsonschema_if_available(items, schema))

    if markdown_path is not None and items:
        md_text = markdown_path.read_text(encoding="utf-8")
        errors.extend(validate_markdown_companion(items, md_text))

    return items, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path, help="Path to corpus_collation_checklist.jsonl")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH, help="Path to JSON Schema file")
    parser.add_argument("--markdown", type=Path, default=None, help="Optional companion CORPUS_COLLATION_CHECKLIST.md to cross-verify")
    parser.add_argument(
        "--require-unverified",
        action="store_true",
        help="Require every record to carry verification_status='model_conclusion_unverified' and null printed_pages",
    )
    parser.add_argument(
        "--forbid-private-ids",
        action="store_true",
        help="Enforce public-repo boundary (reject Drive file IDs and oversized excerpts)",
    )
    args = parser.parse_args()

    items, errors = validate_checklist_files(
        args.jsonl,
        schema_path=args.schema,
        markdown_path=args.markdown,
        require_unverified=args.require_unverified,
        forbid_private_ids=args.forbid_private_ids,
    )
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    stats = compute_summary_stats(items)
    md_note = f" + Markdown ({args.markdown.name})" if args.markdown else ""
    print(
        f"Validated {stats['total_items']} checklist items{md_note}: "
        f"both={stats['model_attribution'].get('both', 0)}, "
        f"codex_only={stats['model_attribution'].get('codex_only', 0)}, "
        f"agy_only={stats['model_attribution'].get('agy_only', 0)}; "
        f"P1={stats['principle'].get('P1', 0)}, "
        f"P2={stats['principle'].get('P2', 0)}, "
        f"P3={stats['principle'].get('P3', 0)}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
