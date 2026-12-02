#!/usr/bin/env python3
"""Build an explicit public-only file set. This does not deploy or publish anything."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from validate_collation_checklist import CANONICAL_BOOK_SLUGS, DRIVE_ID_RE  # noqa: E402
from validate_public import validate, validate_eras  # noqa: E402

CORE_FILES = ("index.html", "data/catalog.json", "data/entries.json")
PRIVATE_KEYS = {
    "drive_file_id",
    "drive_url",
    "local_path",
    "original_filename",
    "access_token",
    "refresh_token",
}
FORBIDDEN_ASSET_SUFFIXES = {".pdf", ".zip", ".onnx", ".traineddata", ".pem", ".key", ".sqlite", ".sqlite3"}
VALID_GEOJSON_TYPES = {"FeatureCollection", "Feature", "GeometryCollection"}


def _check_no_private_metadata(obj: Any, label: str) -> list[str]:
    errors: list[str] = []
    serialized = json.dumps(obj, ensure_ascii=False)
    allowed_slugs = set(CANONICAL_BOOK_SLUGS.values())
    for token in DRIVE_ID_RE.findall(serialized):
        if token not in allowed_slugs:
            errors.append(f"{label}: suspected private Drive ID '{token}'")

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k in PRIVATE_KEYS:
                    errors.append(f"{label}: forbidden private key '{k}'")
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(obj)
    return errors


def _collect_allowlisted_files(site: Path, entries: dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    selected: list[str] = []
    seen: set[str] = set()

    def _add(rel_posix: str) -> None:
        if rel_posix not in seen:
            seen.add(rel_posix)
            selected.append(rel_posix)

    for name in CORE_FILES:
        src = site / name
        if not src.exists():
            errors.append(f"missing required public file: {name}")
        else:
            _add(name)

    # Modular frontend CSS/JS at site root or site/{css,js}/
    for base_rel in ("", "css", "js"):
        base_dir = site / base_rel if base_rel else site
        if not base_dir.is_dir():
            continue
        for child in sorted(base_dir.iterdir(), key=lambda p: p.name):
            if not child.is_file():
                continue
            if child.suffix.lower() not in {".css", ".js"}:
                continue
            if ".local." in child.name.lower():
                continue
            rel = PurePosixPath(base_rel, child.name).as_posix() if base_rel else child.name
            _add(rel)

    # Optional validated eras metadata under site/data/eras.json
    eras_path = site / "data" / "eras.json"
    if eras_path.exists():
        rel = "data/eras.json"
        if eras_path.is_symlink():
            errors.append(f"symlink source not permitted: {rel}")
        elif eras_path.is_file():
            try:
                eras_obj = json.loads(eras_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"{rel}: invalid JSON: {exc}")
            else:
                errors.extend(_check_no_private_metadata(eras_obj, rel))
                errors.extend(validate_eras(eras_obj))
                _add(rel)

    # Optional validated GeoJSON layers under site/layers/*.geojson
    layers_dir = site / "layers"
    if layers_dir.is_dir():
        for child in sorted(layers_dir.iterdir(), key=lambda p: p.name):
            if not child.is_file() or child.suffix.lower() != ".geojson":
                continue
            rel = PurePosixPath("layers", child.name).as_posix()
            if child.is_symlink():
                errors.append(f"symlink source not permitted: {rel}")
                continue
            try:
                geo = json.loads(child.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append(f"{rel}: invalid GeoJSON: {exc}")
                continue
            if not isinstance(geo, dict) or geo.get("type") not in VALID_GEOJSON_TYPES:
                errors.append(f"{rel}: GeoJSON root must be an object with type in {sorted(VALID_GEOJSON_TYPES)}")
                continue
            errors.extend(_check_no_private_metadata(geo, rel))
            _add(rel)

    # Only explicitly approved assets referenced by published entries
    for entry in entries.get("entries", []):
        if not isinstance(entry, dict) or entry.get("status") != "published":
            continue
        eid = entry.get("entry_id", "?")
        for asset in entry.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            if asset.get("public_status") != "approved":
                errors.append(f"{eid}: unpublished asset referenced by published entry")
                continue
            raw_path = asset.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                continue
            rel_path = PurePosixPath(raw_path.replace("\\", "/"))
            if rel_path.is_absolute() or ".." in rel_path.parts or not rel_path.parts or rel_path.parts[0] != "assets":
                errors.append(f"{eid}: approved asset path must live under 'assets/' (got {raw_path!r})")
                continue
            if rel_path.suffix.lower() in FORBIDDEN_ASSET_SUFFIXES:
                errors.append(f"{eid}: forbidden asset file type: {raw_path!r}")
                continue
            src = site / Path(*rel_path.parts)
            if src.is_symlink():
                errors.append(f"symlink source not permitted: {rel_path.as_posix()}")
                continue
            if not src.is_file():
                errors.append(f"{eid}: approved asset missing under site/: {rel_path.as_posix()}")
                continue
            _add(rel_path.as_posix())

    return selected, errors


def build_public_site(site: Path, output: Path) -> dict[str, Any]:
    site_resolved = site.resolve()
    output_resolved = output.resolve()
    if output_resolved == site_resolved or site_resolved in output_resolved.parents:
        raise ValueError("build output must be outside the source site directory")
    if output_resolved.exists() and any(output_resolved.iterdir()):
        raise ValueError("choose an empty output directory; existing files are never removed automatically")

    catalog = json.loads((site_resolved / "data" / "catalog.json").read_text(encoding="utf-8"))
    entries = json.loads((site_resolved / "data" / "entries.json").read_text(encoding="utf-8"))
    errors = validate(catalog, entries)
    files, collect_errors = _collect_allowlisted_files(site_resolved, entries)
    errors.extend(collect_errors)
    if errors:
        raise ValueError("; ".join(errors))

    receipts: dict[str, str] = {}
    for name in files:
        source = site_resolved / Path(*PurePosixPath(name).parts)
        if source.is_symlink():
            raise ValueError(f"symlink source not permitted: {name}")
        destination = output_resolved / Path(*PurePosixPath(name).parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        receipts[name] = hashlib.sha256(destination.read_bytes()).hexdigest()

    return {
        "output": str(output_resolved),
        "public_files": receipts,
        "private_files_included": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path(__file__).resolve().parents[1] / "site")
    parser.add_argument("--output", default="dist/public")
    args = parser.parse_args(argv)
    try:
        result = build_public_site(args.site, Path(args.output))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
