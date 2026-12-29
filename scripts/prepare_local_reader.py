#!/usr/bin/env python3
"""Prepare the local reading edition without changing sources, reviews or public templates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from build_public import validate_photo
from curate_canonical_entries import (
    _load_collation_items, _project_public_collation_notes, read_canonical_records, trace_inline_citations,
)
from entry_bundle import has_linked_path, pack_entries, pack_parts, write_atomic
from georef_historic_map import haversine_km
from manage_photos import load_manifest, project_public_asset
from merge_entry_shards import _extract_pages_from_spec, build_collation_index, strip_internal_citation_fields
from places_registry import load_gazetteer_jsonl
from validate_public import validate

ROOT = Path(__file__).resolve().parents[1]


def reading_place(point: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], dict | None]:
    """Show the same provisional pin as the evidence layer. Retain the old point for comparison."""
    pid = point["place_id"]
    current = by_id.get(pid)
    if not current or point.get("verification_status") == "reviewed":
        return point, None
    if current["name"] != point["name"]:
        raise ValueError(f"{pid}: conflicting place names")
    previous = point.get("coordinates")
    coords = current.get("coordinates")
    if not previous or not coords:
        return point, None
    selected = {**current, "verification_status": point.get("verification_status", "pending_review")}
    if previous == coords:
        return selected, None
    return selected, {
        "place_id": pid, "name": point["name"], "coordinates": previous, "evidence": point["evidence"],
        "distance_km": round(haversine_km(*previous, *coords), 3),
    }


def checklist_excerpt(checklist: list[dict], indexed: set[tuple[str, int]]) -> tuple[list[dict], dict[str, bytes]]:
    """Preserve variant labels and page ranges but never copy source reports or paths."""
    records = []
    for item in checklist:
        record = {k: item[k] for k in ("id", "principle", "topic", "verification_status", "resolution_status")}
        variants = []
        for v in item["variants"]:
            citations = []
            for c in v["citations"]:
                sid, spec = c["source_id"], c["physical_pages"]
                pages = sorted(p for p in _extract_pages_from_spec(spec) if (sid, p) in indexed)
                citations.append({"source_id": sid, "physical_pages": spec, "indexed_pages": pages})
            variants.append({k: v[k] for k in ("label", "summary", "record_layer")} | {"citations": citations})
        records.append(record | {"variants": variants})
    return pack_parts("notes", records)


def verify_reader_files(folder: Path, expected: dict[str, bytes]) -> None:
    for name, blob in expected.items():
        path = folder / name
        if (has_linked_path(path) or not path.is_file() or path.stat().st_size != len(blob)
                or path.read_bytes() != blob):
            raise ValueError(f"{name}: missing or stale reading edition. Run prepare_local_reader.py to refresh.")


def prepare_reader(root: Path, *, check_only: bool = False, verify: bool = False) -> dict[str, int]:
    private = root / "data" / "private"
    site = root / "site"
    data = site / "data"
    catalog = json.loads((data / "catalog.local.json").read_text("utf-8-sig"))
    cards = json.loads((data / "entries.local.json").read_text("utf-8-sig"))["entries"]
    checklist_path = private / "collation" / "corpus_collation_checklist.jsonl"
    checklist = _load_collation_items(checklist_path)
    by_id = {c["id"]: c for c in checklist}
    if len(by_id) != len(checklist):
        raise ValueError("duplicate checklist IDs")
    indexed = set(build_collation_index(checklist_path)["by_page"])
    indexed.update((c["source_id"], c.get("physical_page", c.get("pdf_page")))
                   for card in cards for c in card["citations"])
    notes, note_files = checklist_excerpt(checklist, indexed)
    records, errors = read_canonical_records(private / "curated" / "canonical_entries.jsonl", cards, by_id)
    if errors:
        raise ValueError("\n".join(errors[:12]))

    places = load_gazetteer_jsonl(private / "places_gazetteer.jsonl")
    place_index = {v["place_id"]: v for v in places.values()}
    photos = {}
    for row in load_manifest(private / "photos" / "photo_manifest.jsonl"):
        asset = project_public_asset(row)
        if asset and asset["license"].strip().upper() != "GFDL":
            photos[asset["asset_id"]] = asset

    checked_photos: set[str] = set()
    withheld: set[str] = set()
    changed: set[str] = set()
    linked = pending = 0
    output: list[dict[str, Any]] = []
    for row in records:
        item = strip_internal_citation_fields(row)
        item["collation_notes"] = _project_public_collation_notes(
            row.get("collation_ids"), by_id, include_details=True, include_ids=True
        )
        context, missing = trace_inline_citations(row, by_id)
        item["citations"].extend(context)
        linked += len(context)
        pending += len(missing)
        item["places"] = []
        alternatives = []
        for point in row["places"]:
            selected, alternate = reading_place(point, place_index)
            item["places"].append(selected)
            if alternate:
                alternatives.append(alternate)
                changed.add(alternate["place_id"])
        item["local_review"] = {"unlinked": missing, "alternatives": alternatives, "withheld": []}
        if notes:
            item["local_review"]["checklist"] = notes
        item["assets"] = []
        for ref in row.get("assets", []):
            aid = ref["asset_id"]
            if aid not in photos:
                withheld.add(aid)
                item["local_review"]["withheld"].append(aid)
                continue
            photo = photos[aid]
            if ref.get("sha256") != photo["sha256"]:
                raise ValueError(f"{aid}: curated image changed since it was selected")
            if aid not in checked_photos:
                file = site / photo["path"]
                if has_linked_path(file) or file.parent != site / "assets" / "photos":
                    raise ValueError(f"{aid}: unexpected photo path")
                raw = file.read_bytes()
                issues = validate_photo(photo, raw)
                if issues:
                    raise ValueError("; ".join(issues))
                checked_photos.add(aid)
            item["assets"].append(photo)
        output.append(item)

    payload = {"schema_version": 1, "entries": output}
    errors = validate(catalog, payload)
    if errors:
        raise ValueError("\n".join(errors[:12]))
    folder = site / "local" / "reading"
    files = note_files | pack_entries(payload, split=True)
    if verify:
        verify_reader_files(folder, files)
    elif not check_only:
        for name, blob in files.items():
            write_atomic(folder / name, blob)
    return {
        "entries": len(output), "pending_review": sum(e["verification_status"] != "reviewed" for e in output),
        "context_citations": linked, "unlinked_citations": pending, "alternative_places": len(changed),
        "available_photos": len(checked_photos), "withheld_photos": len(withheld),
        "notes": len(checklist), "variants": sum(len(n["variants"]) for n in checklist),
        "files": len(files), "bytes": sum(map(len, files.values())),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check dependencies without writing the local edition")
    mode.add_argument("--verify", action="store_true", help="Compare the current export with the private inputs without writing")
    args = parser.parse_args()
    try:
        report = prepare_reader(ROOT, check_only=args.check, verify=args.verify)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
