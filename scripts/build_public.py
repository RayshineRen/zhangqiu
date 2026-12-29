#!/usr/bin/env python3
"""Build an explicit public-only file set. This does not deploy or publish anything."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sys
import tarfile
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_repo_boundary import FORBIDDEN_SUFFIXES, FORBIDDEN_TEXT_PATTERNS, PRIVATE_FILENAMES  # noqa: E402
from entry_bundle import MAX_FILE_BYTES as MAX_PUBLIC_FILE_BYTES, expand_entries  # noqa: E402
from georef_historic_map import validate_manifest  # noqa: E402
from validate_collation_checklist import CANONICAL_BOOK_SLUGS, DRIVE_ID_RE  # noqa: E402
from validate_public import (  # noqa: E402
    PUBLIC_WGS84_BOUNDS,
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
    "evidence_entry_ids",
    "coordinate_alternatives",
    "local_review",
    "location_checks",
    "visible_mark_spec",
    "source_reports",
    "review_notes",
    "local_original_sha256",
    "full_markdown",
    "pdf_sources",
    "pdf_volumes",
    "indexed_pages",
}
FORBIDDEN_ASSET_SUFFIXES = FORBIDDEN_SUFFIXES + (".jsonl", ".html", ".js")
VALID_GEOJSON_TYPES = {"FeatureCollection", "Feature", "GeometryCollection"}
COLLATION_ID_LEAK_RE = re.compile(r"ZQ-CL-", re.IGNORECASE)


def _check_public_collation_notes(entries: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for entry in entries.get("entries", []):
        if not isinstance(entry, dict):
            continue
        eid = entry.get("entry_id") or "<unknown>"
        notes = entry.get("collation_notes")
        if notes is None:
            continue
        if not isinstance(notes, list):
            errors.append(f"{eid}: collation_notes must be a list")
            continue
        for idx, note in enumerate(notes):
            if isinstance(note, dict) and "id" in note:
                errors.append(f"{eid}: collation_notes[{idx}] must omit internal 'id'")
            if COLLATION_ID_LEAK_RE.search(json.dumps(note, ensure_ascii=False)):
                errors.append(f"{eid}: collation_notes[{idx}] contains forbidden internal ZQ-CL- ID")
    return errors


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
                if k.lower().endswith(("place_id", "place_ids")):
                    values = v if isinstance(v, list) else [v]
                    if any(isinstance(item, str) and re.fullmatch(r"zq-place-\d+", item) for item in values):
                        errors.append(f"{label}: numeric reference table ID in {k}")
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


def validate_photo(asset: dict[str, Any], data: bytes) -> list[str]:
    """Check exported photo bytes, not just the filename or a stored approval flag."""
    path = asset.get("path", "")
    if (not isinstance(path, str) or not re.fullmatch(r"assets/photos/ZQ-IMG-[0-9]{4,}\.webp", path)
            or path != f"assets/photos/{asset.get('asset_id')}.webp"):
        return [f"{path}: invalid photo asset path"]
    if (asset.get("public_status") != "approved" or not asset.get("sha256")
            or not all(isinstance(asset.get(k), str) and asset[k].strip() for k in ("license", "attribution"))):
        return [f"{path}: photo needs approval, sha256, license and attribution"]
    if asset["sha256"] != hashlib.sha256(data).hexdigest():
        return [f"{path}: photo sha256 mismatch"]
    if re.match(r"GFDL\b", asset["license"].strip(), re.I):
        return [f"{path}: GFDL-only image is excluded by this project's release policy"]
    if asset["license"].strip().lower() in {"copyrighted_reference_only", "all_rights_reserved", "not_cleared"}:
        return [f"{path}: copyrighted reference-only media is excluded from public builds"]
    return _check_image(data, path, asset)


def _check_image(data: bytes, path: str, metadata: dict) -> list[str]:
    if validate_webp_bytes(data, path) or len(data) != int.from_bytes(data[4:8], "little") + 8:
        return [f"{path}: invalid WebP file"]
    offset = 12
    has_image = False
    while offset + 8 <= len(data):
        kind = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], "little")
        if kind in {b"EXIF", b"XMP "}:
            return [f"{path}: image contains private metadata"]
        if kind in {b"VP8 ", b"VP8L"} and size:
            has_image = True
        offset += 8 + size + size % 2
    if not has_image or offset != len(data):
        return [f"{path}: malformed WebP chunks"]
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Install requirements-preview.txt to verify photos and historic maps") from exc
    try:
        with Image.open(io.BytesIO(data), formats=["WEBP"]) as picture:
            size = metadata.get("width"), metadata.get("height")
            if picture.n_frames != 1 or any(type(v) is not int for v in size) or picture.size != size:
                return [f"{path}: image dimensions or frame count differ from the manifest"]
            picture.load()
    except (OSError, ValueError, Image.DecompressionBombError):
        return [f"{path}: WebP cannot be decoded"]
    return []


def _check_heritage(layer: dict, entries: dict) -> None:
    attribution = layer.get("attribution")
    if (layer.get("type") != "FeatureCollection" or not isinstance(layer.get("features"), list)
            or layer.get("public_status") != "approved" or not isinstance(attribution, str)
            or "OpenStreetMap contributors" not in attribution or "ODbL" not in attribution):
        raise ValueError("heritage: missing approval, GeoJSON features or OSM attribution")
    linked: dict[str, set[str]] = {}
    for entry in entries["entries"]:
        for tag in entry.get("tags", []):
            if isinstance(tag, str) and tag.startswith("heritage:"):
                linked.setdefault(tag[9:], set()).add(entry["entry_id"])
    seen = set()
    west, east, south, north = PUBLIC_WGS84_BOUNDS
    for feature in layer["features"]:
        if not isinstance(feature, dict) or feature.get("type") != "Feature" or not isinstance(feature.get("properties"), dict):
            raise ValueError("heritage: invalid feature")
        props = feature["properties"]
        hid = props.get("heritage_id")
        if (not isinstance(hid, str) or not re.fullmatch(r"zq-wb-x?\d+", hid) or hid in seen
                or not isinstance(props.get("name"), str) or not props["name"].strip()
                or props.get("verification_status") != "reviewed"):
            raise ValueError("heritage: invalid or unreviewed feature")
        seen.add(hid)
        ids = props.get("linked_entry_ids", [])
        if (not isinstance(ids, list) or not all(isinstance(v, str) for v in ids)
                or set(ids) != linked.get(hid, set()) or len(ids) != len(set(ids))
                or props.get("linked_entry_count", len(ids)) != len(ids)):
            raise ValueError(f"heritage: {hid} must reference exactly the tagged public entries")
        geo = feature.get("geometry")
        if geo is not None:
            xy = geo.get("coordinates") if isinstance(geo, dict) else None
            if (not isinstance(xy, list) or len(xy) != 2 or geo.get("type") != "Point"
                    or any(type(v) not in (int, float) for v in xy)
                    or not (west <= xy[0] <= east and south <= xy[1] <= north)):
                raise ValueError(f"heritage: {hid} invalid WGS84 coordinates")
    if set(linked) - seen:
        raise ValueError("heritage: unknown site in public entry tags")


def _check_historic_maps(layer: dict, catalog: dict) -> None:
    errors = validate_manifest(layer, public=True)
    if errors:
        raise ValueError("; ".join(errors))
    sources = {s["source_id"]: s for s in catalog["sources"]}
    for item in layer["maps"]:
        if (item.get("public_status") != "approved" or item.get("verification_status") != "reviewed"
                or not item.get("title") or not str(item.get("attribution") or "").strip()
                or any(type(item.get(k)) is not int or item[k] < 1 for k in ("width", "height"))):
            raise ValueError("historic map: missing approval, dimensions or attribution")
        source = sources.get(item["source_id"]) if isinstance(item["source_id"], str) else None
        pages = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", str(item["pdf_page"]))
        if not source or source.get("page_kind", "pdf") != "pdf" or not pages:
            raise ValueError("historic map: missing public source or PDF page")
        first, last = int(pages[1]), int(pages[2] or pages[1])
        if (not first <= last <= (source.get("page_count") or 0)
                or any(first <= p <= last for p in source.get("excluded_from_knowledge_pages", []))):
            raise ValueError("historic map: invalid source page range")


def collect_public_files(site: Path, *, edition: Path | None = None) -> dict[str, bytes]:
    """Validate the same bytes that will be written to the public build."""
    root = site.resolve()
    if root != site.parent.resolve() / site.name:
        raise ValueError("linked site root is not permitted")
    content = edition.resolve() if edition else root
    if edition and (not content.is_dir() or content != edition.parent.resolve() / edition.name):
        raise ValueError("missing or linked edition root")
    files: dict[str, bytes] = {}
    errors: list[str] = []

    def read(name: str) -> bytes:
        edition_file = ((name.startswith("data/") and name != "data/eras.json")
                        or name.startswith("layers/historic_maps/"))
        path = _site_member(content if edition_file else root, PurePosixPath(name))
        with path.open("rb") as handle:
            data = handle.read(MAX_PUBLIC_FILE_BYTES + 1)
        if len(data) > MAX_PUBLIC_FILE_BYTES:
            raise ValueError(f"{name}: exceeds public file size cap")
        # Git converts template text on checkout. Keep signed parts and media byte-exact.
        template_text = (
            name in {"index.html", "data/eras.json", "layers/hillshade.json"}
            or (not edition and name in {"data/catalog.json", "data/entries.json"})
            or name.startswith("layers/") and name.endswith(".geojson")
            or not name.startswith("assets/") and name.endswith((".js", ".css"))
        )
        if template_text:
            data = data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n")
        files[name] = data
        errors.extend(_check_no_private_metadata(name, "public filename"))
        return data

    def read_json(name: str) -> dict:
        obj = json.loads(read(name).decode("utf-8-sig"))
        if not isinstance(obj, dict):
            raise ValueError(f"{name}: expected a JSON object")
        errors.extend(_check_no_private_metadata(obj, name))
        return obj

    catalog = read_json("data/catalog.json")
    manifest = read_json("data/entries.json")
    entries = expand_entries(manifest, lambda name: read(f"data/{name}"))
    if manifest.get("schema_version") == 2:
        errors.extend(_check_no_private_metadata(entries, "entry parts"))
    errors.extend(validate(catalog, entries, public_only=True))
    errors.extend(_check_public_collation_notes(entries))
    errors.extend(_check_no_private_metadata(read("index.html").decode("utf-8"), "index.html"))
    eras_obj = None
    seats_obj = None
    if _site_member(root, PurePosixPath("data/eras.json")).exists():
        eras_obj = read_json("data/eras.json")
        errors.extend(validate_eras(eras_obj))

    if errors:
        raise ValueError("; ".join(errors))
    layers = catalog.get("public_layers", [])
    if (not isinstance(layers, list) or any(k not in ("heritage", "historic") for k in layers)
            or len(set(layers)) != len(layers)):
        raise ValueError("public_layers must list only heritage or historic")
    if "heritage" in layers:
        _check_heritage(read_json("data/heritage_sites.json"), entries)
    if "historic" in layers:
        maps = read_json("data/historic_maps.json")
        _check_historic_maps(maps, catalog)
        for item in maps["maps"]:
            data = read(item["image"])
            errors.extend(_check_image(data, item["image"], item))
            if hashlib.sha256(data).hexdigest() != item.get("sha256"):
                errors.append(f"{item['map_id']}: historic map sha256 mismatch")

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
    photo_credits = {}
    for entry in entries["entries"]:
        for asset in entry.get("assets", []):
            if asset.get("public_status") != "approved":
                raise ValueError(f"unapproved asset in public build: {asset.get('asset_id') or asset.get('path')}")
            lic = str(asset.get("license") or "").strip().lower()
            if lic in {"copyrighted_reference_only", "all_rights_reserved", "not_cleared"}:
                raise ValueError(f"copyrighted_reference_only media is forbidden in public build: {asset.get('asset_id') or asset.get('path')}")
            raw = asset.get("path")
            if not raw:  # externally hosted assets have no local file
                continue
            if not isinstance(raw, str):
                raise ValueError("approved asset path must be a string")
            rel = PurePosixPath(raw.replace("\\", "/"))
            if (len(rel.parts) < 2 or rel.parts[0] != "assets" or ".." in rel.parts
                    or any(":" in p or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
                           or ".local." in p.lower() for p in rel.parts)
                    or rel.name.lower().endswith(FORBIDDEN_ASSET_SUFFIXES)
                    or rel.name.lower() in PRIVATE_FILENAMES | {"manifest.json", "corpus_collation_checklist.md"}):
                raise ValueError(f"invalid public asset path: {rel}")
            data = files.get(rel.as_posix())
            if data is None:
                data = read(rel.as_posix())
            is_photo = rel.parts[1].lower() == "photos"
            if (str(asset.get("asset_id", "")).startswith("ZQ-IMG-") or rel.suffix.lower() == ".webp") and not is_photo:
                raise ValueError(f"{rel}: image must use the approved photo export path")
            if is_photo:
                errors.extend(validate_photo(asset, data))
                credit = (asset.get("license"), asset.get("attribution"))
                if photo_credits.setdefault(raw, credit) != credit:
                    errors.append(f"{rel}: conflicting license or attribution")
            expected_sha = asset.get("sha256")
            if expected_sha is not None and not is_photo:
                actual_sha = hashlib.sha256(data).hexdigest()
                if not isinstance(expected_sha, str) or actual_sha != expected_sha.strip().lower():
                    errors.append(f"{rel}: asset sha256 mismatch")
            if rel.suffix.lower() in {".json", ".geojson"}:
                errors.extend(_check_no_private_metadata(json.loads(data.decode("utf-8")), str(rel)))
            elif rel.suffix.lower() in {".svg", ".css", ".txt", ".md", ".csv"}:
                errors.extend(_check_no_private_metadata(data.decode("utf-8"), str(rel)))
    if errors:
        raise ValueError("; ".join(errors))
    return files


def _archive_bytes(files: dict[str, bytes]) -> bytes:
    """A deterministic archive of validated bytes, independent of disk mtimes and owners."""
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as stream:
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in sorted(files.items()):
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
    return out.getvalue()


def _release_files(site: Path, require_entries: bool, edition: Path | None) -> dict[str, bytes]:
    files = collect_public_files(site, edition=edition)
    if require_entries:
        manifest = json.loads(files["data/entries.json"])
        if not (manifest.get("count") if manifest.get("schema_version") == 2 else manifest.get("entries")):
            raise ValueError("No reviewed, published articles in the public edition. Nothing to release.")
    return files


def verify_archive(site: Path, archive: Path, *, require_entries: bool = False,
                   edition: Path | None = None) -> dict[str, Any]:
    """Never extract an untrusted upload. Only accept our current exact build."""
    files = _release_files(site, require_entries, edition)
    expected = _archive_bytes(files)
    if (archive.is_symlink() or not archive.is_file() or archive.stat().st_size != len(expected)
            or archive.read_bytes() != expected):
        raise ValueError("archive differs from the current validated public build")
    return {"verified": True, "files": len(files), "sha256": hashlib.sha256(expected).hexdigest()}


def build_public_site(site: Path, output: Path, *, archive: Path | None = None,
                      require_entries: bool = False, edition: Path | None = None) -> dict[str, Any]:
    inputs = [site.resolve()]
    if edition:
        inputs.append(edition.resolve())
    output_resolved = output.resolve()
    if any(output_resolved.is_relative_to(root) for root in inputs):
        raise ValueError("build output must be outside the source site and edition directories")
    if output.is_symlink() or (output_resolved.exists() and any(output_resolved.iterdir())):
        raise ValueError("choose an empty output directory; existing files are never removed automatically")
    if archive is not None:
        dest = archive.resolve()
        if (archive.is_symlink() or dest.exists() or any(dest.is_relative_to(root) for root in inputs)
                or dest.is_relative_to(output_resolved) or output_resolved.is_relative_to(dest)):
            raise ValueError("choose a new archive outside the site and build directories")

    files = _release_files(site, require_entries, edition)
    payload = _archive_bytes(files) if archive else None
    receipts: dict[str, str] = {}
    for name, data in files.items():
        destination = _site_member(output_resolved, PurePosixPath(name))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as handle:
            handle.write(data)
        receipts[name] = hashlib.sha256(data).hexdigest()
    result = {"output": str(output_resolved), "public_files": receipts, "private_files_included": False}
    if archive is not None and payload is not None:
        archive.parent.mkdir(parents=True, exist_ok=True)
        with archive.open("xb") as handle:
            handle.write(payload)
        result.update(archive=str(archive), sha256=hashlib.sha256(payload).hexdigest())
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path(__file__).resolve().parents[1] / "site")
    parser.add_argument("--output", type=Path, default=Path("dist/public"))
    parser.add_argument("--edition", type=Path, help="Load approved data/ and historic map exports outside the Git site template")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--archive", type=Path, help="Also create a new deterministic .tar.gz outside the build")
    actions.add_argument("--verify-archive", type=Path, help="Check exact contents against the public site, without extracting")
    parser.add_argument("--require-entries", action="store_true", help="Refuse an empty template for a content release")
    args = parser.parse_args(argv)
    try:
        if args.verify_archive:
            result = verify_archive(args.site, args.verify_archive, require_entries=args.require_entries, edition=args.edition)
        else:
            result = build_public_site(args.site, args.output, archive=args.archive, require_entries=args.require_entries, edition=args.edition)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
