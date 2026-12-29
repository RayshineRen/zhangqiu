#!/usr/bin/env python3
"""Prepare the local reading edition and local-only aerial panorama preview without changing public templates."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import tempfile
from typing import Any
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_public import validate_photo  # noqa: E402
from curate_canonical_entries import (  # noqa: E402
    _load_collation_items,
    _project_public_collation_notes,
    read_canonical_records,
    trace_inline_citations,
)
from entity_aliases import canonicalize_places  # noqa: E402
from entry_bundle import has_linked_path, pack_entries, pack_parts, write_atomic  # noqa: E402
from georef_historic_map import haversine_km  # noqa: E402
from manage_photos import load_manifest, project_public_asset  # noqa: E402
from merge_entry_shards import (  # noqa: E402
    _extract_pages_from_spec,
    build_collation_index,
    strip_internal_citation_fields,
)
from places_registry import load_gazetteer_jsonl  # noqa: E402
from validate_collation_checklist import CANONICAL_BOOK_SLUGS, DRIVE_ID_RE  # noqa: E402
from validate_public import validate  # noqa: E402

DEFAULT_MEDIA_LICENSE = "copyrighted_reference_only"
DEFAULT_MEDIA_PUBLIC_STATUS = "not_cleared"
AERIAL_MEDIA_CATEGORY = "aerial_panorama"
AERIAL_COPYRIGHT_NOTICE = (
    "未授权社媒航拍参考素材（copyrighted_reference_only / not_cleared），"
    "仅限本机回环 ?local=1 模式核对空间方位与原图地名标注，严禁进入公开构建或对外分发。"
)
AERIAL_ITEM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
AERIAL_SLIDE_FILENAME_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9_-]{0,63})\.(jpg|jpeg|png|webp)$",
    re.IGNORECASE,
)
SEMANTIC_PLACE_ID_RE = re.compile(r"^zq-place-[a-z][a-z0-9-]*$")
NUMERIC_PLACE_ID_RE = re.compile(r"^zq-place-\d+$")
ALLOWED_PLATFORMS = frozenset({"douyin", "bilibili", "youtube", "weixin", "local", "unknown"})
ALLOWED_PUBLIC_STATUSES = frozenset({"not_cleared", "approved", "rejected"})

# Attested macro/river/township mapping for known Zhangqiu aerial landmarks (never fabricates unverified GPS pins).
LANDMARK_PLACE_HINTS: dict[str, tuple[str | None, str]] = {
    "章丘全域": (None, "章丘"),
    "山大章丘龙山校区": ("zq-place-longshan", "山大章丘龙山校区"),
    "小清河章丘港区": ("zq-place-xiaoqinghe", "小清河章丘港区"),
    "绣江河公园": ("zq-place-xiujianghe", "绣江河公园"),
    "明水古城": ("zq-place-mingshui", "明水古城"),
    "大站水库": (None, "大站水库"),
    "万达广场": ("zq-place-shuangshan", "万达广场"),
    "唐人中心": ("zq-place-mingshui", "唐人中心"),
}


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


def verify_reader_files(folder: Path, expected: dict[str, bytes], *, reject_extra: bool = False) -> None:
    for name, blob in expected.items():
        path = folder / name
        if (has_linked_path(path) or not path.is_file() or path.stat().st_size != len(blob)
                or path.read_bytes() != blob):
            raise ValueError(f"{name}: missing or stale reading edition. Run prepare_local_reader.py to refresh.")
    if reject_extra and folder.exists():
        expected_set = {PurePosixPath(k).as_posix() for k in expected}
        for existing in sorted(folder.rglob("*")):
            if existing.is_symlink():
                raise ValueError(f"{existing}: unexpected symlink inside local preview directory")
            if existing.is_file():
                rel = existing.relative_to(folder).as_posix()
                if rel not in expected_set:
                    raise ValueError(f"{rel}: stale extra file in local preview directory")


def _dedup_strings(values: list[Any] | tuple[Any, ...] | None, *, field_name: str = "list") -> list[str]:
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{field_name} must be a list of strings")
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f"{field_name} entries must be non-empty strings")
        cleaned = raw.strip()
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _probe_image_dimensions_fallback(data: bytes) -> tuple[int, int]:
    """Decode (width, height) from PNG, WebP, or JPEG headers without external libraries."""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        if w > 0 and h > 0:
            return w, h
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", data[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X" and len(data) >= 30:
            w = int.from_bytes(data[24:27], "little") + 1
            h = int.from_bytes(data[27:30], "little") + 1
            return w, h
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        idx = 2
        sof_markers = {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }
        while idx + 4 <= len(data):
            if data[idx] != 0xFF:
                idx += 1
                continue
            while idx < len(data) and data[idx] == 0xFF:
                idx += 1
            if idx >= len(data):
                break
            marker = data[idx]
            idx += 1
            if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
                continue
            if idx + 2 > len(data):
                break
            seg_len = struct.unpack(">H", data[idx:idx + 2])[0]
            if seg_len < 2 or idx + seg_len > len(data):
                break
            if marker in sof_markers and seg_len >= 7:
                h, w = struct.unpack(">HH", data[idx + 3:idx + 7])
                if w > 0 and h > 0:
                    return w, h
            idx += seg_len
    raise ValueError("unsupported or corrupt image bytes")


def inspect_slide_image(data: bytes, label: str) -> tuple[int, int, str]:
    """Validate slide image bytes and return (width, height, sha256)."""
    if not data:
        raise ValueError(f"{label}: empty image file")
    sha256 = hashlib.sha256(data).hexdigest()
    try:
        from PIL import Image
    except ImportError:
        width, height = _probe_image_dimensions_fallback(data)
        return width, height, sha256

    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
            width, height = img.size
            if getattr(img, "n_frames", 1) != 1 or width < 1 or height < 1:
                raise ValueError(f"{label}: slide must be a single-frame image with positive dimensions")
            img.load()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"{label}: invalid image bytes ({exc})") from exc
    return int(width), int(height), sha256


def load_media_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    """Read data/private/media/media_manifest.jsonl if present, rejecting symlinks and duplicate IDs."""
    if manifest_path.is_symlink():
        raise ValueError(f"{manifest_path}: symlinked media manifest is not allowed")
    if not manifest_path.exists():
        return []
    if not manifest_path.is_file():
        raise ValueError(f"{manifest_path}: expected a regular JSONL file")

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    raw_text = manifest_path.read_text(encoding="utf-8-sig")
    for line_no, raw_line in enumerate(raw_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"media_manifest.jsonl:{line_no}: invalid JSON ({exc})") from exc
        if not isinstance(record, dict):
            raise ValueError(f"media_manifest.jsonl:{line_no}: each line must be a JSON object")
        item_id = record.get("item_id")
        if not isinstance(item_id, str) or not AERIAL_ITEM_ID_RE.fullmatch(item_id):
            raise ValueError(f"media_manifest.jsonl:{line_no}: invalid or missing item_id {item_id!r}")
        if item_id in seen_ids:
            raise ValueError(f"media_manifest.jsonl:{line_no}: duplicate item_id {item_id!r}")
        seen_ids.add(item_id)
        rows.append(record)
    return rows


def enforce_media_copyright_policy(record: dict[str, Any]) -> tuple[str, str]:
    """Enforce default license='copyrighted_reference_only' and public_status='not_cleared' constraints."""
    item_id = str(record.get("item_id") or "<unknown>")
    three_checks = record.get("three_checks")
    if three_checks is not None and not isinstance(three_checks, dict):
        raise ValueError(f"{item_id}: three_checks must be an object when present")
    tc = three_checks or {}

    top_license = record.get("license")
    tc_license = tc.get("license")
    if top_license is not None and (not isinstance(top_license, str) or not top_license.strip()):
        raise ValueError(f"{item_id}: license must be a non-empty string when provided")
    if tc_license is not None and (not isinstance(tc_license, str) or not tc_license.strip()):
        raise ValueError(f"{item_id}: three_checks.license must be a non-empty string when provided")
    if top_license and tc_license and top_license.strip() != tc_license.strip():
        raise ValueError(f"{item_id}: conflicting license between top-level and three_checks")
    resolved_license = (top_license or tc_license or DEFAULT_MEDIA_LICENSE).strip()

    top_status = record.get("public_status")
    tc_status = tc.get("public_status")
    if top_status is not None and (not isinstance(top_status, str) or not top_status.strip()):
        raise ValueError(f"{item_id}: public_status must be a non-empty string when provided")
    if tc_status is not None and (not isinstance(tc_status, str) or not tc_status.strip()):
        raise ValueError(f"{item_id}: three_checks.public_status must be a non-empty string when provided")
    if top_status and tc_status and top_status.strip() != tc_status.strip():
        raise ValueError(f"{item_id}: conflicting public_status between top-level and three_checks")
    resolved_status = (top_status or tc_status or DEFAULT_MEDIA_PUBLIC_STATUS).strip()

    if resolved_status not in ALLOWED_PUBLIC_STATUSES:
        raise ValueError(f"{item_id}: invalid public_status {resolved_status!r}")

    if resolved_license.lower() == DEFAULT_MEDIA_LICENSE and resolved_status != "not_cleared":
        raise ValueError(
            f"{item_id}: license='{DEFAULT_MEDIA_LICENSE}' cannot have public_status={resolved_status!r}"
        )

    platform = str(record.get("platform") or "unknown").strip().lower()
    explicitly_cleared = (
        record.get("reviewed_by_user") is True
        and isinstance(record.get("authorization_evidence"), str)
        and bool(record["authorization_evidence"].strip())
    )
    if platform in {"douyin", "bilibili", "youtube", "weixin"} and not explicitly_cleared:
        if resolved_license != DEFAULT_MEDIA_LICENSE or resolved_status != DEFAULT_MEDIA_PUBLIC_STATUS:
            raise ValueError(
                f"{item_id}: unauthorized {platform} media must keep "
                f"license='{DEFAULT_MEDIA_LICENSE}' and public_status='{DEFAULT_MEDIA_PUBLIC_STATUS}'"
            )

    return resolved_license, resolved_status


def is_aerial_panorama_record(record: dict[str, Any]) -> bool:
    category = str(record.get("media_category") or record.get("category") or "").strip().lower()
    if category == AERIAL_MEDIA_CATEGORY:
        return True
    roles = record.get("roles")
    if isinstance(roles, list) and any(str(r).strip().lower() == AERIAL_MEDIA_CATEGORY for r in roles):
        return True
    return record.get("is_aerial_panorama") is True


def _normalize_captured_year(raw_year: Any, item_id: str) -> tuple[str | int, str]:
    if raw_year is None or raw_year == "" or raw_year == "unknown":
        return "unknown", "拍摄年份未知"
    if isinstance(raw_year, int) and not isinstance(raw_year, bool) and 1840 <= raw_year <= 2100:
        return raw_year, f"{raw_year}年"
    raise ValueError(f"{item_id}: captured_year must be 'unknown' (or null) or an integer year in 1840..2100")


def _validate_http_url(raw_url: Any, item_id: str) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError(f"{item_id}: source_url is required")
    cleaned = raw_url.strip()
    parts = urlsplit(cleaned)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError(f"{item_id}: source_url must be a valid http/https URL")
    return cleaned


def _resolve_private_item_dir(record: dict[str, Any], *, media_root: Path, private_root: Path) -> Path:
    item_id = str(record["item_id"])
    private_resolved = private_root.resolve()
    media_resolved = media_root.resolve()
    if not media_resolved.is_relative_to(private_resolved):
        raise ValueError(f"{item_id}: media_root must reside inside private directory")

    candidates: list[Path] = []
    rel_dir = record.get("local_rel_dir")
    if rel_dir is not None:
        if not isinstance(rel_dir, str) or not rel_dir.strip():
            raise ValueError(f"{item_id}: local_rel_dir must be a non-empty relative path string")
        rel_posix = PurePosixPath(rel_dir.replace("\\", "/"))
        if rel_posix.is_absolute() or ".." in rel_posix.parts:
            raise ValueError(f"{item_id}: unsafe local_rel_dir {rel_dir!r}")
        candidates.append(media_root.joinpath(*rel_posix.parts))
    else:
        candidates.extend(
            [
                media_root / "items" / item_id,
                media_root / item_id,
                private_root / "drive_mirror" / "media" / item_id,
            ]
        )

    for cand in candidates:
        if cand.is_symlink():
            raise ValueError(f"{item_id}: symlinked media directory is not permitted: {cand}")
        if cand.is_dir():
            resolved = cand.resolve()
            if resolved != cand.absolute().resolve() or not resolved.is_relative_to(private_resolved):
                raise ValueError(f"{item_id}: media directory escapes private root: {cand}")
            # Reject any symlinked parent along the relative chain inside private_root
            cur = cand
            while cur != private_root and cur != cur.parent:
                if cur.is_symlink():
                    raise ValueError(f"{item_id}: symlinked parent directory is not permitted: {cur}")
                cur = cur.parent
            return cand
    raise ValueError(
        f"{item_id}: local media directory not found under {media_root / 'items' / item_id} or {media_root / item_id}"
    )


def _check_no_drive_id_leak(obj: Any, label: str) -> None:
    allowed_slugs = set(CANONICAL_BOOK_SLUGS.values())
    serialized = json.dumps(obj, ensure_ascii=False)
    for token in DRIVE_ID_RE.findall(serialized):
        if token not in allowed_slugs:
            raise ValueError(f"{label}: suspected Google Drive file ID leak ({token[:8]}...)")


def _infer_place_from_landmarks(landmarks: list[str]) -> tuple[str | None, str | None]:
    for lm in landmarks:
        if lm in LANDMARK_PLACE_HINTS:
            return LANDMARK_PLACE_HINTS[lm]
    if landmarks:
        return None, landmarks[0]
    return None, None


def normalize_aerial_manifest_record(
    record: dict[str, Any],
    *,
    media_root: Path,
    private_root: Path,
) -> tuple[dict[str, Any], dict[str, bytes]] | None:
    """Validate one media_manifest.jsonl record and build sanitized local aerial JSON + image blobs."""
    license_val, status_val = enforce_media_copyright_policy(record)
    if not is_aerial_panorama_record(record):
        return None

    item_id = str(record["item_id"])
    platform = str(record.get("platform") or "unknown").strip().lower()
    if platform not in ALLOWED_PLATFORMS:
        raise ValueError(f"{item_id}: unsupported platform {platform!r}")

    title = str(record.get("title") or "").strip()
    if not title:
        raise ValueError(f"{item_id}: title is required for aerial panorama items")

    author = str(record.get("author") or "").strip()
    if not author:
        raise ValueError(f"{item_id}: author attribution is required for aerial panorama items")

    source_url = _validate_http_url(record.get("source_url"), item_id)
    captured_year, time_label = _normalize_captured_year(record.get("captured_year"), item_id)

    preserve_annotations = record.get("preserve_original_annotations", True)
    if not isinstance(preserve_annotations, bool) or not preserve_annotations:
        raise ValueError(f"{item_id}: preserve_original_annotations must remain true for annotated aerial frames")

    summary = str(record.get("summary") or "").strip() or None
    item_landmarks = _dedup_strings(record.get("landmarks"), field_name=f"{item_id}.landmarks")
    item_annotations = _dedup_strings(
        record.get("original_annotations")
        if record.get("original_annotations") is not None
        else record.get("on_image_labels"),
        field_name=f"{item_id}.original_annotations",
    )

    item_dir = _resolve_private_item_dir(record, media_root=media_root, private_root=private_root)

    raw_slides = record.get("slides") if record.get("slides") is not None else record.get("frames")
    if raw_slides is None:
        discovered = sorted(
            p.name
            for p in item_dir.iterdir()
            if p.is_file() and not p.is_symlink() and AERIAL_SLIDE_FILENAME_RE.fullmatch(p.name)
        )
        if not discovered:
            raise ValueError(f"{item_id}: no slide image files found in {item_dir}")
        raw_slides = [{"filename": name} for name in discovered]
    elif not isinstance(raw_slides, list) or not raw_slides:
        raise ValueError(f"{item_id}: slides must be a non-empty list when provided")

    slide_count = len(raw_slides)
    declared_count = record.get("slide_count")
    if declared_count is not None and (
        not isinstance(declared_count, int) or isinstance(declared_count, bool) or declared_count != slide_count
    ):
        raise ValueError(f"{item_id}: slide_count ({declared_count}) does not match slides length ({slide_count})")

    seen_filenames: set[str] = set()
    seen_slide_ids: set[str] = set()
    normalized_slides: list[dict[str, Any]] = []
    image_blobs: dict[str, bytes] = {}
    all_landmarks: list[str] = list(item_landmarks)
    all_annotations: list[str] = list(item_annotations)

    for idx, raw_slide in enumerate(raw_slides, start=1):
        if not isinstance(raw_slide, dict):
            raise ValueError(f"{item_id}: slides[{idx - 1}] must be an object")
        fname = raw_slide.get("filename") or raw_slide.get("file")
        if not isinstance(fname, str) or not fname.strip():
            raise ValueError(f"{item_id}: slides[{idx - 1}] missing filename")
        m_file = AERIAL_SLIDE_FILENAME_RE.fullmatch(fname.strip())
        if not m_file:
            raise ValueError(f"{item_id}: unsafe slide filename {fname!r}")
        stem, ext = m_file.group(1), m_file.group(2).lower()
        canonical_fname = f"{stem}.{ext}"
        if canonical_fname.lower() in seen_filenames:
            raise ValueError(f"{item_id}: duplicate slide filename {fname!r}")
        seen_filenames.add(canonical_fname.lower())

        src_file = item_dir / fname.strip()
        if src_file.is_symlink() or not src_file.is_file() or src_file.resolve() != (item_dir.resolve() / src_file.name):
            raise ValueError(f"{item_id}: missing or linked slide file {fname!r}")

        raw_bytes = src_file.read_bytes()
        width, height, sha256 = inspect_slide_image(raw_bytes, f"{item_id}/{fname}")

        if raw_slide.get("sha256") is not None and raw_slide["sha256"] != sha256:
            raise ValueError(f"{item_id}/{fname}: slide sha256 mismatch")
        if raw_slide.get("width") is not None and raw_slide["width"] != width:
            raise ValueError(f"{item_id}/{fname}: slide width mismatch")
        if raw_slide.get("height") is not None and raw_slide["height"] != height:
            raise ValueError(f"{item_id}/{fname}: slide height mismatch")

        slide_index = raw_slide.get("index", idx)
        if not isinstance(slide_index, int) or isinstance(slide_index, bool) or slide_index < 1:
            raise ValueError(f"{item_id}/{fname}: slide index must be a positive integer")

        slide_id = str(raw_slide.get("slide_id") or f"{item_id}--{stem.lower()}").strip()
        if not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,160}$", slide_id) or slide_id in seen_slide_ids:
            raise ValueError(f"{item_id}/{fname}: invalid or duplicate slide_id {slide_id!r}")
        seen_slide_ids.add(slide_id)

        s_landmarks = _dedup_strings(raw_slide.get("landmarks"), field_name=f"{item_id}/{fname}.landmarks")
        s_annotations = _dedup_strings(
            raw_slide.get("original_annotations")
            if raw_slide.get("original_annotations") is not None
            else raw_slide.get("on_image_labels"),
            field_name=f"{item_id}/{fname}.original_annotations",
        )
        for lm in s_landmarks:
            if lm not in all_landmarks:
                all_landmarks.append(lm)
        for ann in s_annotations:
            if ann not in all_annotations:
                all_annotations.append(ann)

        raw_pid = raw_slide.get("place_id")
        if raw_pid is not None:
            if not isinstance(raw_pid, str) or NUMERIC_PLACE_ID_RE.fullmatch(raw_pid):
                raise ValueError(f"{item_id}/{fname}: numeric C-table place_id is forbidden ({raw_pid!r})")
            if not SEMANTIC_PLACE_ID_RE.fullmatch(raw_pid):
                raise ValueError(f"{item_id}/{fname}: invalid semantic place_id {raw_pid!r}")
        inferred_pid, inferred_pname = _infer_place_from_landmarks(s_landmarks or all_landmarks)
        place_id = raw_pid if raw_pid is not None else inferred_pid
        place_name = (
            str(raw_slide["place_name"]).strip()
            if isinstance(raw_slide.get("place_name"), str) and raw_slide["place_name"].strip()
            else (inferred_pname or "章丘")
        )

        slide_title = str(raw_slide.get("title") or "").strip()
        if not slide_title:
            lead = "、".join((s_landmarks or s_annotations)[:2])
            slide_title = f"{title}（第 {idx}/{slide_count} 帧{f' · {lead}' if lead else ''}）"
        slide_caption = str(raw_slide.get("caption") or "").strip() or None

        rel_site_path = f"local/aerial/images/{item_id}/{canonical_fname}"
        rel_aerial_path = f"images/{item_id}/{canonical_fname}"
        image_blobs[rel_aerial_path] = raw_bytes

        normalized_slides.append(
            {
                "slide_id": slide_id,
                "asset_id": slide_id,
                "item_id": item_id,
                "index": slide_index,
                "frame_number": idx,
                "slide_count": slide_count,
                "filename": canonical_fname,
                "path": rel_site_path,
                "sha256": sha256,
                "width": width,
                "height": height,
                "title": slide_title,
                "caption": slide_caption,
                "author": author,
                "origin_url": source_url,
                "captured_year": captured_year,
                "time_label": time_label,
                "license": license_val,
                "public_status": status_val,
                "preserve_original_annotations": True,
                "landmarks": s_landmarks,
                "original_annotations": s_annotations,
                "place_id": place_id,
                "place_name": place_name,
            }
        )

    explicit_canon = _dedup_strings(record.get("canonical_places"), field_name=f"{item_id}.canonical_places")
    canon_places, _ = canonicalize_places([*explicit_canon, *all_landmarks, *all_annotations])

    sanitized_item = {
        "item_id": item_id,
        "media_category": AERIAL_MEDIA_CATEGORY,
        "platform": platform,
        "title": title,
        "summary": summary,
        "author": author,
        "origin_url": source_url,
        "source_url": source_url,
        "captured_year": captured_year,
        "time_label": time_label,
        "license": license_val,
        "public_status": status_val,
        "preserve_original_annotations": True,
        "slide_count": slide_count,
        "landmarks": all_landmarks,
        "original_annotations": all_annotations,
        "canonical_places": canon_places,
        "slides": normalized_slides,
    }
    _check_no_drive_id_leak(sanitized_item, f"aerial_manifest:{item_id}")
    return sanitized_item, image_blobs


def prepare_aerial_panoramas(
    root: Path,
    *,
    check_only: bool = False,
    verify: bool = False,
    media_root: Path | None = None,
) -> dict[str, int]:
    """Build local-only site/local/aerial/ panorama JSON and slide assets from data/private/media/media_manifest.jsonl."""
    private_root = root / "data" / "private"
    resolved_media_root = media_root if media_root is not None else (private_root / "media")
    manifest_path = resolved_media_root / "media_manifest.jsonl"
    rows = load_media_manifest(manifest_path)

    items: list[dict[str, Any]] = []
    files: dict[str, bytes] = {}
    all_landmarks: list[str] = []
    landmark_index: dict[str, list[str]] = {}

    for row in rows:
        parsed = normalize_aerial_manifest_record(
            row,
            media_root=resolved_media_root,
            private_root=private_root,
        )
        if parsed is None:
            continue
        item_obj, item_blobs = parsed
        items.append(item_obj)
        files.update(item_blobs)
        for lm in item_obj["landmarks"]:
            if lm not in all_landmarks:
                all_landmarks.append(lm)
            landmark_index.setdefault(lm, [])
        for slide in item_obj["slides"]:
            slide_lms = slide["landmarks"] or item_obj["landmarks"]
            for lm in slide_lms:
                if lm not in all_landmarks:
                    all_landmarks.append(lm)
                bucket = landmark_index.setdefault(lm, [])
                if slide["slide_id"] not in bucket:
                    bucket.append(slide["slide_id"])

    aerial_folder = root / "site" / "local" / "aerial"
    total_slides = sum(item["slide_count"] for item in items)

    if items or manifest_path.is_file():
        payload = {
            "schema_version": 1,
            "local_only": True,
            "media_category": AERIAL_MEDIA_CATEGORY,
            "copyright_notice": AERIAL_COPYRIGHT_NOTICE,
            "total_items": len(items),
            "total_slides": total_slides,
            "landmarks": all_landmarks,
            "landmark_index": landmark_index,
            "items": items,
        }
        _check_no_drive_id_leak(payload, "site/local/aerial/panoramas.json")
        files["panoramas.json"] = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    if verify:
        if files or aerial_folder.exists():
            verify_reader_files(aerial_folder, files, reject_extra=True)
    elif not check_only:
        for rel_name, blob in files.items():
            write_atomic(aerial_folder / rel_name, blob)
        if aerial_folder.exists():
            expected_rel = {PurePosixPath(k).as_posix() for k in files}
            for existing in sorted(aerial_folder.rglob("*"), reverse=True):
                if existing.is_symlink():
                    raise ValueError(f"{existing}: unexpected symlink inside site/local/aerial")
                if existing.is_file():
                    rel = existing.relative_to(aerial_folder).as_posix()
                    if rel not in expected_rel:
                        existing.unlink()
                elif existing.is_dir() and not any(existing.iterdir()):
                    existing.rmdir()

    return {
        "aerial_items": len(items),
        "aerial_slides": total_slides,
        "aerial_landmarks": len(all_landmarks),
        "aerial_files": len(files),
        "aerial_bytes": sum(map(len, files.values())),
    }


def upsert_aerial_manifest_item(
    root: Path,
    *,
    item_id: str,
    title: str,
    author: str,
    source_url: str,
    captured_year: str | int | None = "unknown",
    platform: str = "douyin",
    landmarks: list[str] | None = None,
    original_annotations: list[str] | None = None,
    slides: list[dict[str, Any]] | None = None,
    summary: str | None = None,
    local_rel_dir: str | None = None,
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Validate and atomically upsert an aerial panorama item in data/private/media/media_manifest.jsonl."""
    private_root = root / "data" / "private"
    resolved_media_root = media_root if media_root is not None else (private_root / "media")
    manifest_path = resolved_media_root / "media_manifest.jsonl"

    existing_rows = load_media_manifest(manifest_path)
    existing_row = next((row for row in existing_rows if row.get("item_id") == item_id), None)
    year_norm, _ = _normalize_captured_year(captured_year, item_id)
    now_iso = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")

    record: dict[str, Any] = dict(existing_row) if existing_row is not None else {}
    existing_tc = record.get("three_checks")
    if existing_tc is not None and not isinstance(existing_tc, dict):
        raise ValueError(f"{item_id}: three_checks must be an object when present")
    merged_tc: dict[str, Any] = dict(existing_tc) if isinstance(existing_tc, dict) else {}
    merged_tc.setdefault("source_check", "first_hand_or_unflagged")
    if "source_flags" in merged_tc and isinstance(merged_tc["source_flags"], list):
        merged_tc["source_flags"] = list(merged_tc["source_flags"])
    else:
        merged_tc.setdefault("source_flags", [])
    merged_tc.setdefault("density_check", "pass_landmark_aerial_slides")
    merged_tc.setdefault("evidence_tier", "social_media_reference")
    merged_tc["license"] = DEFAULT_MEDIA_LICENSE
    merged_tc["public_status"] = DEFAULT_MEDIA_PUBLIC_STATUS

    existing_canon = record.get("canonical_places")
    record.update(
        {
            "schema_version": 1,
            "item_id": item_id,
            "media_category": AERIAL_MEDIA_CATEGORY,
            "platform": platform,
            "title": title,
            "author": author,
            "source_url": source_url,
            "captured_year": year_norm,
            "license": DEFAULT_MEDIA_LICENSE,
            "public_status": DEFAULT_MEDIA_PUBLIC_STATUS,
            "preserve_original_annotations": True,
            "is_image_note": True,
            "landmarks": _dedup_strings(landmarks, field_name="landmarks"),
            "original_annotations": _dedup_strings(original_annotations, field_name="original_annotations"),
            "three_checks": merged_tc,
            "updated_at": now_iso,
        }
    )
    if summary:
        record["summary"] = summary.strip()
    if local_rel_dir:
        record["local_rel_dir"] = local_rel_dir.strip()
    if slides is not None:
        record["slides"] = slides
    else:
        record.pop("slides", None)
        record.pop("slide_count", None)

    # Validate against local slide files and copyright constraints before writing manifest.
    parsed = normalize_aerial_manifest_record(
        record,
        media_root=resolved_media_root,
        private_root=private_root,
    )
    assert parsed is not None
    sanitized_item, _ = parsed
    record["slide_count"] = sanitized_item["slide_count"]
    record["landmarks"] = sanitized_item["landmarks"]
    record["original_annotations"] = sanitized_item["original_annotations"]
    merged_canon = _dedup_strings(
        [
            *(existing_canon if isinstance(existing_canon, list) else []),
            *sanitized_item["canonical_places"],
        ],
        field_name="canonical_places",
    )
    record["canonical_places"] = merged_canon
    if "slides" not in record:
        record["slides"] = [
            {
                "index": s["index"],
                "filename": s["filename"],
                "title": s["title"],
                "landmarks": s["landmarks"],
                "original_annotations": s["original_annotations"],
            }
            for s in sanitized_item["slides"]
        ]

    updated_rows: list[dict[str, Any]] = []
    replaced = False
    for row in existing_rows:
        if row.get("item_id") == item_id:
            record["created_at"] = str(row.get("created_at") or now_iso)
            updated_rows.append(record)
            replaced = True
        else:
            updated_rows.append(row)
    if not replaced:
        record["created_at"] = now_iso
        updated_rows.append(record)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=manifest_path.parent, prefix=f".{manifest_path.name}.", delete=False
    ) as handle:
        tmp_path = Path(handle.name)
        for item in updated_rows:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    tmp_path.replace(manifest_path)
    return record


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

    aerial_report = prepare_aerial_panoramas(root, check_only=check_only, verify=verify)
    return {
        "entries": len(output), "pending_review": sum(e["verification_status"] != "reviewed" for e in output),
        "context_citations": linked, "unlinked_citations": pending, "alternative_places": len(changed),
        "available_photos": len(checked_photos), "withheld_photos": len(withheld),
        "notes": len(checklist), "variants": sum(len(n["variants"]) for n in checklist),
        "files": len(files), "bytes": sum(map(len, files.values())),
        **aerial_report,
    }


def _split_csv_items(raw: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,，]", raw) if part.strip()]


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root directory")
    parser.add_argument(
        "--aerial-only",
        action="store_true",
        help="Prepare/verify only local aerial panorama data (site/local/aerial/) from media_manifest.jsonl",
    )
    parser.add_argument(
        "--register-aerial",
        action="store_true",
        help="Register or update an aerial panorama item in data/private/media/media_manifest.jsonl",
    )
    parser.add_argument("--item-id", default="", help="Media item_id for --register-aerial")
    parser.add_argument("--title", default="", help="Display title for --register-aerial")
    parser.add_argument("--author", default="", help="Original creator attribution for --register-aerial")
    parser.add_argument("--source-url", default="", help="Original HTTP/HTTPS URL for --register-aerial")
    parser.add_argument("--platform", default="douyin", help="Source platform (default: douyin)")
    parser.add_argument("--captured-year", default="unknown", help="Capture year integer or 'unknown'")
    parser.add_argument("--landmarks", default="", help="Comma-separated landmark names for --register-aerial")
    parser.add_argument(
        "--original-annotations",
        default="",
        help="Comma-separated original in-image place annotations for --register-aerial",
    )
    parser.add_argument(
        "--slides-json",
        type=Path,
        default=None,
        help="Optional JSON file containing per-slide metadata list for --register-aerial",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check dependencies without writing the local edition")
    mode.add_argument("--verify", action="store_true", help="Compare the current export with the private inputs without writing")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        if args.register_aerial:
            if args.check or args.verify:
                parser.error("--register-aerial cannot be combined with --check or --verify")
            raw_year: str | int = args.captured_year.strip()
            if raw_year.isdigit():
                raw_year = int(raw_year)
            slides_spec = None
            if args.slides_json is not None:
                slides_spec = json.loads(args.slides_json.read_text(encoding="utf-8-sig"))
            rec = upsert_aerial_manifest_item(
                root,
                item_id=args.item_id.strip(),
                title=args.title.strip(),
                author=args.author.strip(),
                source_url=args.source_url.strip(),
                captured_year=raw_year,
                platform=args.platform.strip() or "douyin",
                landmarks=_split_csv_items(args.landmarks),
                original_annotations=_split_csv_items(args.original_annotations),
                slides=slides_spec,
            )
            if args.aerial_only:
                report = prepare_aerial_panoramas(root)
                print(json.dumps({"registered": rec["item_id"], **report}, ensure_ascii=False))
            else:
                print(json.dumps({"registered": rec["item_id"], "slide_count": rec["slide_count"]}, ensure_ascii=False))
            return 0

        if args.aerial_only:
            report = prepare_aerial_panoramas(root, check_only=args.check, verify=args.verify)
        else:
            report = prepare_reader(root, check_only=args.check, verify=args.verify)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
