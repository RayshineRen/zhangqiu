#!/usr/bin/env python3
"""Curate Tier-2 canonical entries from Tier-1 evidence shards and compile approved public entries."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_topic_pack import (  # noqa: E402
    score_entry_for_topic,
    select_relevant_collations,
)
from entity_aliases import (  # noqa: E402
    CANONICAL_PLACE_ALIASES,
    canonicalize_places,
    expand_topic_terms,
)
from merge_entry_shards import (  # noqa: E402
    ALLOWED_RECORD_TYPES,
    ALLOWED_STATUSES,
    ALLOWED_TIME_PRECISIONS,
    ALLOWED_VERIFICATION_STATUSES,
    ENTRY_ID_RE,
    _check_private_leaks,
    _extract_pages_from_spec,
    _is_card_actionable_collation,
    _is_int,
    _summarize_collation_note,
    discover_default_collation_jsonl,
    load_shard_jsonl,
    strip_internal_citation_fields,
)
from entry_bundle import pack_entries, write_entries  # noqa: E402
from places_registry import (  # noqa: E402
    ALLOWED_PRECISIONS,
    DEFAULT_GAZETTEER,
    MACRO_UNPINNED_PLACES,
    load_gazetteer_jsonl,
    resolve_entry_places,
)
from validate_public import PUBLIC_WGS84_BOUNDS, validate as validate_public_data  # noqa: E402


def _compute_span_years(start_year: Any, end_year: Any) -> int | None:
    if not _is_int(start_year) or not _is_int(end_year):
        return None
    if start_year < 0 < end_year:
        return abs(start_year) + end_year - 1
    return end_year - start_year


def _load_collation_items(collation_jsonl: Path | None) -> list[dict[str, Any]]:
    if collation_jsonl is None or not collation_jsonl.is_file():
        return []
    items: list[dict[str, Any]] = []
    for raw_line in collation_jsonl.read_text(encoding="utf-8-sig").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if isinstance(obj, dict) and obj.get("id"):
            items.append(obj)
    return items

DEFAULT_ENTRIES_LOCAL = ROOT / "site" / "data" / "entries.local.json"
DEFAULT_CATALOG_LOCAL = ROOT / "site" / "data" / "catalog.local.json"
DEFAULT_PUBLIC_CATALOG = ROOT / "site" / "data" / "catalog.json"
DEFAULT_PUBLIC_ENTRIES = ROOT / "data" / "private" / "public-edition" / "data" / "entries.json"
DEFAULT_CURATED_JSONL = ROOT / "data" / "private" / "curated" / "canonical_entries.jsonl"

COLLATION_ID_RE = re.compile(r"^ZQ-CL-(?:EXAMPLE-)?\d{3,4}$")


def _atomic_write_text(path: Path, text: str) -> None:
    if path.exists() and path.is_symlink():
        raise ValueError(f"Refusing symlink target: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        fp.write(text)
    tmp.replace(path)


def _slugify_ascii(text: str, prefix: str = "canonical") -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(ascii_part) >= 3:
        return f"{prefix}-{ascii_part}"[:64].rstrip("-")
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}-{digest}"


def _entry_sources(entry: dict[str, Any]) -> set[str]:
    return {
        str(cit["source_id"])
        for cit in entry.get("citations", [])
        if isinstance(cit, dict) and cit.get("source_id")
    }


def discover_clusters(
    entries: list[dict[str, Any]],
    *,
    min_sources: int = 2,
    min_entries: int = 2,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Group Tier-1 evidence cards by canonical place to surface multi-source curation candidates."""
    by_place: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        places = entry.get("canonical_places")
        if not places:
            places, _ = canonicalize_places(entry.get("place_names") or [])
        for place in places:
            if place == "章丘":
                continue
            by_place[place].append(entry)

    clusters: list[dict[str, Any]] = []
    for place, group in by_place.items():
        sources = sorted({sid for e in group for sid in _entry_sources(e)})
        if len(sources) < min_sources or len(group) < min_entries:
            continue
        years = [
            y
            for e in group
            for y in (e.get("start_year"), e.get("end_year"))
            if _is_int(y)
        ]
        collation_ids = sorted(
            {
                note["id"]
                for e in group
                for note in (e.get("collation_notes") or [])
                if isinstance(note, dict) and note.get("id")
            }
        )
        rec_types = Counter(e.get("record_type", "unknown") for e in group)
        clusters.append(
            {
                "cluster": place,
                "entry_count": len(group),
                "source_count": len(sources),
                "sources": sources,
                "year_span": [min(years), max(years)] if years else None,
                "record_types": dict(rec_types),
                "collation_ids": collation_ids,
                "sample_entry_ids": [e.get("entry_id") for e in group[:6] if e.get("entry_id")],
            }
        )

    clusters.sort(key=lambda c: (-c["source_count"], -c["entry_count"], c["cluster"]))
    return clusters[: max(1, limit)]


def scaffold_canonical_entry(
    topic: str,
    *,
    entries: list[dict[str, Any]],
    collation_items: list[dict[str, Any]] | None = None,
    entry_id: str | None = None,
    max_evidence: int = 12,
    gazetteer: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble a Tier-2 canonical entry draft skeleton from matching Tier-1 evidence cards."""
    strict_terms = expand_topic_terms(topic, include_thematic_cluster=False)
    all_terms = expand_topic_terms(topic, include_thematic_cluster=True)
    cluster_terms = [t for t in all_terms if t not in strict_terms]
    scored_entries: list[tuple[int, dict[str, Any]]] = []
    for entry in entries:
        sc = score_entry_for_topic(entry, strict_terms, cluster_terms)
        if sc > 0:
            scored_entries.append((sc, entry))
    scored_entries.sort(
        key=lambda item: (
            -item[0],
            item[1].get("start_year") if _is_int(item[1].get("start_year")) else 99999,
            str(item[1].get("entry_id") or ""),
        )
    )
    selected = [e for _, e in scored_entries[: max(1, max_evidence)]]
    if not selected:
        raise ValueError(f"No matching Tier-1 evidence entries found for topic: {topic!r}")

    evidence_ids = [str(e["entry_id"]) for e in selected if e.get("entry_id")]
    distinct_sources = sorted({sid for e in selected for sid in _entry_sources(e)})

    type_counts = Counter(str(e.get("type") or "综合专题") for e in selected)
    dominant_type = type_counts.most_common(1)[0][0]
    rec_types = Counter(str(e.get("record_type") or "historical_record") for e in selected)
    record_type = "historical_record" if rec_types.get("historical_record") else rec_types.most_common(1)[0][0]

    starts = [e["start_year"] for e in selected if _is_int(e.get("start_year"))]
    ends = [e["end_year"] for e in selected if _is_int(e.get("end_year"))]
    all_years = starts + ends
    start_year = min(all_years) if all_years else None
    end_year = max(all_years) if all_years else None
    if start_year is not None and end_year is not None:
        time_precision = "year" if start_year == end_year else "range"
        def _fmt_y(y: int) -> str:
            return f"公元前{abs(y)}年" if y < 0 else f"{y}年"
        time_label = _fmt_y(start_year) if start_year == end_year else f"{_fmt_y(start_year)}至{_fmt_y(end_year)}"
    else:
        time_precision = "unknown"
        time_label = "跨时期待核"

    raw_place_names: list[str] = []
    for e in selected:
        for pn in e.get("place_names") or []:
            if isinstance(pn, str) and pn.strip() and pn.strip() not in raw_place_names:
                raw_place_names.append(pn.strip())
    if not raw_place_names:
        raw_place_names = [topic]
    canon_places, _ = canonicalize_places(raw_place_names)
    if not canon_places:
        canon_places = [topic]

    resolved_places = resolve_entry_places(raw_place_names, canon_places, gazetteer_overrides=gazetteer)
    place_stubs: list[dict[str, Any]] = []
    covered_names: set[str] = set()
    for rp in resolved_places[:6]:
        place_stubs.append(rp)
        covered_names.add(str(rp.get("name") or ""))
        for al in rp.get("aliases") or []:
            covered_names.add(str(al))
    for place in canon_places[:6]:
        if place in MACRO_UNPINNED_PLACES or place in covered_names:
            continue
        if any(
            place != c and len(c) >= 2 and place.endswith(c) and any(place.startswith(t) and t != c for t in covered_names)
            for c in covered_names
        ):
            continue
        if len(place_stubs) >= 6:
            break
        aliases = [a for a in CANONICAL_PLACE_ALIASES.get(place, ()) if a != place]
        place_stubs.append(
            {
                "place_id": _slugify_ascii(place, prefix="place"),
                "name": place,
                "aliases": aliases,
                "coordinates": None,
                "crs": "WGS84",
                "precision": None,
                "evidence": "待核对官方测绘或地方志坐标后再填经纬度",
                "verification_status": "pending_review",
            }
        )

    # Deduplicated citations across selected Tier-1 cards (internal anchors stripped)
    seen_cits: set[tuple[str, int]] = set()
    citations: list[dict[str, Any]] = []
    for e in selected:
        cleaned = strip_internal_citation_fields(e, keep_anchors=False)
        for cit in cleaned.get("citations", []):
            if not isinstance(cit, dict):
                continue
            sid = cit.get("source_id")
            pg = cit.get("physical_page")
            if not isinstance(sid, str) or not _is_int(pg):
                continue
            key = (sid, pg)
            if key in seen_cits:
                continue
            seen_cits.add(key)
            cit_obj: dict[str, Any] = {
                "source_id": sid,
                "physical_page": pg,
                "printed_page": cit.get("printed_page"),
            }
            if cit.get("section"):
                cit_obj["section"] = cit["section"]
            if cit.get("anchor_kind") == "image":
                cit_obj["anchor_kind"] = "image"
            citations.append(cit_obj)

    collation_ids: set[str] = set()
    for e in selected:
        for note in e.get("collation_notes") or []:
            if isinstance(note, dict) and isinstance(note.get("id"), str):
                collation_ids.add(note["id"])
    if collation_items:
        for item in select_relevant_collations(collation_items, selected, all_terms):
            if isinstance(item.get("id"), str):
                collation_ids.add(item["id"])

    uncertainties: list[str] = [
        "跨卷策展总条目草稿：尚待人工统稿、原书影像/坐标核验及公开授权审查，严禁直接置为 published。"
    ]
    for e in selected:
        for u in e.get("uncertainties") or []:
            if isinstance(u, str) and u.strip() and u.strip() not in uncertainties and len(uncertainties) < 8:
                uncertainties.append(u.strip())

    body_lines = [
        f"本条目由 {len(selected)} 条 Tier-1 证据卡片（覆盖 {', '.join(distinct_sources)}）聚合生成草稿骨架，待人工综合改写："
    ]
    for idx, e in enumerate(selected, 1):
        c_refs = ", ".join(
            f"{c['source_id']} p.{c['physical_page']}"
            for c in e.get("citations", [])
            if isinstance(c, dict) and c.get("source_id") and c.get("physical_page")
        )
        body_lines.append(f"{idx}. [{e.get('entry_id')}] {e.get('title')}（{c_refs}）：{e.get('summary')}")

    inherited_assets: list[dict[str, Any]] = []
    seen_asset_keys: set[str] = set()
    for e in selected:
        for asset in e.get("assets") or []:
            if not isinstance(asset, dict) or asset.get("public_status") != "approved":
                continue
            akey = str(asset.get("asset_id") or asset.get("path") or "")
            if akey and akey in seen_asset_keys:
                continue
            if akey:
                seen_asset_keys.add(akey)
            inherited_assets.append(dict(asset))

    canonical_id = entry_id or _slugify_ascii(topic, prefix="canonical")
    return {
        "schema_version": 1,
        "entry_id": canonical_id,
        "title": f"{topic}（跨卷策展草稿）",
        "summary": f"综合 {len(distinct_sources)} 部文献（{len(selected)} 条书证卡片）整理关于「{topic}」的跨卷总条目草稿，待人工核校与定稿。",
        "body": "\n".join(body_lines),
        "type": dominant_type,
        "record_type": record_type,
        "status": "draft",
        "verification_status": "pending_review",
        "time_label": time_label,
        "start_year": start_year,
        "end_year": end_year,
        "span_years": _compute_span_years(start_year, end_year),
        "time_precision": time_precision,
        "place_names": raw_place_names[:10],
        "canonical_places": canon_places,
        "places": place_stubs,
        "evidence_entry_ids": evidence_ids,
        "collation_ids": sorted(collation_ids),
        "citations": citations,
        "uncertainties": uncertainties,
        "assets": inherited_assets,
    }


def validate_canonical_record(entry: Any, *, line_no: int) -> list[str]:
    prefix = f"line {line_no}"
    if not isinstance(entry, dict):
        return [f"{prefix}: canonical entry must be a JSON object"]
    eid = entry.get("entry_id")
    if isinstance(eid, str) and eid:
        prefix = f"line {line_no} ({eid})"

    errors: list[str] = []
    if not isinstance(eid, str) or not ENTRY_ID_RE.match(eid):
        errors.append(f"{prefix}: entry_id must match {ENTRY_ID_RE.pattern}")

    for field in ("title", "summary", "type", "time_label"):
        val = entry.get(field)
        if not isinstance(val, str) or len(val.strip()) < 2:
            errors.append(f"{prefix}: '{field}' must be a non-empty string")

    if entry.get("body") is not None and not isinstance(entry["body"], str):
        errors.append(f"{prefix}: body must be text")
    if entry.get("record_type") not in ALLOWED_RECORD_TYPES:
        errors.append(f"{prefix}: invalid record_type {entry.get('record_type')!r}")
    if entry.get("status") not in ALLOWED_STATUSES:
        errors.append(f"{prefix}: invalid status {entry.get('status')!r}")
    if entry.get("verification_status") not in ALLOWED_VERIFICATION_STATUSES:
        errors.append(f"{prefix}: invalid verification_status {entry.get('verification_status')!r}")
    if entry.get("time_precision") not in ALLOWED_TIME_PRECISIONS:
        errors.append(f"{prefix}: invalid time_precision {entry.get('time_precision')!r}")

    if entry.get("status") == "published" and (
            "（跨卷策展草稿）" in str(entry.get("title")) or "聚合生成草稿骨架" in str(entry.get("body"))
            or "严禁直接置为 published" in str(entry.get("uncertainties"))):
        errors.append(f"{prefix}: unedited draft scaffold cannot be published")

    if entry.get("status") == "published" and entry.get("verification_status") != "reviewed":
        errors.append(f"{prefix}: published canonical entry must have verification_status='reviewed'")

    start_year = entry.get("start_year")
    end_year = entry.get("end_year")
    for fname, val in (("start_year", start_year), ("end_year", end_year)):
        if val is not None and not _is_int(val):
            errors.append(f"{prefix}: {fname} must be integer or null")
        elif val == 0:
            errors.append(f"{prefix}: {fname} cannot be 0 (no historical year zero)")
    if _is_int(start_year) and _is_int(end_year) and start_year > end_year:
        errors.append(f"{prefix}: start_year ({start_year}) > end_year ({end_year})")

    ev_ids = entry.get("evidence_entry_ids")
    if not isinstance(ev_ids, list) or not ev_ids or any(not isinstance(x, str) or not x.strip() for x in ev_ids):
        errors.append(f"{prefix}: evidence_entry_ids must be a non-empty list of Tier-1 entry_id strings")

    cl_ids = entry.get("collation_ids", [])
    if not isinstance(cl_ids, list) or any(
        not isinstance(x, str) or not COLLATION_ID_RE.match(x) for x in cl_ids
    ):
        errors.append(f"{prefix}: collation_ids must be a list of ZQ-CL-xxx(x) IDs")

    places = entry.get("places")
    if not isinstance(places, list):
        errors.append(f"{prefix}: places must be a list")
    else:
        seen_places = set()
        for idx, pl in enumerate(places):
            if not isinstance(pl, dict):
                errors.append(f"{prefix}: places[{idx}] must be an object")
                continue
            pid = pl.get("place_id")
            if not isinstance(pid, str) or not pid.strip() or pid in seen_places:
                errors.append(f"{prefix}: places[{idx}] must have a unique place_id")
            else:
                seen_places.add(pid)
            if re.fullmatch(r"zq-place-\d+", str(pl.get("place_id", ""))):
                errors.append(f"{prefix}: places[{idx}] uses a numeric reference ID")
            coords = pl.get("coordinates")
            if coords is not None:
                west, east, south, north = PUBLIC_WGS84_BOUNDS
                if (
                    not isinstance(coords, list)
                    or len(coords) != 2
                    or any(type(v) not in (int, float) for v in coords)
                    or not (west <= coords[0] <= east and south <= coords[1] <= north)
                ):
                    errors.append(f"{prefix}: places[{idx}].coordinates must be [lon, lat] within Zhangqiu WGS84 bounds")
                if pl.get("crs") != "WGS84":
                    errors.append(f"{prefix}: places[{idx}].crs must be 'WGS84' when coordinates are set")
                if pl.get("precision") not in ALLOWED_PRECISIONS:
                    errors.append(
                        f"{prefix}: places[{idx}].precision must be one of {sorted(ALLOWED_PRECISIONS)} when coordinates are set"
                    )
                if not isinstance(pl.get("evidence"), str) or not pl["evidence"].strip():
                    errors.append(f"{prefix}: places[{idx}] coordinates require non-empty evidence")
                if entry.get("status") == "published" and pl.get("verification_status") != "reviewed":
                    errors.append(
                        f"{prefix}: published entry places[{idx}] with coordinates must have verification_status='reviewed'"
                    )

    citations = entry.get("citations")
    if not isinstance(citations, list) or (entry.get("status") == "published" and not citations):
        errors.append(f"{prefix}: citations must be a list (non-empty for published entries)")

    assets = entry.get("assets", [])
    if not isinstance(assets, list):
        errors.append(f"{prefix}: assets must be a list")
        assets = []
    for idx, asset in enumerate(assets):
        if not isinstance(asset, dict):
            errors.append(f"{prefix}: assets[{idx}] must be an object")
            continue
        if entry.get("status") == "published" and asset.get("public_status") != "approved":
            errors.append(f"{prefix}: published entry cannot reference unapproved asset assets[{idx}]")
        raw_path = asset.get("path")
        if isinstance(raw_path, str) and raw_path.strip():
            rel_p = PurePosixPath(raw_path.replace("\\", "/"))
            if rel_p.is_absolute() or ".." in rel_p.parts or (
                entry.get("status") == "published" and (not rel_p.parts or rel_p.parts[0] != "assets")
            ):
                errors.append(f"{prefix}: assets[{idx}].path must stay under 'assets/' (got {raw_path!r})")
        errors.extend(_check_private_leaks(asset, f"{prefix}: assets[{idx}]"))

    errors.extend(_check_private_leaks(entry, prefix))
    return errors


def _project_public_collation_notes(
    collation_ids: list[str] | None,
    collation_by_id: dict[str, dict[str, Any]],
    *, include_details: bool = False, include_ids: bool = False,
) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cid in collation_ids or []:
        if not isinstance(cid, str) or cid in seen:
            continue
        item = collation_by_id.get(cid)
        if not item or not _is_card_actionable_collation(item):
            continue
        seen.add(cid)
        summarized = _summarize_collation_note(item, "curated")
        warning = str(summarized.get("warning") or "").strip()
        topic = summarized["topic"]
        if not include_details:
            topic = {"P1": "校勘提示", "P2": "记载有异", "P3": "来源可能重收"}[summarized["principle"]]
            warning = "待核原书影像" if "待核原书影像" in warning else ""
        note: dict[str, Any] = {
            "principle": summarized["principle"],
            "topic": topic,
            "warning": warning,
        }
        if include_ids:
            note["id"] = summarized["id"]
        notes.append(note)
    return notes


INLINE_REFERENCE = re.compile(r"(ZQ-S\d{3})\s*p\.\s*(\d{1,4})(?!\d)", re.I)


def trace_inline_citations(
    entry: dict[str, Any], collation_by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Separate references to variant pages from direct card evidence and missing links."""
    direct = {(cit["source_id"], cit["physical_page"]) for cit in entry["citations"]}
    inline = {(sid.upper(), int(n)) for key in ("summary", "body")
              for sid, n in INLINE_REFERENCE.findall(entry.get(key) or "")}
    linked: dict[tuple[str, int], set[str]] = defaultdict(set)
    for cid in entry.get("collation_ids", []):
        for variant in collation_by_id[cid].get("variants", []):
            for ref in variant.get("citations", []):
                for page in _extract_pages_from_spec(ref.get("physical_pages"), max_span=9999):
                    linked[(ref.get("source_id"), page)].add(cid)
    context, missing = [], []
    for sid, page in sorted(inline - direct):
        pointer = {"source_id": sid, "physical_page": page, "printed_page": None}
        if (sid, page) in linked:
            context.append({**pointer, "basis": "collation", "references": sorted(linked[(sid, page)])})
        else:
            missing.append(pointer)
    return context, missing


def read_canonical_records(
    curated_jsonl: Path,
    evidence: list[dict[str, Any]],
    collation_by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Check that every curated reference can be followed back to its evidence."""
    rows, errors = load_shard_jsonl(curated_jsonl)
    cards: dict[str, set[tuple[str, int]]] = {}
    for card in evidence:
        if not isinstance(card, dict) or not isinstance(card.get("entry_id"), str):
            errors.append("invalid Tier-1 card in evidence index")
            continue
        eid = card["entry_id"]
        if eid in cards:
            errors.append(f"duplicate Tier-1 card {eid!r}")
        cards[eid] = {
            (c["source_id"], c["physical_page"])
            for c in card.get("citations", [])
            if isinstance(c, dict) and isinstance(c.get("source_id"), str) and _is_int(c.get("physical_page"))
        }

    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        issues = validate_canonical_record(row, line_no=n)
        if issues:
            errors.extend(issues)
            continue
        eid = row["entry_id"]
        if eid in seen:
            errors.append(f"{curated_jsonl.name}:{n}: duplicate entry_id {eid!r}")
        seen.add(eid)
        pages: set[tuple[str, int]] = set()
        for ref in row["evidence_entry_ids"]:
            if ref not in cards:
                errors.append(f"{eid}: unknown Tier-1 evidence {ref!r}")
            else:
                pages.update(cards[ref])
        for cid in row.get("collation_ids", []):
            if cid not in collation_by_id:
                errors.append(f"{eid}: unknown collation {cid!r}")
        for idx, cit in enumerate(row["citations"]):
            if (not isinstance(cit, dict) or not isinstance(cit.get("source_id"), str)
                    or not _is_int(cit.get("physical_page"))
                    or (cit["source_id"], cit["physical_page"]) not in pages):
                errors.append(f"{eid}: citations[{idx}] page not supported by cited Tier-1 evidence")
    return rows, errors


PUBLIC_ARTICLE_FIELDS = {
    "schema_version", "entry_id", "title", "summary", "body", "type", "record_type", "status",
    "verification_status", "time_label", "start_year", "end_year", "time_precision", "place_names",
    "canonical_places", "search_aliases", "tags", "uncertainties",
}
PUBLIC_CHILD_FIELDS = {
    "citations": {"source_id", "physical_page", "printed_page", "section", "public_url", "anchor_kind"},
    "places": {"place_id", "name", "aliases", "category", "township", "coordinates", "crs", "precision",
               "evidence", "verification_status"},
    "assets": {"asset_id", "sha256", "path", "roles", "public_status", "title", "caption", "captured_year",
               "time_label", "place_id", "place_name", "license", "attribution", "height", "width", "public_url"},
}


def _public_record(record: dict[str, Any]) -> dict[str, Any]:
    data = {k: v for k, v in record.items() if k in PUBLIC_ARTICLE_FIELDS}
    for field, allowed in PUBLIC_CHILD_FIELDS.items():
        data[field] = [{k: v for k, v in child.items() if k in allowed} for child in record.get(field, [])]
    return data


def compile_public_entries(
    *,
    curated_jsonl: Path,
    public_catalog: dict[str, Any],
    collation_items: list[dict[str, Any]] | None = None,
    evidence: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, int]]:
    """Validate canonical articles and compile published+reviewed entries for a separate edition."""
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    collation_by_id = {}
    for item in collation_items or []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            errors.append("invalid collation record")
        elif item["id"] in collation_by_id:
            errors.append("duplicate collation record")
        else:
            collation_by_id[item["id"]] = item

    if curated_jsonl.is_file():
        records, issues = read_canonical_records(curated_jsonl, evidence or [], collation_by_id)
        errors.extend(issues)
        if errors:
            return {"schema_version": 1, "entries": []}, errors, {
                "curated_total": len(records), "published_compiled": 0, "skipped_non_public": 0,
            }

    published_entries: list[dict[str, Any]] = []
    skipped_unapproved = 0
    for rec in records:
        if rec.get("status") == "published" and rec.get("verification_status") == "reviewed":
            cleaned = _public_record(rec)
            span = _compute_span_years(cleaned.get("start_year"), cleaned.get("end_year"))
            if span is not None:
                cleaned["span_years"] = span
            context, missing = trace_inline_citations(rec, collation_by_id)
            if missing:
                errors.append(f"{rec['entry_id']}: {len(missing)} unlinked in-text citations")
            cleaned["citations"].extend(context)
            projected = _project_public_collation_notes(rec.get("collation_ids"), collation_by_id)
            if projected:
                cleaned["collation_notes"] = projected
            published_entries.append(cleaned)
        else:
            skipped_unapproved += 1

    payload: dict[str, Any] = {
        "schema_version": 1,
        "entries": published_entries,
    }
    errors.extend(validate_public_data(public_catalog, payload, public_only=True))
    stats = {
        "curated_total": len(records),
        "published_compiled": len(published_entries),
        "skipped_non_public": skipped_unapproved,
    }
    return payload, errors, stats


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--discover-clusters",
        action="store_true",
        help="List multi-source canonical place clusters ready for Tier-2 curation",
    )
    mode.add_argument(
        "--scaffold",
        metavar="TOPIC",
        help="Generate a Tier-2 canonical entry draft skeleton for TOPIC from Tier-1 evidence cards",
    )
    mode.add_argument(
        "--compile-public",
        action="store_true",
        help="Validate curated canonical JSONL and compile published+reviewed entries into site/data/entries.json",
    )

    parser.add_argument("--entries", type=Path, default=DEFAULT_ENTRIES_LOCAL, help="Tier-1 merged entries.local.json")
    parser.add_argument("--collation-jsonl", type=Path, default=None, help="Collation checklist JSONL")
    parser.add_argument("--min-sources", type=int, default=2, help="Min distinct sources for --discover-clusters")
    parser.add_argument("--min-entries", type=int, default=2, help="Min Tier-1 cards for --discover-clusters")
    parser.add_argument("--limit", type=int, default=25, help="Max clusters to print")
    parser.add_argument("--json", action="store_true", help="Output JSON in --discover-clusters mode")

    parser.add_argument("--entry-id", default=None, help="Explicit entry_id for --scaffold")
    parser.add_argument("--gazetteer", type=Path, help="Local place overrides for --scaffold")
    parser.add_argument("--max-evidence", type=int, default=12, help="Max Tier-1 cards to pull into --scaffold")
    parser.add_argument("--curated", type=Path, default=DEFAULT_CURATED_JSONL, help="Tier-2 curated JSONL path")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_PUBLIC_CATALOG, help="Public catalog.json for --compile-public")
    parser.add_argument("--output", type=Path, default=None, help="Output file path (JSONL append for --scaffold; JSON for --compile-public)")
    parser.add_argument("--dry-run", action="store_true", help="Validate without writing output file")
    args = parser.parse_args(argv)

    if args.discover_clusters:
        if not args.entries.is_file():
            print(f"ERROR: entries file not found: {args.entries}", file=sys.stderr)
            return 1
        data = json.loads(args.entries.read_text(encoding="utf-8-sig"))
        clusters = discover_clusters(
            data.get("entries", []),
            min_sources=args.min_sources,
            min_entries=args.min_entries,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps(clusters, ensure_ascii=False, indent=2))
            return 0
        print(f"Discovered {len(clusters)} multi-source curation clusters (min_sources={args.min_sources}, min_entries={args.min_entries}):")
        for idx, c in enumerate(clusters, 1):
            span = f"{c['year_span'][0]}..{c['year_span'][1]}" if c["year_span"] else "年代待考"
            cl_note = f", collation={len(c['collation_ids'])}" if c["collation_ids"] else ""
            print(
                f"  {idx:2d}. {c['cluster']} — {c['entry_count']} cards across {c['source_count']} books "
                f"({span}{cl_note}) [{', '.join(c['sources'][:5])}{'...' if len(c['sources']) > 5 else ''}]"
            )
        return 0

    if args.scaffold:
        if not args.entries.is_file():
            print(f"ERROR: entries file not found: {args.entries}", file=sys.stderr)
            return 1
        data = json.loads(args.entries.read_text(encoding="utf-8-sig"))
        collation_path = args.collation_jsonl or discover_default_collation_jsonl(ROOT)
        collation_items = _load_collation_items(collation_path)
        try:
            gazetteer = args.gazetteer or (DEFAULT_GAZETTEER if DEFAULT_GAZETTEER.is_file() else None)
            draft = scaffold_canonical_entry(
                args.scaffold,
                entries=data.get("entries", []),
                collation_items=collation_items,
                entry_id=args.entry_id,
                max_evidence=args.max_evidence,
                gazetteer=load_gazetteer_jsonl(gazetteer) if gazetteer else None,
            )
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

        errs = validate_canonical_record(draft, line_no=1)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1

        if args.output and not args.dry_run:
            existing_lines: list[str] = []
            if args.output.is_file():
                for line in args.output.read_text(encoding="utf-8-sig").splitlines():
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if obj.get("entry_id") == draft["entry_id"]:
                        print(f"ERROR: entry_id {draft['entry_id']!r} already exists in {args.output}", file=sys.stderr)
                        return 1
                    existing_lines.append(line.strip())
            existing_lines.append(json.dumps(draft, ensure_ascii=False))
            _atomic_write_text(args.output, "\n".join(existing_lines) + "\n")
            print(
                f"Appended Tier-2 draft {draft['entry_id']} ({len(draft['evidence_entry_ids'])} evidence cards) -> {args.output}"
            )
        else:
            print(json.dumps(draft, ensure_ascii=False, indent=2))
        return 0

    # --compile-public
    if not args.catalog.is_file():
        print(f"ERROR: public catalog not found: {args.catalog}", file=sys.stderr)
        return 1
    if not args.curated.is_file() or not args.entries.is_file():
        parser.error("public compilation requires both --curated and --entries")
    if args.collation_jsonl and not args.collation_jsonl.is_file():
        parser.error("--collation-jsonl does not exist")
    public_catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    evidence = json.loads(args.entries.read_text(encoding="utf-8-sig"))["entries"]
    collation_path = args.collation_jsonl or discover_default_collation_jsonl(ROOT)
    collation_items = _load_collation_items(collation_path)
    payload, errors, stats = compile_public_entries(
        curated_jsonl=args.curated,
        public_catalog=public_catalog,
        evidence=evidence,
        collation_items=collation_items,
    )
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    out_path = args.output or DEFAULT_PUBLIC_ENTRIES
    if not args.dry_run:
        if out_path.resolve().is_relative_to((ROOT / "site").resolve()):
            parser.error("keep the site template empty, use --output <edition>/data/entries.json or --dry-run")
        if out_path.resolve() in {p.resolve() for p in (args.catalog, args.curated, args.entries, collation_path) if p}:
            parser.error("public output cannot replace its input files")
    try:
        if args.dry_run:
            pack_entries(payload)
        else:
            write_entries(out_path, payload)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(
        f"Compiled public entries ({'dry-run' if args.dry_run else out_path}): "
        f"curated_total={stats['curated_total']}, published={stats['published_compiled']}, "
        f"skipped_non_public={stats['skipped_non_public']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
