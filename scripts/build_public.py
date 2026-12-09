#!/usr/bin/env python3
"""Build an explicit public-only file set. This does not deploy or publish anything."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_repo_boundary import FORBIDDEN_TEXT_PATTERNS  # noqa: E402
from validate_collation_checklist import CANONICAL_BOOK_SLUGS, DRIVE_ID_RE  # noqa: E402
from validate_public import (  # noqa: E402
    validate,
    validate_eras,
    validate_eras_with_seats,
    validate_hillshade_meta,
    validate_webp_bytes,
)

PRIVATE_KEYS = {
    "drive_file_id",
    "drive_url",
    "local_path",
    "local_original_path",
    "original_filename",
    "exif_gps_wgs84",
    "source_rel_path",
    "takeout_metadata",
    "back_inscription_ocr",
    "access_token",
    "refresh_token",
    "source_url",
    "source_sha256",
}
MAX_PUBLIC_FILE_BYTES = 512 * 1024
FORBIDDEN_ASSET_SUFFIXES = {".pdf", ".zip", ".onnx", ".traineddata", ".pem", ".key", ".sqlite", ".sqlite3", ".jsonl"}
VALID_GEOJSON_TYPES = {"FeatureCollection", "Feature", "GeometryCollection"}


def _check_no_private_metadata(obj: Any, label: str) -> list[str]:
    errors: list[str] = []
    serialized = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    allowed_slugs = set(CANONICAL_BOOK_SLUGS.values())
    for token in DRIVE_ID_RE.findall(serialized):
        if token not in allowed_slugs:
            errors.append(f"{label}: suspected private Drive ID")
            break
    if re.search(r"(?:drive|docs)\.google\.com/(?:[^\s\"<>]*)?(?:/d/|folders/|[?&]id=)", serialized, re.I):
        errors.append(f"{label}: Drive reference")
    for description, pattern in FORBIDDEN_TEXT_PATTERNS:
        if pattern.search(serialized):
            errors.append(f"{label}: {description}")

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k.lower() in PRIVATE_KEYS or k.lower() == "anchor":
                    errors.append(f"{label}: forbidden private key '{k}'")
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    if isinstance(obj, str):
        if any(re.search(rf"(?<![\w-]){key}['\"]?\s*[:=]", obj, re.I) for key in PRIVATE_KEYS):
            errors.append(f"{label}: private metadata in frontend asset")
    else:
        _walk(obj)
    return errors


def _site_member(root: Path, relative: PurePosixPath) -> Path:
    path = root.joinpath(*relative.parts)
    if not path.is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"linked or external site path: {relative}")
    return path


def collect_public_files(site: Path) -> dict[str, bytes]:
    """Validate the same bytes that will be written to the public build."""
    root = site.resolve()
    if root != site.parent.resolve() / site.name:
        raise ValueError("linked site root is not permitted")
    files: dict[str, bytes] = {}
    errors: list[str] = []

    def read(name: str) -> bytes:
        path = _site_member(root, PurePosixPath(name))
        data = path.read_bytes()
        if len(data) > MAX_PUBLIC_FILE_BYTES:
            errors.append(f"{name}: exceeds public file size cap ({len(data)} > {MAX_PUBLIC_FILE_BYTES} bytes)")
        files[name] = data
        errors.extend(_check_no_private_metadata(name, "public filename"))
        return data

    def read_json(name: str) -> dict:
        obj = json.loads(read(name).decode("utf-8"))
        if not isinstance(obj, dict):
            raise ValueError(f"{name}: expected a JSON object")
        errors.extend(_check_no_private_metadata(obj, name))
        return obj

    catalog = read_json("data/catalog.json")
    entries = read_json("data/entries.json")
    errors.extend(validate(catalog, entries, public_only=True))
    errors.extend(_check_no_private_metadata(read("index.html").decode("utf-8"), "index.html"))
    eras_obj = None
    seats_obj = None
    if _site_member(root, PurePosixPath("data/eras.json")).exists():
        eras_obj = read_json("data/eras.json")
        errors.extend(validate_eras(eras_obj))

    for folder, suffixes in (("", {".js", ".css"}), ("css", {".css"}), ("js", {".js"}), ("layers", {".geojson"})):
        directory = _site_member(root, PurePosixPath(folder))
        if not directory.is_dir():
            continue
        for child in sorted(directory.iterdir()):
            if child.suffix.lower() not in suffixes or ".local." in child.name.lower():
                continue
            name = child.relative_to(root).as_posix()
            if not _site_member(root, PurePosixPath(name)).is_file():
                continue
            if child.suffix.lower() == ".geojson":
                geo = read_json(name)
                if geo.get("type") not in VALID_GEOJSON_TYPES:
                    errors.append(f"{name}: invalid GeoJSON root type")
                elif name == "layers/ancient_seats.geojson":
                    seats_obj = geo
            else:
                errors.extend(_check_no_private_metadata(read(name).decode("utf-8"), name))

    if eras_obj is not None and seats_obj is not None:
        errors.extend(validate_eras_with_seats(eras_obj, seats_obj))

    hillshade_json_path = _site_member(root, PurePosixPath("layers/hillshade.json"))
    hillshade_webp_path = _site_member(root, PurePosixPath("layers/hillshade.webp"))
    if hillshade_json_path.is_file() or hillshade_webp_path.is_file():
        if not hillshade_json_path.is_file():
            errors.append("layers/hillshade.webp: missing companion layers/hillshade.json")
        if not hillshade_webp_path.is_file():
            errors.append("layers/hillshade.json: missing companion layers/hillshade.webp")
        if hillshade_json_path.is_file():
            hs_meta = read_json("layers/hillshade.json")
            errors.extend(validate_hillshade_meta(hs_meta))
        if hillshade_webp_path.is_file():
            hs_bytes = read("layers/hillshade.webp")
            errors.extend(validate_webp_bytes(hs_bytes, "layers/hillshade.webp"))

    if errors:
        raise ValueError("; ".join(errors))
    for entry in entries["entries"]:
        for asset in entry.get("assets", []):
            raw = asset.get("path")
            if not raw:  # externally hosted assets have no local file
                continue
            if not isinstance(raw, str):
                raise ValueError("approved asset path must be a string")
            rel = PurePosixPath(raw.replace("\\", "/"))
            if (len(rel.parts) < 2 or rel.parts[0] != "assets" or ".." in rel.parts
                    or any(":" in p or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
                           or ".local." in p.lower() for p in rel.parts)
                    or rel.suffix.lower() in FORBIDDEN_ASSET_SUFFIXES
                    or rel.name.lower() in {"full.md", "manifest.json", "corpus_collation_checklist.md"}):
                raise ValueError(f"invalid public asset path: {rel}")
            data = read(rel.as_posix())
            expected_sha = asset.get("sha256")
            if expected_sha is not None:
                actual_sha = hashlib.sha256(data).hexdigest()
                if not isinstance(expected_sha, str) or actual_sha != expected_sha.strip().lower():
                    errors.append(f"{rel}: asset sha256 mismatch")
            if rel.suffix.lower() in {".json", ".geojson"}:
                errors.extend(_check_no_private_metadata(json.loads(data.decode("utf-8")), str(rel)))
            elif rel.suffix.lower() in {".svg", ".js", ".css", ".html", ".txt", ".md", ".csv"}:
                errors.extend(_check_no_private_metadata(data.decode("utf-8"), str(rel)))
    if errors:
        raise ValueError("; ".join(errors))
    return files


def build_public_site(site: Path, output: Path) -> dict[str, Any]:
    site_resolved = site.resolve()
    output_resolved = output.resolve()
    if output_resolved.is_relative_to(site_resolved):
        raise ValueError("build output must be outside the source site directory")
    if output_resolved.exists() and any(output_resolved.iterdir()):
        raise ValueError("choose an empty output directory; existing files are never removed automatically")

    files = collect_public_files(site)
    receipts: dict[str, str] = {}
    for name, data in files.items():
        destination = _site_member(output_resolved, PurePosixPath(name))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as handle:
            handle.write(data)
        receipts[name] = hashlib.sha256(data).hexdigest()
    return {"output": str(output_resolved), "public_files": receipts, "private_files_included": False}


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
