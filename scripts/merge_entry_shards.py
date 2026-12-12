#!/usr/bin/env python3
"""Validate and merge per-book entry shards (*.entries.jsonl) into entries.local.json."""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from catalog_specs import BOOK_TITLES_SET, CANONICAL_BOOK_SLUGS  # noqa: E402
from entity_aliases import canonicalize_places  # noqa: E402
from manage_photos import load_approved_photo_assets_by_entry  # noqa: E402
from places_registry import DEFAULT_GAZETTEER, load_gazetteer_jsonl, resolve_entry_places  # noqa: E402
from validate_collation_checklist import DRIVE_ID_RE  # noqa: E402
from validate_public import validate as validate_public_data  # noqa: E402

ENTRY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,95}$")
PAGE_MARKER_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")
WHITESPACE_RE = re.compile(r"\s+")
FORBIDDEN_SUBSTRINGS = ("z-library", "1lib.sk", "z-lib.sk")
PRIVATE_KEYS = {
    "drive_file_id",
    "drive_url",
    "local_path",
    "original_filename",
    "access_token",
    "refresh_token",
}
ALLOWED_RECORD_TYPES = {"historical_record", "folklore", "oral_history"}
ALLOWED_STATUSES = {"draft", "reviewed", "published"}
ALLOWED_VERIFICATION_STATUSES = {"pending_review", "source_checked", "reviewed"}
ALLOWED_TIME_PRECISIONS = {
    "year",
    "month",
    "day",
    "decade",
    "century",
    "dynasty",
    "era",
    "range",
    "unknown",
}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


IMAGE_ANCHOR = re.compile(r"images/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)", re.I)


def _normalize_text(text: str) -> str:
    # Remove markdown formatting characters and whitespace for robust literal anchor matching.
    cleaned = re.sub(r"[#*_`~>\[\]()!|-]", "", text)
    return WHITESPACE_RE.sub("", cleaned)


def load_full_md_pages(full_md_path: Path) -> dict[int, str]:
    """Parse a MinerU full.md file into 1-based {physical_page: raw_page_text}."""
    raw = full_md_path.read_text(encoding="utf-8-sig")
    matches = list(PAGE_MARKER_RE.finditer(raw))
    pages: dict[int, str] = {}
    for idx, match in enumerate(matches):
        page_no = int(match.group(1))
        if page_no < 1 or page_no in pages:
            raise ValueError(f"{full_md_path.parent.name}: invalid or duplicate page marker {page_no}")
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw)
        pages[page_no] = raw[start:end]
    return pages


def load_shard_jsonl(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}:{line_no}: invalid JSON: {exc}")
            continue
        if not isinstance(item, dict):
            errors.append(f"{path.name}:{line_no}: shard line must be a JSON object")
            continue
        records.append(item)
    return records, errors


def _check_private_leaks(obj: Any, prefix: str) -> list[str]:
    errors: list[str] = []
    serialized = json.dumps(obj, ensure_ascii=False)
    lowered = serialized.lower()
    for bad in FORBIDDEN_SUBSTRINGS:
        if bad in lowered:
            errors.append(f"{prefix}: forbidden private filename marker '{bad}'")
    known_slugs = set(CANONICAL_BOOK_SLUGS.values())
    for match in DRIVE_ID_RE.findall(serialized):
        if match not in known_slugs:
            errors.append(f"{prefix}: suspected private Drive ID")
            break
    if isinstance(obj, dict):
        for key in PRIVATE_KEYS.intersection(obj.keys()):
            errors.append(f"{prefix}: forbidden private key '{key}'")
    return errors


def validate_entry_record(
    entry: dict[str, Any],
    *,
    label: str,
    source_map: dict[str, dict[str, Any]],
    pages_cache: dict[str, dict[int, str]] | None = None,
    parsed_root: Path | None = None,
    require_anchors: bool = False,
    expected_source_id: str | None = None,
) -> list[str]:
    errors: list[str] = []
    eid = entry.get("entry_id")
    prefix = f"{label} ({eid or '?'})"

    if not isinstance(eid, str) or not ENTRY_ID_RE.match(eid):
        errors.append(f"{prefix}: entry_id must match {ENTRY_ID_RE.pattern}")

    for str_field in ("title", "summary", "type", "time_label"):
        val = entry.get(str_field)
        if not isinstance(val, str) or len(val.strip()) < 2:
            errors.append(f"{prefix}: '{str_field}' must be a non-empty string")

    body = entry.get("body")
    if body is not None and (not isinstance(body, str) or len(body.strip()) < 10):
        errors.append(f"{prefix}: optional 'body' must be a string of length >= 10")

    if entry.get("record_type") not in ALLOWED_RECORD_TYPES:
        errors.append(f"{prefix}: record_type must be one of {sorted(ALLOWED_RECORD_TYPES)}")
    if entry.get("status") not in ALLOWED_STATUSES:
        errors.append(f"{prefix}: status must be one of {sorted(ALLOWED_STATUSES)}")
    if entry.get("verification_status") not in ALLOWED_VERIFICATION_STATUSES:
        errors.append(
            f"{prefix}: verification_status must be one of {sorted(ALLOWED_VERIFICATION_STATUSES)}"
        )
    if entry.get("time_precision") not in ALLOWED_TIME_PRECISIONS:
        errors.append(
            f"{prefix}: time_precision must be one of {sorted(ALLOWED_TIME_PRECISIONS)}"
        )

    start_year = entry.get("start_year")
    end_year = entry.get("end_year")
    for field_name, val in (("start_year", start_year), ("end_year", end_year)):
        if val is not None and not _is_int(val):
            errors.append(f"{prefix}: {field_name} must be an integer or null")
        elif val == 0:
            errors.append(f"{prefix}: {field_name} cannot be 0 (no historical year zero)")
    if _is_int(start_year) and _is_int(end_year) and start_year > end_year:
        errors.append(f"{prefix}: start_year ({start_year}) > end_year ({end_year})")

    place_names = entry.get("place_names")
    if not isinstance(place_names, list) or not place_names or any(
        not isinstance(p, str) or not p.strip() for p in place_names
    ):
        errors.append(f"{prefix}: place_names must be a non-empty list of strings")

    places = entry.get("places")
    if not isinstance(places, list):
        errors.append(f"{prefix}: places must be a list")

    uncertainties = entry.get("uncertainties")
    if not isinstance(uncertainties, list) or any(
        not isinstance(u, str) or not u.strip() for u in uncertainties
    ):
        errors.append(f"{prefix}: uncertainties must be a list of non-empty strings")
    elif entry.get("status") == "draft" and len(uncertainties) == 0:
        errors.append(f"{prefix}: draft entry must record at least one uncertainty/review note")

    citations = entry.get("citations")
    if not isinstance(citations, list) or not citations:
        errors.append(f"{prefix}: citations must be a non-empty list")
        return errors

    if require_anchors and parsed_root is None:
        errors.append(f"{prefix}: --require-anchors needs --parsed-root to verify text")
    if pages_cache is None:
        pages_cache = {}
    cited_sids: set[str] = set()
    for c_idx, cit in enumerate(citations):
        if not isinstance(cit, dict):
            errors.append(f"{prefix}: citations[{c_idx}] must be an object")
            continue
        sid = cit.get("source_id")
        cited_sids.add(str(sid))
        page = cit.get("physical_page")
        if not isinstance(sid, str) or sid not in source_map:
            errors.append(f"{prefix}: citations[{c_idx}] unknown source_id {sid!r}")
            continue
        src = source_map[sid]
        page_count = src.get("page_count")
        if not _is_int(page) or page < 1 or (_is_int(page_count) and page > page_count):
            errors.append(
                f"{prefix}: citations[{c_idx}] physical_page {page!r} out of range 1..{page_count}"
            )
            continue

        anchor = cit.get("anchor")
        if require_anchors and (not isinstance(anchor, str) or len(_normalize_text(anchor)) < 2):
            errors.append(
                f"{prefix}: citations[{c_idx}] requires a verbatim 'anchor' (>=2 chars) from physical_page {page}"
            )

        if parsed_root is None:
            continue
        slug = CANONICAL_BOOK_SLUGS.get(sid)
        if sid not in pages_cache:
            pages_cache[sid] = {}
            if slug:
                md_file = parsed_root / slug / "full.md"
                if md_file.is_file():
                    try:
                        pages_cache[sid] = load_full_md_pages(md_file)
                    except (ValueError, OSError) as exc:
                        errors.append(f"{prefix}: {exc}")
        book_pages = pages_cache[sid]
        if not book_pages and not require_anchors:
            continue
        raw_page = book_pages.get(page, "")
        if not raw_page.strip():
            errors.append(f"{prefix}: citations[{c_idx}] physical_page {page} in {sid} is empty or missing")
        elif isinstance(anchor, str) and anchor.strip():
            if anchor.strip().startswith("images/"):
                ref = anchor.strip()
                if not IMAGE_ANCHOR.fullmatch(ref) or not slug or f"]({ref})" not in raw_page:
                    errors.append(f"{prefix}: citations[{c_idx}] invalid image reference on {sid} page {page}")
                else:
                    image = parsed_root.resolve() / slug / ref
                    if image.resolve() != image or not image.is_file() or not image.stat().st_size:
                        errors.append(f"{prefix}: citations[{c_idx}] missing or linked image on {sid} page {page}")
            else:
                norm_anchor = _normalize_text(anchor)
                text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw_page)
                if not norm_anchor or norm_anchor not in _normalize_text(text):
                    errors.append(f"{prefix}: citations[{c_idx}] anchor not found on {sid} physical_page {page}")

    if expected_source_id and expected_source_id not in cited_sids:
        errors.append(
            f"{prefix}: shard for {expected_source_id} must cite {expected_source_id} (got {sorted(cited_sids)})"
        )

    assets = entry.get("assets")
    if assets is not None:
        if not isinstance(assets, list):
            errors.append(f"{prefix}: assets must be a list")
        else:
            for a_idx, asset in enumerate(assets):
                if not isinstance(asset, dict):
                    errors.append(f"{prefix}: assets[{a_idx}] must be an object")
                    continue
                for pkey in PRIVATE_KEYS.intersection(asset.keys()):
                    errors.append(f"{prefix}: assets[{a_idx}] contains forbidden private key '{pkey}'")
                raw_path = asset.get("path")
                if isinstance(raw_path, str) and raw_path.strip():
                    rel_p = PurePosixPath(raw_path.replace("\\", "/"))
                    if rel_p.is_absolute() or ".." in rel_p.parts:
                        errors.append(f"{prefix}: assets[{a_idx}].path must be a safe relative path")

    errors.extend(_check_private_leaks(entry, prefix))
    return errors


GENERIC_COLLATION_ENTITIES = {
    "章丘",
    "章丘县",
    "章丘市",
    "章丘区",
    "明水",
    "明水镇",
    "绣惠",
    "绣惠镇",
    "刁镇",
    "旧军",
    "旧军镇",
    "章丘文史资料",
    "章丘县志",
    "章丘市地名志",
}
LOCUS_PAGE_SPAN_RE = re.compile(r"(?:p\.|第)\s*(\d{1,4})(?:\s*[-—–~至]\s*(\d{1,4}))?", re.IGNORECASE)
PRINCIPLE_RANK = {"P1": 0, "P2": 1, "P3": 2}


MERGED_COLLATION_FILE_RE = re.compile(r"^corpus_collation_checklist\.merged_(\d+)books\.jsonl$")


def _extract_pages_from_spec(spec: str | None, max_span: int = 15) -> set[int]:
    if not spec or not isinstance(spec, str):
        return set()
    pages: set[int] = set()
    for token in re.split(r"[,，;；、/\s]+", spec.strip()):
        if not token:
            continue
        m = re.match(r"^(\d{1,4})(?:[-—–~](\d{1,4}))?$", token)
        if not m:
            continue
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        if start > end:
            start, end = end, start
        if start >= 1 and (end - start) <= max_span:
            pages.update(range(start, end + 1))
    return pages


def _extract_pages_from_locus_text(locus: str | None, max_span: int = 15) -> set[int]:
    if not locus or not isinstance(locus, str):
        return set()
    pages: set[int] = set()
    for m in LOCUS_PAGE_SPAN_RE.finditer(locus):
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        if start > end:
            start, end = end, start
        if start >= 1 and (end - start) <= max_span:
            pages.update(range(start, end + 1))
    return pages


def discover_default_collation_jsonl(repo_root: Path) -> Path | None:
    collation_dir = repo_root / "data" / "private" / "collation"
    canonical = collation_dir / "corpus_collation_checklist.jsonl"
    if canonical.is_file():
        return canonical
    if collation_dir.is_dir():
        numbered: list[tuple[int, Path]] = []
        for path in collation_dir.iterdir():
            if not path.is_file():
                continue
            m = MERGED_COLLATION_FILE_RE.match(path.name)
            if m:
                numbered.append((int(m.group(1)), path))
        if numbered:
            numbered.sort(key=lambda pair: pair[0], reverse=True)
            return numbered[0][1]
    mirror = repo_root / "data" / "private" / "drive_mirror" / "research" / "corpus_collation_checklist.jsonl"
    if mirror.is_file():
        return mirror
    return None


def _is_card_actionable_collation(item: dict[str, Any]) -> bool:
    item_type = item.get("item_type")
    if item_type == "index_or_seed_audit":
        return False
    topic = str(item.get("topic") or "")
    if "物理页码" in topic and "印刷页码" in topic:
        return False
    if item_type == "cross_book_link":
        return item.get("dimension") == "provenance_and_intertextuality"
    return True


def build_collation_index(collation_jsonl: Path | None) -> dict[str, Any]:
    by_page: dict[tuple[str, int], list[dict[str, Any]]] = {}
    by_vol_entity: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    items: list[dict[str, Any]] = []
    if collation_jsonl is None or not collation_jsonl.is_file():
        return {"items": items, "by_page": by_page, "by_vol_entity": by_vol_entity}

    excluded_entities = GENERIC_COLLATION_ENTITIES | BOOK_TITLES_SET

    for raw_line in collation_jsonl.read_text(encoding="utf-8-sig").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        item = json.loads(stripped)
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if not _is_card_actionable_collation(item):
            continue
        items.append(item)

        page_pairs: set[tuple[str, int]] = set()
        for var in item.get("variants", []):
            for cit in var.get("citations", []):
                sid = cit.get("source_id")
                if isinstance(sid, str) and sid.startswith("ZQ-S"):
                    for pg in _extract_pages_from_spec(cit.get("physical_pages"), max_span=15):
                        page_pairs.add((sid, pg))
        vm = item.get("visible_mark_spec")
        if isinstance(vm, dict):
            tsid = vm.get("target_source_id")
            if isinstance(tsid, str) and tsid.startswith("ZQ-S"):
                for pg in _extract_pages_from_locus_text(vm.get("target_locus"), max_span=15):
                    page_pairs.add((tsid, pg))

        for pair in page_pairs:
            by_page.setdefault(pair, []).append(item)

        if item.get("item_type") == "variant_conflict" and item.get("principle") in {"P1", "P2"}:
            specific_ents = [
                e.strip()
                for e in item.get("entities", [])
                if isinstance(e, str)
                and len(e.strip()) >= 2
                and e.strip().strip("《》") not in excluded_entities
                and e.strip() not in excluded_entities
            ]
            for vol in item.get("volumes_involved", []):
                if isinstance(vol, str) and vol.startswith("ZQ-S"):
                    bucket = by_vol_entity.setdefault(vol, [])
                    for ent in specific_ents:
                        bucket.append((ent, item))

    return {"items": items, "by_page": by_page, "by_vol_entity": by_vol_entity}


def _summarize_collation_note(item: dict[str, Any], match_basis: str) -> dict[str, Any]:
    note: dict[str, Any] = {
        "id": item["id"],
        "principle": item["principle"],
        "item_type": item["item_type"],
        "error_classification": item["error_classification"],
        "resolution_status": item["resolution_status"],
        "match_basis": match_basis,
        "topic": item["topic"],
    }
    vm = item.get("visible_mark_spec")
    if isinstance(vm, dict):
        note["warning"] = (
            f"P1 留痕订正：{vm.get('erroneous_reading', '')} → {vm.get('proposed_reading', '')}"
        )
    if (item.get("verification_status") in {"model_conclusion_unverified", "text_verified_pending_image"}
            or item.get("resolution_status") == "pending_image_check"):
        warning = note.get("warning", "")
        if "待核原书影像" not in warning:
            note["warning"] = f"{warning}（待核原书影像）" if warning else "待核原书影像"
    return note


def discover_default_photo_manifest(repo_root: Path) -> Path | None:
    """Locate data/private/photos/photo_manifest.jsonl if present."""
    candidate = repo_root / "data" / "private" / "photos" / "photo_manifest.jsonl"
    return candidate if candidate.is_file() else None


def enrich_entry_metadata(
    entry: dict[str, Any],
    *,
    keep_anchors: bool = False,
    collation_index: dict[str, Any] | None = None,
    gazetteer_overrides: dict[str, dict[str, Any]] | list[dict[str, Any]] | None = None,
    photo_assets_by_entry: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    cleaned = strip_internal_citation_fields(entry, keep_anchors=keep_anchors)

    raw_places = cleaned.get("place_names")
    if isinstance(raw_places, list):
        canon_places, extra_aliases = canonicalize_places(raw_places)
        if canon_places:
            cleaned["canonical_places"] = canon_places
        if extra_aliases:
            cleaned["search_aliases"] = extra_aliases

    existing_places = cleaned.get("places")
    if not isinstance(existing_places, list) or len(existing_places) == 0:
        cleaned["places"] = resolve_entry_places(
            cleaned.get("place_names") if isinstance(cleaned.get("place_names"), list) else None,
            cleaned.get("canonical_places") if isinstance(cleaned.get("canonical_places"), list) else None,
            gazetteer_overrides=gazetteer_overrides,
        )

    start_year = cleaned.get("start_year")
    end_year = cleaned.get("end_year")
    if _is_int(start_year) and _is_int(end_year):
        if cleaned.get("time_precision") == "year" and start_year != end_year:
            cleaned["time_precision"] = "range"
        cleaned["span_years"] = end_year - start_year - int(start_year < 0 < end_year)
    else:
        cleaned.pop("span_years", None)

    if collation_index and collation_index.get("items"):
        matched: dict[str, tuple[int, str, dict[str, Any]]] = {}
        cited_sids: set[str] = set()
        for cit in entry.get("citations", []):
            if not isinstance(cit, dict):
                continue
            sid = cit.get("source_id")
            pg = cit.get("physical_page")
            if isinstance(sid, str):
                cited_sids.add(sid)
            if isinstance(sid, str) and _is_int(pg):
                for item in collation_index["by_page"].get((sid, pg), ()):
                    cid = item["id"]
                    rank = (0, PRINCIPLE_RANK.get(item.get("principle"), 9))
                    if cid not in matched or rank[0] < matched[cid][0]:
                        matched[cid] = (0, "page", item)

        title_text = str(entry.get("title") or "")
        for sid in cited_sids:
            for ent, item in collation_index["by_vol_entity"].get(sid, ()):
                cid = item["id"]
                if cid in matched:
                    continue
                if ent in title_text:
                    matched[cid] = (1, "entity", item)

        if matched:
            ordered = sorted(
                matched.values(),
                key=lambda tup: (tup[0], PRINCIPLE_RANK.get(tup[2].get("principle"), 9), tup[2]["id"]),
            )[:5]
            cleaned["collation_notes"] = [
                _summarize_collation_note(it, basis) for _, basis, it in ordered
            ]

    if photo_assets_by_entry:
        eid = str(cleaned.get("entry_id") or "")
        extra_assets = photo_assets_by_entry.get(eid) or []
        if extra_assets:
            existing_assets = [dict(a) for a in (cleaned.get("assets") or []) if isinstance(a, dict)]
            seen_aids = {str(a.get("asset_id")) for a in existing_assets if a.get("asset_id")}
            seen_paths = {str(a.get("path")) for a in existing_assets if a.get("path")}
            for asset in extra_assets:
                aid = str(asset.get("asset_id") or "")
                apath = str(asset.get("path") or "")
                if (aid and aid in seen_aids) or (apath and apath in seen_paths):
                    continue
                existing_assets.append(dict(asset))
                if aid:
                    seen_aids.add(aid)
                if apath:
                    seen_paths.add(apath)
            cleaned["assets"] = existing_assets

    return cleaned


def strip_internal_citation_fields(entry: dict[str, Any], *, keep_anchors: bool = False) -> dict[str, Any]:
    cleaned = dict(entry)
    if not keep_anchors and isinstance(cleaned.get("citations"), list):
        new_cits = []
        for cit in cleaned["citations"]:
            if isinstance(cit, dict):
                c_copy = {k: v for k, v in cit.items() if k != "anchor"}
                if IMAGE_ANCHOR.fullmatch(str(cit.get("anchor", "")).strip()):
                    c_copy["anchor_kind"] = "image"
                new_cits.append(c_copy)
            else:
                new_cits.append(cit)
        cleaned["citations"] = new_cits
    return cleaned


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    if path.exists() and path.is_symlink():
        raise ValueError(f"Refusing symlink target: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        json.dump(payload, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    tmp.replace(path)


def infer_expected_source_id(shard_path: Path) -> str | None:
    match = re.match(r"^(ZQ-S\d{3})\b", shard_path.name)
    return match.group(1) if match else None


def merge_shards(
    *,
    catalog: dict[str, Any],
    shards_dir: Path | None = None,
    shard_files: list[Path] | None = None,
    seed_entries_path: Path | None = None,
    parsed_root: Path | None = None,
    collation_jsonl: Path | None = None,
    gazetteer_path: Path | None = None,
    gazetteer_overrides: dict[str, dict[str, Any]] | list[dict[str, Any]] | None = None,
    photo_manifest_path: Path | None = None,
    site_dir: Path | None = None,
    require_anchors: bool = False,
    keep_anchors: bool = False,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    source_map = {
        s["source_id"]: s
        for s in catalog.get("sources", [])
        if isinstance(s, dict) and s.get("source_id")
    }
    collation_index = build_collation_index(collation_jsonl)
    resolved_gazetteer = gazetteer_overrides
    if resolved_gazetteer is None and gazetteer_path is not None:
        resolved_gazetteer = load_gazetteer_jsonl(gazetteer_path)
    photo_assets_by_entry = load_approved_photo_assets_by_entry(
        photo_manifest_path,
        site_dir=site_dir,
    )
    pages_cache: dict[str, dict[int, str]] = {}
    errors: list[str] = []
    merged_entries: list[dict[str, Any]] = []
    seen_ids: dict[str, str] = {}
    per_source_counts: Counter[str] = Counter()

    if seed_entries_path is not None and seed_entries_path.is_file():
        seed_payload = json.loads(seed_entries_path.read_text(encoding="utf-8-sig"))
        for idx, entry in enumerate(seed_payload.get("entries", []), 1):
            label = f"{seed_entries_path.name}#{idx}"
            errs = validate_entry_record(
                entry,
                label=label,
                source_map=source_map,
                pages_cache=pages_cache,
                parsed_root=parsed_root,
                require_anchors=False,
            )
            errors.extend(errs)
            eid = entry.get("entry_id")
            if isinstance(eid, str):
                if eid in seen_ids:
                    errors.append(f"{label}: duplicate entry_id '{eid}' (first in {seen_ids[eid]})")
                else:
                    seen_ids[eid] = label
            merged_entries.append(
                enrich_entry_metadata(
                    entry,
                    keep_anchors=keep_anchors,
                    collation_index=collation_index,
                    gazetteer_overrides=resolved_gazetteer,
                    photo_assets_by_entry=photo_assets_by_entry,
                )
            )
            for cit in entry.get("citations", []):
                if isinstance(cit, dict) and cit.get("source_id"):
                    per_source_counts[str(cit["source_id"])] += 1

    files_to_read: list[Path] = []
    if shard_files:
        files_to_read.extend(shard_files)
    elif shards_dir is not None and shards_dir.is_dir():
        files_to_read.extend(sorted(shards_dir.glob("*.entries.jsonl")))

    for shard_file in files_to_read:
        expected_sid = infer_expected_source_id(shard_file)
        records, load_errs = load_shard_jsonl(shard_file)
        errors.extend(load_errs)
        for idx, entry in enumerate(records, 1):
            label = f"{shard_file.name}:{idx}"
            errs = validate_entry_record(
                entry,
                label=label,
                source_map=source_map,
                pages_cache=pages_cache,
                parsed_root=parsed_root,
                require_anchors=require_anchors,
                expected_source_id=expected_sid,
            )
            errors.extend(errs)
            eid = entry.get("entry_id")
            if isinstance(eid, str):
                if eid in seen_ids:
                    errors.append(f"{label}: duplicate entry_id '{eid}' (first in {seen_ids[eid]})")
                else:
                    seen_ids[eid] = label
            merged_entries.append(
                enrich_entry_metadata(
                    entry,
                    keep_anchors=keep_anchors,
                    collation_index=collation_index,
                    gazetteer_overrides=resolved_gazetteer,
                    photo_assets_by_entry=photo_assets_by_entry,
                )
            )
            for cit in entry.get("citations", []):
                if isinstance(cit, dict) and cit.get("source_id"):
                    per_source_counts[str(cit["source_id"])] += 1

    payload = {
        "schema_version": 1,
        "note": "已对照原书物理页码抽取的本地候选条目库（保留 draft 状态，公开模式与生产构建不读取）。",
        "updated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "entries": merged_entries,
    }
    errors.extend(validate_public_data(catalog, payload))
    geocoded_place_ids = {
        str(p.get("place_id") or p.get("name"))
        for e in merged_entries
        for p in (e.get("places") or [])
        if isinstance(p, dict) and p.get("coordinates") is not None
    }
    entries_with_coordinates = sum(
        1
        for e in merged_entries
        if any(isinstance(p, dict) and p.get("coordinates") is not None for p in (e.get("places") or []))
    )
    entries_with_assets = sum(
        1
        for e in merged_entries
        if any(isinstance(a, dict) and a.get("public_status") == "approved" for a in (e.get("assets") or []))
    )
    approved_assets_attached = sum(
        1
        for e in merged_entries
        for a in (e.get("assets") or [])
        if isinstance(a, dict) and a.get("public_status") == "approved"
    )
    stats = {
        "total_entries": len(merged_entries),
        "shard_files_count": len(files_to_read),
        "record_types": dict(Counter(e.get("record_type") for e in merged_entries)),
        "sources_covered": len(per_source_counts),
        "entries_with_collation_notes": sum(1 for e in merged_entries if e.get("collation_notes")),
        "entries_with_coordinates": entries_with_coordinates,
        "unique_geocoded_places": len(geocoded_place_ids),
        "unique_canonical_places": len(
            {p for e in merged_entries for p in (e.get("canonical_places") or [])}
        ),
        "entries_with_assets": entries_with_assets,
        "approved_assets_attached": approved_assets_attached,
        "citations_by_source": dict(sorted(per_source_counts.items())),
    }
    return payload, errors, stats


def _parse_page_ranges(spec: str) -> list[int]:
    pages: set[int] = set()
    for part in spec.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            start_s, end_s = token.split("-", 1)
            start, end = int(start_s), int(end_s)
            if start > end:
                start, end = end, start
            pages.update(range(start, end + 1))
        else:
            pages.add(int(token))
    return sorted(p for p in pages if p >= 1)


def inspect_book(
    parsed_root: Path,
    source_id: str,
    keyword: str | None = None,
    max_hits: int = 80,
    read_pages: str | None = None,
) -> int:
    slug = CANONICAL_BOOK_SLUGS.get(source_id)
    if not slug:
        print(f"ERROR: Unknown source_id: {source_id}", file=sys.stderr)
        return 1
    md_path = parsed_root / slug / "full.md"
    if not md_path.is_file():
        print(f"ERROR: Missing full.md at {md_path}", file=sys.stderr)
        return 1
    pages = load_full_md_pages(md_path)
    print(f"{source_id} ({slug}): {len(pages)} physical pages")
    if read_pages:
        for pno in _parse_page_ranges(read_pages):
            print(f"\n=== [{source_id} physical_page={pno}] ===")
            print(pages.get(pno, "<PAGE MISSING>").strip())
        return 0
    hits = 0
    for pno in sorted(pages):
        text = pages[pno]
        if keyword:
            if keyword in text:
                snippet = WHITESPACE_RE.sub(" ", text).strip()[:180]
                print(f"[p.{pno}] {snippet}")
                hits += 1
                if hits >= max_hits:
                    break
        else:
            headings = [
                line.strip()
                for line in text.splitlines()
                if line.strip().startswith("#")
            ]
            if headings:
                print(f"[p.{pno}] {' | '.join(headings[:4])}")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        type=Path,
        default=SCRIPT_DIR.parent / "site" / "data" / "catalog.local.json",
        help="Catalog JSON used to validate source_id and page_count bounds",
    )
    parser.add_argument(
        "--shards-dir",
        type=Path,
        default=SCRIPT_DIR.parent / "data" / "private" / "shards",
        help="Directory containing per-book *.entries.jsonl shards",
    )
    parser.add_argument(
        "--validate-shard",
        type=Path,
        action="append",
        default=None,
        help="Validate one or more specific shard JSONL files without writing output",
    )
    parser.add_argument(
        "--seed-entries",
        type=Path,
        default=None,
        help="Optional seed entries JSON merged before per-book shards",
    )
    parser.add_argument(
        "--parsed-root",
        type=Path,
        default=None,
        help="Optional MinerU parsed directory for mechanical physical_page + anchor verification",
    )
    parser.add_argument(
        "--collation-jsonl",
        type=Path,
        default=None,
        help="Optional corpus_collation_checklist.jsonl path (auto-detected from data/private/collation if omitted)",
    )
    parser.add_argument(
        "--gazetteer",
        type=Path,
        default=None,
        help="Optional JSONL gazetteer overriding or extending scripts/places_registry.py",
    )
    parser.add_argument(
        "--no-collation",
        action="store_true",
        help="Disable automatic collation_notes attachment during shard merge",
    )
    parser.add_argument(
        "--photo-manifest",
        type=Path,
        default=None,
        help="Optional photo_manifest.jsonl path (auto-detected from data/private/photos if omitted)",
    )
    parser.add_argument(
        "--no-photos",
        action="store_true",
        help="Disable automatic approved photo asset injection during shard merge",
    )
    parser.add_argument(
        "--require-anchors",
        action="store_true",
        help="Require every shard citation to include a verbatim anchor verified against full.md",
    )
    parser.add_argument(
        "--keep-anchors",
        action="store_true",
        help="Keep citation.anchor in merged output JSON",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=SCRIPT_DIR.parent / "site" / "data" / "entries.local.json",
        help="Target local entries JSON path",
    )
    parser.add_argument(
        "--inspect-book",
        default=None,
        help="Print physical-page heading outline (or --keyword hits) for a ZQ-Sxxx volume",
    )
    parser.add_argument(
        "--keyword",
        default=None,
        help="Keyword filter when running with --inspect-book",
    )
    parser.add_argument(
        "--max-hits",
        type=int,
        default=80,
        help="Maximum matching pages printed with --inspect-book --keyword",
    )
    parser.add_argument(
        "--read-pages",
        default=None,
        help="Comma/range 1-based physical pages to print with --inspect-book (e.g. '6-12,25')",
    )
    args = parser.parse_args()

    if args.inspect_book:
        if args.parsed_root is None:
            print("ERROR: --inspect-book requires --parsed-root", file=sys.stderr)
            return 1
        return inspect_book(
            args.parsed_root,
            args.inspect_book,
            args.keyword,
            args.max_hits,
            args.read_pages,
        )

    if args.require_anchors and (not args.parsed_root or not args.parsed_root.is_dir()):
        parser.error("--require-anchors needs a readable --parsed-root")
    if not args.validate_shard and not args.shards_dir.is_dir():
        parser.error("--shards-dir does not exist")
    if args.gazetteer is None and DEFAULT_GAZETTEER.is_file():
        args.gazetteer = DEFAULT_GAZETTEER
    if not args.validate_shard and args.seed_entries is None and args.shards_dir.resolve() == (
            SCRIPT_DIR.parent / "data" / "private" / "shards").resolve():
        seed = SCRIPT_DIR.parent / "data" / "private" / "drive_mirror" / "research" / "首批知识条目草稿.json"
        if seed.is_file():
            args.seed_entries = seed
    for path in [args.gazetteer, args.seed_entries, args.collation_jsonl, args.photo_manifest, *(args.validate_shard or [])]:
        if path is not None and not path.is_file():
            parser.error(f"missing input file: {path}")
    if not args.catalog.is_file():
        print(f"ERROR: Catalog file not found: {args.catalog}", file=sys.stderr)
        return 1

    collation_path: Path | None = None
    if not args.no_collation and not args.validate_shard:
        collation_path = args.collation_jsonl or discover_default_collation_jsonl(SCRIPT_DIR.parent)

    photo_manifest_path: Path | None = None
    if not args.no_photos and not args.validate_shard:
        photo_manifest_path = args.photo_manifest or discover_default_photo_manifest(SCRIPT_DIR.parent)

    catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    payload, errors, stats = merge_shards(
        catalog=catalog,
        shards_dir=None if args.validate_shard else args.shards_dir,
        shard_files=args.validate_shard,
        seed_entries_path=None if args.validate_shard else args.seed_entries,
        parsed_root=args.parsed_root,
        collation_jsonl=collation_path,
        gazetteer_path=args.gazetteer,
        photo_manifest_path=photo_manifest_path,
        site_dir=SCRIPT_DIR.parent / "site",
        require_anchors=args.require_anchors,
        keep_anchors=args.keep_anchors,
    )
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    if args.validate_shard:
        print(
            f"OK: Validated {stats['total_entries']} entries across {stats['shard_files_count']} shard(s); "
            f"record_types={stats['record_types']}."
        )
        return 0

    if not stats["shard_files_count"] or not stats["total_entries"]:
        parser.error("no shard entries to merge")
    local_entries = SCRIPT_DIR.parent / "site" / "data" / "entries.local.json"
    if args.output.resolve() == local_entries.resolve() and local_entries.is_file():
        existing = json.loads(local_entries.read_text(encoding="utf-8-sig")).get("entries", [])
        lost = {item["entry_id"] for item in existing} - {item["entry_id"] for item in payload["entries"]}
        if lost:
            parser.error(f"refusing to drop {len(lost)} local entries. Check seed and shards or use a separate --output")
    _atomic_write_json(args.output, payload)
    print(
        f"Merged {stats['total_entries']} entries from {stats['shard_files_count']} shard(s) "
        f"covering {stats['sources_covered']} source(s) "
        f"(geocoded: {stats['entries_with_coordinates']}/{stats['total_entries']} across "
        f"{stats['unique_geocoded_places']} places, collation-linked: {stats['entries_with_collation_notes']}, "
        f"approved photos: {stats['approved_assets_attached']} on {stats['entries_with_assets']} entries, "
        f"canonical places: {stats['unique_canonical_places']}) -> {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
