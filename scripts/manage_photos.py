#!/usr/bin/env python3
"""Four-stage lossless photo inventory, cross-verification, review, and WebP export pipeline for AI Zhangqiu.

Private workspace (always gitignored):
  data/private/photos/
    originals/              Read-only local mirror when pulling from Google Drive or Takeout ZIP
    proxies/                1024px auto-rotated JPEG proxies for subagent visual inspection
    review_batches/         Per-batch Markdown review tables, JSON packs, and numbered contact sheets
    photo_manifest.jsonl    Single source of truth for all discovered ZQ-IMG-xxxx photo assets

Public output (ONLY for user-approved CC BY 4.0 photos):
  site/assets/photos/ZQ-IMG-xxxx.webp   EXIF/GPS-stripped, 100-250 KiB (hard cap < 480 KiB)
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import hashlib
import io
import json
import math
import mimetypes
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Iterable
import zipfile

try:
    from PIL import Image, ImageDraw, ImageOps
except ImportError:  # pragma: no cover - optional when only reading JSONL manifests
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]

HAS_PILLOW_HEIF = False
if Image is not None:
    try:
        import pillow_heif  # type: ignore[import-not-found]

        pillow_heif.register_heif_opener()
        HAS_PILLOW_HEIF = True
    except ImportError:
        HAS_PILLOW_HEIF = False

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from catalog_specs import BOOK_CATALOG_SPECS  # noqa: E402
from entity_aliases import CANONICAL_PLACE_ALIASES, canonicalize_places  # noqa: E402
from places_registry import (  # noqa: E402
    PLACES_REGISTRY,
    ZHANGQIU_WGS84_BOUNDS,
    resolve_place,
)

DEFAULT_PHOTOS_DIR = ROOT / "data" / "private" / "photos"
DEFAULT_MANIFEST_PATH = DEFAULT_PHOTOS_DIR / "photo_manifest.jsonl"
DEFAULT_WEB_ASSETS_DIR = ROOT / "site" / "assets" / "photos"
DEFAULT_LOCAL_ENTRIES_PATH = ROOT / "site" / "data" / "entries.local.json"
DEFAULT_CURATED_JSONL_PATH = ROOT / "data" / "private" / "curated" / "canonical_entries.jsonl"
DEFAULT_PARSED_ROOT = ROOT / "data" / "private" / "drive_mirror" / "parsed"
DEFAULT_DRIVE_PHOTOS_REMOTE = "gdrive:AI-Cloud-Hub/research/zhangqiu/photos"

DEFAULT_LICENSE = "CC BY 4.0"
DEFAULT_ATTRIBUTION = "摄影：rayshine / 来源：AI章丘（github.com/RayshineRen/zhangqiu）"

ASSET_ID_RE = re.compile(r"^ZQ-IMG-(\d{4,})$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PAGE_MARKER_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")
EXPLICIT_YEAR_RE = re.compile(r"(?<!\d)(18[4-9]\d|19\d{2}|20[0-2]\d)\s*年(?!前|多|来|历史|以后)")
ISO_YEAR_RE = re.compile(r"(?<!\d)(18[4-9]\d|19\d{2}|20[0-2]\d)[-_/.年](0?[1-9]|1[0-2])(?:[-_/.月](0?[1-9]|[12]\d|3[01]))?")

HEIF_SUFFIXES = frozenset({".heic", ".heif"})
SUPPORTED_IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"})
UNSUPPORTED_RAW_SUFFIXES = frozenset({".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".rw2", ".psd"})
GENERIC_CORPUS_STOP_TERMS = frozenset(
    {"章丘", "章丘县", "章丘市", "章丘区", "济南", "济南市", "山东", "山东省", "中国", "街道", "有限公司", "商店", "饭店", "欢迎光临"}
)

ALLOWED_PUBLIC_STATUSES = frozenset({"not_cleared", "approved", "rejected"})
ALLOWED_SIDES = frozenset({"single", "front", "back", "album_page"})
ALLOWED_ROLES = frozenset(
    {
        "historical_photo",
        "field_photo",
        "heritage_photo",
        "folklore_photo",
        "streetscape",
        "architecture",
        "landscape",
        "document_scan",
        "photo_back_note",
    }
)
ALLOWED_TIME_BASES = frozenset(
    {
        "exif",
        "takeout_metadata",
        "back_inscription",
        "signage_corpus_inference",
        "user_confirmed",
        "unknown",
    }
)
PRIVATE_ASSET_KEYS = frozenset(
    {
        "drive_file_id",
        "drive_url",
        "local_path",
        "local_original_path",
        "original_filename",
        "source_rel_path",
        "source_root",
        "exif_gps_wgs84",
        "takeout_metadata",
        "back_inscription_ocr",
        "access_token",
        "refresh_token",
    }
)

FRONT_STEM_RE = re.compile(r"^(.*?)(?:[_\-\s.]?(?:front|正面|正)|[_\-\s.](?:f|a))$", re.IGNORECASE)
BACK_STEM_RE = re.compile(r"^(.*?)(?:[_\-\s.]?(?:back|背面|反面|背|反)|[_\-\s.](?:b))$", re.IGNORECASE)

DEFAULT_TARGET_WEB_BYTES = 250 * 1024
HARD_MAX_WEB_BYTES = 480 * 1024
WEBP_COMPRESSION_LADDER: tuple[tuple[int, int], ...] = (
    (1600, 82),
    (1600, 76),
    (1440, 74),
    (1440, 68),
    (1280, 68),
    (1280, 60),
    (1080, 58),
    (960, 52),
    (800, 48),
)

EXIF_IFD_TAG = 0x8769
GPS_IFD_TAG = 0x8825
EXIF_TAG_MAKE = 271
EXIF_TAG_MODEL = 272
EXIF_TAG_ORIENTATION = 274
EXIF_TAG_DATETIME = 306
EXIF_TAG_DATETIME_ORIGINAL = 36867
EXIF_TAG_DATETIME_DIGITIZED = 36868

GPS_TAG_LAT_REF = 1
GPS_TAG_LAT = 2
GPS_TAG_LON_REF = 3
GPS_TAG_LON = 4

MODERN_URBAN_LANDMARKS: dict[str, tuple[str, ...]] = {
    "明水": (
        "汇泉路",
        "双山大街",
        "明水大街",
        "绣水大街",
        "龙泉国际广场",
        "百脉泉公园",
        "明水古城",
        "章丘百货大楼",
        "章丘汽车站",
        "章丘火车站",
        "明水火车站",
        "明水小站",
        "唐人中心",
        "眼明泉",
        "净明泉",
        "东麻湾",
        "西麻湾",
    ),
    "绣惠": ("绣惠老城", "章丘老城", "绣惠西门", "绣惠南门", "金盘桥", "绣江河", "大成殿", "女郎山"),
    "双山": ("双山大街", "章丘政务中心", "齐鲁师范学院", "山财圣井", "东山湿地公园"),
    "龙山": ("城子崖", "龙山文化博物馆", "东平陵", "焦家遗址", "西河遗址"),
    "旧军": ("孟洛川", "瑞蚨祥", "谦祥益", "矜恕堂", "进修堂", "旧军孟"),
    "朱家峪": ("朱家峪", "朱家峪古村", "闯关东"),
    "三德范": ("三德范", "玄帝阁", "抬芯子", "扮玩"),
    "圣井": ("危山", "危山兵马俑", "大圣寺", "张乙郎庄"),
    "枣园": ("洛庄汉墓", "洛庄汉王陵"),
    "文祖": ("锦阳关", "三德范", "青野", "齐长城"),
    "垛庄": ("七星台", "三王峪", "红山翠谷", "百丈崖", "若临湖", "石匣"),
    "官庄": ("朱家峪", "闫家峪", "石门", "池凉泉"),
}

ZHANGQIU_DATING_ANCHORS: tuple[tuple[re.Pattern[str], str, int | None, int | None, str], ...] = (
    (re.compile(r"明水古城"), "2023年9月明水古城开园后", 2023, None, "画面出现「明水古城」标识/风貌"),
    (re.compile(r"章丘区"), "2016年9月撤市设区后", 2016, None, "画面出现「章丘区」行政称谓"),
    (re.compile(r"章丘市"), "1992年8月—2016年9月（章丘市时期）", 1992, 2016, "画面出现「章丘市」行政称谓"),
    (re.compile(r"章丘县"), "1992年8月撤县设市前（章丘县时期）", None, 1992, "画面出现「章丘县」行政称谓"),
    (
        re.compile(r"(?:人民公社|公社|生产大队|革命委员会|革委会)"),
        "1958—1984年（公社时期）",
        1958,
        1984,
        "画面出现公社/大队/革委会时代标识",
    ),
)


def now_iso_cn() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")


def compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def can_decode_heif() -> bool:
    return bool(HAS_PILLOW_HEIF or shutil.which("ffmpeg"))


def effective_supported_image_suffixes() -> frozenset[str]:
    if can_decode_heif():
        return SUPPORTED_IMAGE_SUFFIXES | HEIF_SUFFIXES
    return SUPPORTED_IMAGE_SUFFIXES


def effective_unsupported_raw_suffixes() -> frozenset[str]:
    if can_decode_heif():
        return UNSUPPORTED_RAW_SUFFIXES
    return UNSUPPORTED_RAW_SUFFIXES | HEIF_SUFFIXES


def open_image_transposed_rgb(image_path: Path) -> Image.Image:
    """Open an image (including iPhone .heic/.heif via pillow-heif or ffmpeg) as upright metadata-free RGB."""
    if Image is None or ImageOps is None:
        raise RuntimeError("Pillow is required for image processing")
    if image_path.suffix.lower() in HEIF_SUFFIXES and not HAS_PILLOW_HEIF:
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError(f"Cannot decode {image_path.name}: install pillow-heif or ffmpeg")
        proc = subprocess.run(
            [ffmpeg_bin, "-v", "error", "-i", str(image_path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            raise RuntimeError(f"ffmpeg failed decoding {image_path.name}: {proc.stderr.decode('utf-8', errors='replace').strip()}")
        with Image.open(io.BytesIO(proc.stdout)) as raw_img:
            transposed = ImageOps.exif_transpose(raw_img)
            clean_rgb = Image.new("RGB", transposed.size)
            clean_rgb.paste(transposed.convert("RGB"))
            return clean_rgb

    with Image.open(image_path) as raw_img:
        transposed = ImageOps.exif_transpose(raw_img)
        clean_rgb = Image.new("RGB", transposed.size)
        clean_rgb.paste(transposed.convert("RGB"))
        return clean_rgb


def compute_image_dhash(image_path: Path, hash_size: int = 8) -> str | None:
    """Compute 64-bit difference hash (16 hex chars) for near-duplicate detection."""
    try:
        img = open_image_transposed_rgb(image_path).convert("L").resize(
            (hash_size + 1, hash_size), Image.Resampling.LANCZOS
        )
        if hasattr(img, "get_flattened_data"):
            pixels = list(img.get_flattened_data())
        else:
            pixels = list(img.getdata())
    except Exception:
        return None
    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def hamming_distance_hex(a: str | None, b: str | None) -> int | None:
    if not a or not b or len(a) != len(b):
        return None
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except ValueError:
        return None


def _rational_to_float(val: Any) -> float | None:
    try:
        if isinstance(val, tuple) and len(val) == 2:
            num, den = val
            return float(num) / float(den) if float(den) != 0 else None
        return float(val)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _dms_to_decimal(dms: Any, ref: Any) -> float | None:
    if not isinstance(dms, (tuple, list)) or len(dms) != 3:
        return None
    parts = [_rational_to_float(p) for p in dms]
    if any(p is None or math.isnan(p) for p in parts):
        return None
    deg, mins, secs = parts[0], parts[1], parts[2]
    assert deg is not None and mins is not None and secs is not None
    dec = deg + mins / 60.0 + secs / 3600.0
    ref_str = str(ref or "").strip().upper()
    if ref_str in {"S", "W"}:
        dec = -abs(dec)
    return round(dec, 6)


def _normalize_exif_datetime(raw: Any) -> str | None:
    if not raw:
        return None
    text = str(raw).strip().replace("\x00", "")
    if not text:
        return None
    m = re.match(r"^(\d{4})[:\-/](\d{2})[:\-/](\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?", text)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1840 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31):
        return None
    if m.group(4) and m.group(5):
        sec = m.group(6) or "00"
        return f"{y:04d}-{mo:02d}-{d:02d}T{m.group(4)}:{m.group(5)}:{sec}"
    return f"{y:04d}-{mo:02d}-{d:02d}"


def extract_exif_metadata(image_path: Path) -> dict[str, Any]:
    """Extract safe EXIF summary (dimensions, orientation, camera, datetime, WGS84 GPS)."""
    info: dict[str, Any] = {
        "width": None,
        "height": None,
        "exif_datetime": None,
        "exif_camera": None,
        "exif_orientation": None,
        "exif_gps_wgs84": None,
    }
    try:
        with Image.open(image_path) as img:
            info["width"], info["height"] = img.size
            exif = img.getexif()
            if not exif:
                return info

            orient = exif.get(EXIF_TAG_ORIENTATION)
            if isinstance(orient, int) and 1 <= orient <= 8:
                info["exif_orientation"] = orient

            make = str(exif.get(EXIF_TAG_MAKE) or "").strip().replace("\x00", "")
            model = str(exif.get(EXIF_TAG_MODEL) or "").strip().replace("\x00", "")
            if model and make and model.lower().startswith(make.lower()):
                info["exif_camera"] = model
            elif make or model:
                info["exif_camera"] = " ".join(p for p in (make, model) if p)

            dt_candidates: list[Any] = []
            try:
                exif_ifd = exif.get_ifd(EXIF_IFD_TAG)
            except Exception:
                exif_ifd = {}
            if isinstance(exif_ifd, dict):
                dt_candidates.append(exif_ifd.get(EXIF_TAG_DATETIME_ORIGINAL))
                dt_candidates.append(exif_ifd.get(EXIF_TAG_DATETIME_DIGITIZED))
            dt_candidates.append(exif.get(EXIF_TAG_DATETIME))
            for cand in dt_candidates:
                parsed = _normalize_exif_datetime(cand)
                if parsed:
                    info["exif_datetime"] = parsed
                    break

            try:
                gps_ifd = exif.get_ifd(GPS_IFD_TAG)
            except Exception:
                gps_ifd = {}
            if isinstance(gps_ifd, dict) and gps_ifd:
                lat = _dms_to_decimal(gps_ifd.get(GPS_TAG_LAT), gps_ifd.get(GPS_TAG_LAT_REF))
                lon = _dms_to_decimal(gps_ifd.get(GPS_TAG_LON), gps_ifd.get(GPS_TAG_LON_REF))
                if (
                    lat is not None
                    and lon is not None
                    and -90.0 <= lat <= 90.0
                    and -180.0 <= lon <= 180.0
                    and not (abs(lat) < 1e-6 and abs(lon) < 1e-6)
                ):
                    info["exif_gps_wgs84"] = [lon, lat]
    except Exception:
        if image_path.suffix.lower() in HEIF_SUFFIXES and can_decode_heif():
            try:
                decoded = open_image_transposed_rgb(image_path)
                info["width"], info["height"] = decoded.size
            except Exception:
                return info
        return info
    return info


def find_takeout_sidecar(image_path: Path) -> Path | None:
    """Locate Google Photos Takeout JSON sidecar for an image (handles .supplemental-metadata & truncation)."""
    parent = image_path.parent
    name = image_path.name
    stem = image_path.stem
    suffix = image_path.suffix

    direct_candidates = [
        parent / f"{name}.supplemental-metadata.json",
        parent / f"{name}.json",
        parent / f"{stem}.json",
    ]
    # Handle Google Takeout duplicate-index quirk: IMG_1(1).JPG -> IMG_1.JPG(1).json / .supplemental-metadata(1).json
    dup_match = re.match(r"^(.*)\((\d+)\)$", stem)
    if dup_match:
        base, idx = dup_match.group(1), dup_match.group(2)
        direct_candidates.extend(
            [
                parent / f"{base}{suffix}.supplemental-metadata({idx}).json",
                parent / f"{base}{suffix}({idx}).json",
                parent / f"{base}({idx}).json",
            ]
        )

    for cand in direct_candidates:
        if cand.is_file():
            return cand

    # Google Takeout truncates combined sidecar base names around 46 chars
    prefix_46 = name[:46]
    if len(name) >= 35:
        for cand in sorted(parent.glob("*.json")):
            if cand.name.startswith(prefix_46):
                return cand
    return None


def parse_takeout_sidecar(sidecar_path: Path | None) -> dict[str, Any] | None:
    """Parse Google Photos Takeout sidecar JSON into normalized metadata."""
    if sidecar_path is None or not sidecar_path.is_file():
        return None
    try:
        raw = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None

    taken_iso: str | None = None
    taken_ts = (raw.get("photoTakenTime") or {}).get("timestamp")
    if taken_ts is not None:
        try:
            ts_int = int(str(taken_ts))
            if ts_int > 0:
                taken_iso = dt.datetime.fromtimestamp(
                    ts_int, tz=dt.timezone(dt.timedelta(hours=8))
                ).isoformat(timespec="seconds")
        except (ValueError, OSError, OverflowError):
            taken_iso = None

    gps: list[float] | None = None
    for geo_key in ("geoDataExif", "geoData"):
        geo = raw.get(geo_key)
        if not isinstance(geo, dict):
            continue
        lat = geo.get("latitude")
        lon = geo.get("longitude")
        if (
            isinstance(lat, (int, float))
            and isinstance(lon, (int, float))
            and -90.0 <= lat <= 90.0
            and -180.0 <= lon <= 180.0
            and not (abs(lat) < 1e-6 and abs(lon) < 1e-6)
        ):
            gps = [round(float(lon), 6), round(float(lat), 6)]
            break

    people = raw.get("people")
    people_count = len(people) if isinstance(people, list) else 0
    return {
        "sidecar_filename": sidecar_path.name,
        "title": str(raw.get("title") or "").strip() or None,
        "description": str(raw.get("description") or "").strip() or None,
        "photo_taken_iso": taken_iso,
        "gps_wgs84": gps,
        "people_count": people_count,
    }


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    rad = math.radians
    dlat = rad(lat2 - lat1)
    dlon = rad(lon2 - lon1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(rad(lat1)) * math.cos(rad(lat2)) * math.sin(dlon / 2.0) ** 2
    )
    return 6371.0 * 2.0 * math.asin(min(1.0, math.sqrt(a)))


def match_nearest_place_by_gps(
    lon: float,
    lat: float,
    *,
    max_distance_km: float = 12.0,
) -> tuple[dict[str, Any], float] | None:
    """Find the closest registered Zhangqiu WGS84 place if point falls inside Zhangqiu bounds."""
    min_lon, max_lon, min_lat, max_lat = ZHANGQIU_WGS84_BOUNDS
    if not (min_lon <= lon <= max_lon and min_lat <= lat <= max_lat):
        return None
    best_rec: dict[str, Any] | None = None
    best_dist = float("inf")
    for rec in PLACES_REGISTRY.values():
        coords = rec.get("coordinates")
        if not isinstance(coords, list) or len(coords) != 2:
            continue
        dist = _haversine_km(lon, lat, float(coords[0]), float(coords[1]))
        # Slight preference for exact_site / village_center when nearly tied (< 0.5 km)
        if dist < best_dist:
            best_dist = dist
            best_rec = rec
    if best_rec is not None and best_dist <= max_distance_km:
        return best_rec, round(best_dist, 3)
    return None


def discover_places_from_text(text: str) -> list[str]:
    """Extract canonical Zhangqiu place names from OCR text, filenames, or descriptions."""
    if not text or not text.strip():
        return []
    found: list[str] = []
    for head, variants in CANONICAL_PLACE_ALIASES.items():
        if head == "章丘":
            continue
        for variant in variants:
            if variant == "章丘城":
                if re.search(r"章丘城(?![市区镇])", text):
                    found.append(head)
                    break
            elif variant in text:
                found.append(head)
                break
    for township_or_place, markers in MODERN_URBAN_LANDMARKS.items():
        if any(m in text for m in markers):
            if township_or_place not in found:
                found.append(township_or_place)
    canon, _ = canonicalize_places(found)
    return canon


def infer_zhangqiu_dating_clues(text: str) -> dict[str, Any]:
    """Infer historical dating hints from visible signage, inscriptions, or filenames."""
    clues: list[str] = []
    explicit_year: int | None = None
    explicit_label: str | None = None

    if text:
        ym = EXPLICIT_YEAR_RE.search(text)
        if ym:
            explicit_year = int(ym.group(1))
            explicit_label = f"{explicit_year}年"
            clues.append(f"文本/画面明确出现年份「{explicit_label}」")
        else:
            iso_m = ISO_YEAR_RE.search(text)
            if iso_m:
                explicit_year = int(iso_m.group(1))
                explicit_label = f"{explicit_year}年{int(iso_m.group(2))}月"
                clues.append(f"文件名/文本含日期线索「{iso_m.group(0)}」")

        for pattern, label, _min_y, _max_y, reason in ZHANGQIU_DATING_ANCHORS:
            if pattern.search(text):
                clues.append(f"{reason} -> {label}")
                if explicit_label is None:
                    explicit_label = label

    return {
        "captured_year": explicit_year,
        "time_label": explicit_label,
        "clues": clues,
    }


def match_candidate_entries(
    canonical_places: list[str],
    place_id: str | None,
    text: str,
    entries: list[dict[str, Any]],
    *,
    captured_year: int | None = None,
    limit: int = 5,
) -> list[str]:
    """Rank existing Tier-1/Tier-2 Zhangqiu knowledge cards relevant to a photo."""
    if not entries:
        return []
    place_set = set(canonical_places)
    scored: list[tuple[int, str]] = []
    for entry in entries:
        eid = str(entry.get("entry_id") or "")
        if not eid:
            continue
        score = 0
        e_place_ids = {
            str(p.get("place_id"))
            for p in (entry.get("places") or [])
            if isinstance(p, dict) and p.get("place_id")
        }
        if place_id and place_id in e_place_ids:
            score += 6

        e_places = set(entry.get("canonical_places") or []) | set(entry.get("place_names") or [])
        specific_overlap = (place_set & e_places) - {"章丘"}
        score += len(specific_overlap) * 4

        title = str(entry.get("title") or "")
        for p in specific_overlap:
            if p and p in title:
                score += 2

        if text:
            for kw in (
                "百脉泉",
                "城子崖",
                "洛庄",
                "危山",
                "东平陵",
                "齐长城",
                "李清照",
                "李开先",
                "辛弃疾",
                "旧军",
                "祥字号",
                "瑞蚨祥",
                "绣惠",
                "明水",
                "朱家峪",
                "三德范",
                "芯子",
                "铁匠",
                "大圣寺",
                "赵八洞",
                "女郎山",
                "锦阳关",
            ):
                if kw in text and kw in title:
                    score += 3

        if score > 0 and captured_year is not None:
            sy = entry.get("start_year")
            ey = entry.get("end_year")
            if isinstance(sy, int) and isinstance(ey, int) and sy <= captured_year <= ey:
                score += 1
            elif isinstance(sy, int) and sy >= 1900 and abs(sy - captured_year) <= 30:
                score += 1

        if score >= 4:
            scored.append((score, eid))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [eid for _, eid in scored[:limit]]


def _parse_front_back_stem(stem: str) -> tuple[str, str]:
    """Return (side_role, normalized_base_stem) from filename conventions."""
    m_front = FRONT_STEM_RE.match(stem)
    if m_front and m_front.group(1).strip():
        return "front", m_front.group(1).strip().lower()
    m_back = BACK_STEM_RE.match(stem)
    if m_back and m_back.group(1).strip():
        return "back", m_back.group(1).strip().lower()
    return "single", stem.strip().lower()


def detect_front_back_pairs(records: list[dict[str, Any]]) -> int:
    """Detect front/back paper photo pairs by filename patterns and tight EXIF timestamp proximity."""
    pair_count = 0
    by_dir_base: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}

    for rec in records:
        if rec.get("paired_asset_id"):
            continue
        rel = Path(rec.get("source_rel_path") or rec.get("original_filename") or "")
        parent_key = rel.parent.as_posix().lower()
        role, base = _parse_front_back_stem(rel.stem)
        if role in {"front", "back"}:
            bucket = by_dir_base.setdefault((parent_key, base), {})
            bucket.setdefault(role, rec)

    for bucket in by_dir_base.values():
        front = bucket.get("front")
        back = bucket.get("back")
        if front and back and front["asset_id"] != back["asset_id"]:
            front["side"] = "front"
            front["paired_asset_id"] = back["asset_id"]
            front["pair_confidence"] = "filename"
            back["side"] = "back"
            back["paired_asset_id"] = front["asset_id"]
            back["pair_confidence"] = "filename"
            if "photo_back_note" not in back["roles"]:
                back["roles"] = ["photo_back_note"]
            back["public_status_suggestion"] = "not_cleared"
            pair_count += 1

    # Secondary hint: adjacent EXIF timestamps within <= 20s in the same directory
    by_dir: dict[str, list[tuple[dt.datetime, dict[str, Any]]]] = {}
    for rec in records:
        if rec.get("paired_asset_id") or not rec.get("exif_datetime"):
            continue
        try:
            parsed = dt.datetime.fromisoformat(str(rec["exif_datetime"]))
        except ValueError:
            continue
        rel = Path(rec.get("source_rel_path") or rec.get("original_filename") or "")
        by_dir.setdefault(rel.parent.as_posix().lower(), []).append((parsed, rec))

    for items in by_dir.values():
        items.sort(key=lambda pair: (pair[0], pair[1]["asset_id"]))
        idx = 0
        while idx + 1 < len(items):
            t1, r1 = items[idx]
            t2, r2 = items[idx + 1]
            delta = abs((t2 - t1).total_seconds())
            if 0 < delta <= 20 and r1.get("dhash") != r2.get("dhash"):
                note = f"与 {r2['asset_id']} 拍摄仅间隔 {int(delta)} 秒，阶段二请核查是否为纸质老照片正反面翻拍对。"
                if note not in r1["uncertainties"]:
                    r1["uncertainties"].append(note)
                if r1.get("pair_confidence") is None:
                    r1["pair_confidence"] = "timestamp_hint"
                idx += 2
            else:
                idx += 1

    return pair_count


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


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    if path.exists() and path.is_symlink():
        raise ValueError(f"Refusing symlink target: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        fp.write(data)
    tmp.replace(path)


def load_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    if not manifest_path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line_no, raw in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError(f"{manifest_path.name}:{line_no}: record must be a JSON object")
        records.append(obj)
    return records


def save_manifest(manifest_path: Path, records: list[dict[str, Any]]) -> None:
    ordered = sorted(records, key=lambda r: str(r.get("asset_id") or ""))
    lines = [json.dumps(rec, ensure_ascii=False) for rec in ordered]
    _atomic_write_text(manifest_path, ("\n".join(lines) + "\n") if lines else "")


def next_asset_id(existing_records: list[dict[str, Any]]) -> int:
    max_num = 0
    for rec in existing_records:
        m = ASSET_ID_RE.match(str(rec.get("asset_id") or ""))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return max_num + 1


def generate_inspection_proxy(src_path: Path, proxy_path: Path, *, max_edge: int = 1024) -> bool:
    """Create an auto-rotated, EXIF-free 1024px JPEG proxy under data/private/photos/proxies/."""
    try:
        img = open_image_transposed_rgb(src_path)
        img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=82, optimize=True)
        _atomic_write_bytes(proxy_path, buf.getvalue())
        return True
    except Exception:
        return False


def _sync_source_to_local(source_spec: str, originals_root: Path) -> tuple[Path, str]:
    """Resolve local folder, Takeout ZIP, or rclone gdrive:... source into a read-only local directory."""
    if re.match(r"^[A-Za-z0-9_-]{2,}:", source_spec) and not re.match(r"^[A-Za-z]:[\\/]", source_spec):
        # rclone remote path (e.g. gdrive:章丘/老照片/)
        remote_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", source_spec.split(":", 1)[1].strip("/")) or "remote"
        target_dir = originals_root / remote_slug
        target_dir.mkdir(parents=True, exist_ok=True)
        cmd = ["rclone", "copy", "--ignore-existing", source_spec, str(target_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"rclone copy failed ({proc.returncode}): {proc.stderr.strip()}")
        return target_dir, "gdrive"

    src_path = Path(source_spec).expanduser().resolve()
    if src_path.is_file() and src_path.suffix.lower() == ".zip":
        extract_dir = originals_root / src_path.stem
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                rel = PurePosixPath(member.filename.replace("\\", "/"))
                if rel.is_absolute() or ".." in rel.parts:
                    raise ValueError(f"Refusing unsafe zip member path: {member.filename!r}")
                sfx = rel.suffix.lower()
                if sfx not in (SUPPORTED_IMAGE_SUFFIXES | HEIF_SUFFIXES) and sfx not in UNSUPPORTED_RAW_SUFFIXES and sfx != ".json":
                    continue
                dest = extract_dir / Path(*rel.parts)
                if dest.exists():
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src_fp, dest.open("wb") as dst_fp:
                    shutil.copyfileobj(src_fp, dst_fp)
        return extract_dir, "google_photos_takeout"

    if not src_path.is_dir():
        raise FileNotFoundError(f"Photo source directory not found: {source_spec}")

    # Auto-detect Google Photos Takeout directory if sidecar JSON files exist
    has_takeout_json = any(
        p.name.endswith(".supplemental-metadata.json")
        or (p.suffix.lower() == ".json" and (p.parent / p.stem).exists())
        for p in list(src_path.rglob("*.json"))[:20]
    )
    return src_path, ("google_photos_takeout" if has_takeout_json else "local")


def scan_photos(
    *,
    source_spec: str,
    photos_dir: Path = DEFAULT_PHOTOS_DIR,
    manifest_path: Path | None = None,
    entries_path: Path | None = DEFAULT_LOCAL_ENTRIES_PATH,
    default_license: str = DEFAULT_LICENSE,
    default_attribution: str = DEFAULT_ATTRIBUTION,
    create_proxies: bool = True,
) -> dict[str, Any]:
    """Stage 1: Lossless read-only inventory, SHA-256 dedup, EXIF/Takeout/GPS extraction & pairing."""
    manifest_file = manifest_path or (photos_dir / "photo_manifest.jsonl")
    originals_dir = photos_dir / "originals"
    proxies_dir = photos_dir / "proxies"
    local_root, source_origin = _sync_source_to_local(source_spec, originals_dir)

    existing = load_manifest(manifest_file)
    by_sha: dict[str, dict[str, Any]] = {
        str(rec["original_sha256"]): rec for rec in existing if rec.get("original_sha256")
    }
    next_num = next_asset_id(existing)

    local_entries: list[dict[str, Any]] = []
    if entries_path is not None and entries_path.is_file():
        try:
            local_entries = json.loads(entries_path.read_text(encoding="utf-8")).get("entries", [])
        except (OSError, json.JSONDecodeError):
            local_entries = []

    now = now_iso_cn()
    added_ids: list[str] = []
    duplicate_files: list[str] = []
    unsupported_files: list[str] = []
    exif_dated = 0
    gps_found = 0

    supported_suffixes = effective_supported_image_suffixes()
    unsupported_suffixes = effective_unsupported_raw_suffixes()
    all_files = sorted(
        (p for p in local_root.rglob("*") if p.is_file()),
        key=lambda p: (p.relative_to(local_root).as_posix().lower(), p.relative_to(local_root).as_posix()),
    )
    for img_path in all_files:
        sfx = img_path.suffix.lower()
        rel_posix = img_path.relative_to(local_root).as_posix()
        if sfx in unsupported_suffixes:
            unsupported_files.append(rel_posix)
            continue
        if sfx not in supported_suffixes:
            continue

        sha256 = compute_file_sha256(img_path)
        if sha256 in by_sha:
            prev = by_sha[sha256]
            if rel_posix != prev.get("source_rel_path"):
                dups = prev.setdefault("duplicate_rel_paths", [])
                if rel_posix not in dups:
                    dups.append(rel_posix)
                    prev["updated_at"] = now
            duplicate_files.append(rel_posix)
            continue

        asset_id = f"ZQ-IMG-{next_num:04d}"
        next_num += 1

        exif_info = extract_exif_metadata(img_path)
        sidecar_path = find_takeout_sidecar(img_path)
        takeout_info = parse_takeout_sidecar(sidecar_path)
        dhash = compute_image_dhash(img_path)

        near_dup_of: str | None = None
        if dhash:
            for prev_rec in existing:
                dist = hamming_distance_hex(dhash, prev_rec.get("dhash"))
                if dist is not None and dist <= 4:
                    near_dup_of = str(prev_rec["asset_id"])
                    break

        # Date inference priority: EXIF -> Takeout -> filename/description clues -> unknown
        captured_year: int | None = None
        time_label: str | None = None
        time_basis = "unknown"
        if exif_info["exif_datetime"]:
            exif_dated += 1
            captured_year = int(exif_info["exif_datetime"][:4])
            time_label = exif_info["exif_datetime"][:10]
            time_basis = "exif"
        elif takeout_info and takeout_info.get("photo_taken_iso"):
            captured_year = int(str(takeout_info["photo_taken_iso"])[:4])
            time_label = str(takeout_info["photo_taken_iso"])[:10]
            time_basis = "takeout_metadata"

        hint_text = " ".join(
            part
            for part in (
                rel_posix,
                (takeout_info or {}).get("title") or "",
                (takeout_info or {}).get("description") or "",
            )
            if part
        )
        dating = infer_zhangqiu_dating_clues(hint_text)
        if time_basis == "unknown" and (dating["captured_year"] or dating["time_label"]):
            captured_year = dating["captured_year"]
            time_label = dating["time_label"]
            time_basis = "signage_corpus_inference"

        # Spatial inference: GPS (EXIF -> Takeout) + text aliases
        gps_coords = exif_info["exif_gps_wgs84"] or (takeout_info or {}).get("gps_wgs84")
        coord_source: str | None = None
        if exif_info["exif_gps_wgs84"]:
            coord_source = "exif_gps_unverified"
            gps_found += 1
        elif (takeout_info or {}).get("gps_wgs84"):
            coord_source = "takeout_gps_unverified"
            gps_found += 1

        place_id: str | None = None
        place_name: str | None = None
        coordinates_wgs84: list[float] | None = None
        coord_precision: str | None = None
        place_names = discover_places_from_text(hint_text)
        corpus_clues = list(dating["clues"])
        uncertainties: list[str] = []

        if gps_coords is not None:
            nearest = match_nearest_place_by_gps(gps_coords[0], gps_coords[1])
            if nearest is not None:
                nearest_rec, dist_km = nearest
                place_id = nearest_rec["place_id"]
                place_name = nearest_rec["name"]
                coordinates_wgs84 = list(gps_coords)
                coord_precision = "exact_site" if dist_km <= 0.5 else "approximate_area"
                if place_name not in place_names:
                    place_names.insert(0, place_name)
                corpus_clues.append(f"GPS 落点距「{place_name}」约 {dist_km:.2f} km（待人工复核坐标系）")
            else:
                uncertainties.append("EXIF/Takeout GPS 坐标位于章丘标准边界外，请核实拍摄地点。")

        canon_places, _ = canonicalize_places(place_names)
        if place_id is None and canon_places:
            for cand_place in canon_places:
                resolved = resolve_place(cand_place)
                if resolved is not None:
                    place_id = resolved["place_id"]
                    place_name = resolved["name"]
                    coordinates_wgs84 = list(resolved["coordinates"])
                    coord_source = "places_registry"
                    coord_precision = resolved["precision"]
                    break

        if time_basis == "unknown":
            uncertainties.append("缺少 EXIF 拍摄时间，待结合画面线索或用户口述确认年代。")
        if place_id is None:
            uncertainties.append("尚未定位到具体章丘镇街或地标，待阶段二视觉考证。")
        if near_dup_of:
            uncertainties.append(f"画面感知哈希与 {near_dup_of} 高度相似，疑似连拍或重复扫描。")

        has_portraits = bool((takeout_info or {}).get("people_count", 0) > 0)
        # Prior to Stage-2 visual inspection, every scanned photo starts conservative as not_cleared.
        suggestion = "not_cleared"

        proxy_rel: str | None = None
        if create_proxies:
            proxy_file = proxies_dir / f"{asset_id}.jpg"
            if generate_inspection_proxy(img_path, proxy_file):
                try:
                    proxy_rel = proxy_file.relative_to(ROOT).as_posix()
                except ValueError:
                    proxy_rel = str(proxy_file)

        candidate_entry_ids = match_candidate_entries(
            canon_places,
            place_id,
            hint_text,
            local_entries,
            captured_year=captured_year,
        )

        mime_guess, _ = mimetypes.guess_type(img_path.name)
        record: dict[str, Any] = {
            "schema_version": 1,
            "asset_id": asset_id,
            "original_sha256": sha256,
            "dhash": dhash,
            "near_duplicate_of": near_dup_of,
            "source_origin": source_origin,
            "source_root": source_spec,
            "source_rel_path": rel_posix,
            "original_filename": img_path.name,
            "duplicate_rel_paths": [],
            "local_original_path": str(img_path),
            "proxy_path": proxy_rel,
            "file_size_bytes": img_path.stat().st_size,
            "mime_type": mime_guess,
            "original_width": exif_info["width"],
            "original_height": exif_info["height"],
            "exif_datetime": exif_info["exif_datetime"],
            "exif_camera": exif_info["exif_camera"],
            "exif_orientation": exif_info["exif_orientation"],
            "exif_gps_wgs84": exif_info["exif_gps_wgs84"],
            "takeout_metadata": takeout_info,
            "side": "single",
            "paired_asset_id": None,
            "pair_confidence": None,
            "back_inscription_ocr": None,
            "title": None,
            "caption": (takeout_info or {}).get("description"),
            "roles": ["historical_photo"],
            "captured_year": captured_year,
            "time_label": time_label,
            "time_basis": time_basis,
            "place_names": place_names,
            "canonical_places": canon_places,
            "place_id": place_id,
            "place_name": place_name,
            "coordinates_wgs84": coordinates_wgs84,
            "coord_source": coord_source,
            "coord_precision": coord_precision,
            "visible_text_ocr": [],
            "visual_clues": [],
            "corpus_clues": corpus_clues,
            "has_identifiable_portraits": has_portraits,
            "public_status_suggestion": suggestion,
            "public_status": "not_cleared",
            "reviewed_by_user": False,
            "reviewed_at": None,
            "license": default_license,
            "attribution": default_attribution,
            "candidate_entry_ids": candidate_entry_ids,
            "linked_entry_ids": [],
            "uncertainties": uncertainties,
            "notes": None,
            "web_asset_path": None,
            "web_asset_sha256": None,
            "web_asset_bytes": None,
            "web_width": None,
            "web_height": None,
            "created_at": now,
            "updated_at": now,
        }
        existing.append(record)
        by_sha[sha256] = record
        added_ids.append(asset_id)

    pairs_detected = detect_front_back_pairs(existing)
    save_manifest(manifest_file, existing)
    return {
        "manifest": str(manifest_file),
        "source_origin": source_origin,
        "total_records": len(existing),
        "newly_added": len(added_ids),
        "added_ids": added_ids,
        "exact_duplicates_skipped": len(duplicate_files),
        "unsupported_raw_files": unsupported_files,
        "exif_dated_new": exif_dated,
        "gps_found_new": gps_found,
        "front_back_pairs_detected": pairs_detected,
    }


def render_contact_sheet(
    batch_records: list[dict[str, Any]],
    *,
    output_path: Path,
    cols: int = 4,
    thumb_w: int = 320,
    thumb_h: int = 240,
    label_h: int = 34,
) -> Path | None:
    """Render a numbered private thumbnail contact sheet for quick batch visual review."""
    if not batch_records:
        return None
    rows = math.ceil(len(batch_records) / cols)
    pad = 12
    cell_w = thumb_w + pad
    cell_h = thumb_h + label_h + pad
    canvas_w = cols * cell_w + pad
    canvas_h = rows * cell_h + pad

    sheet = Image.new("RGB", (canvas_w, canvas_h), (244, 240, 231))
    draw = ImageDraw.Draw(sheet)

    for idx, rec in enumerate(batch_records):
        row = idx // cols
        col = idx % cols
        x0 = pad + col * cell_w
        y0 = pad + row * cell_h

        # Cell frame
        draw.rectangle([x0, y0, x0 + thumb_w, y0 + thumb_h + label_h], fill=(251, 249, 244), outline=(196, 198, 184))

        src_candidate = None
        if rec.get("proxy_path"):
            p = Path(rec["proxy_path"])
            if not p.is_absolute():
                p = ROOT / p
            if p.is_file():
                src_candidate = p
        if src_candidate is None and rec.get("local_original_path"):
            p = Path(rec["local_original_path"])
            if p.is_file():
                src_candidate = p

        if src_candidate is not None:
            try:
                im = open_image_transposed_rgb(src_candidate)
                im.thumbnail((thumb_w - 8, thumb_h - 8), Image.Resampling.LANCZOS)
                px = x0 + (thumb_w - im.width) // 2
                py = y0 + (thumb_h - im.height) // 2
                sheet.paste(im, (px, py))
            except Exception:
                draw.text((x0 + 12, y0 + thumb_h // 2), "UNREADABLE", fill=(165, 76, 49))

        side_tag = f" [{rec['side']}]" if rec.get("side") not in (None, "single") else ""
        label = f"#{idx + 1} {rec['asset_id']}{side_tag}"
        draw.rectangle([x0, y0 + thumb_h, x0 + thumb_w, y0 + thumb_h + label_h], fill=(38, 46, 41))
        draw.text((x0 + 10, y0 + thumb_h + 10), label, fill=(248, 245, 236))

    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=84, optimize=True)
    _atomic_write_bytes(output_path, buf.getvalue())
    return output_path


def prepare_review_batch(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    batches_dir: Path | None = None,
    batch_name: str = "batch-001",
    batch_size: int = 10,
    include_reviewed: bool = False,
) -> dict[str, Any]:
    """Select the next 10-15 unreviewed photos (keeping front/back pairs together) + generate contact sheet."""
    records = load_manifest(manifest_path)
    by_id = {rec["asset_id"]: rec for rec in records}
    out_dir = batches_dir or (manifest_path.parent / "review_batches")
    out_dir.mkdir(parents=True, exist_ok=True)

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rec in records:
        if len(selected) >= batch_size:
            break
        if not include_reviewed and rec.get("reviewed_by_user"):
            continue
        aid = rec["asset_id"]
        if aid in seen:
            continue
        selected.append(rec)
        seen.add(aid)
        paired = rec.get("paired_asset_id")
        if paired and paired in by_id and paired not in seen:
            selected.append(by_id[paired])
            seen.add(paired)

    sheet_path = out_dir / f"{batch_name}_sheet.jpg"
    rendered_sheet = render_contact_sheet(selected, output_path=sheet_path)

    # Split into 5-image subagent chunks to keep vision context bounded
    chunks: list[list[dict[str, Any]]] = []
    chunk_size = 5
    for start in range(0, len(selected), chunk_size):
        chunk = [
            {
                "batch_index": start + offset + 1,
                "asset_id": r["asset_id"],
                "original_filename": r["original_filename"],
                "proxy_path": r.get("proxy_path"),
                "side": r.get("side"),
                "paired_asset_id": r.get("paired_asset_id"),
                "exif_datetime": r.get("exif_datetime"),
                "place_name": r.get("place_name"),
            }
            for offset, r in enumerate(selected[start : start + chunk_size])
        ]
        chunks.append(chunk)

    pack = {
        "batch_name": batch_name,
        "created_at": now_iso_cn(),
        "count": len(selected),
        "contact_sheet": str(rendered_sheet) if rendered_sheet else None,
        "asset_ids": [r["asset_id"] for r in selected],
        "subagent_chunks": chunks,
    }
    pack_path = out_dir / f"{batch_name}.json"
    _atomic_write_text(pack_path, json.dumps(pack, ensure_ascii=False, indent=2) + "\n")
    return pack


def search_parsed_corpus_clues(
    terms: Iterable[str],
    parsed_root: Path | None,
    *,
    max_clues: int = 5,
    book_pages_cache: dict[str, tuple[str, str, dict[int, str]]] | None = None,
) -> list[str]:
    """Search local parsed full.md volumes for specific OCR signage/landmark terms and return page-cited clues."""
    if parsed_root is None or not parsed_root.is_dir():
        return []

    filtered_terms: list[str] = []
    seen_terms: set[str] = set()
    for raw in terms:
        t = str(raw or "").strip()
        if len(t) < 2 or len(t) > 16 or t in GENERIC_CORPUS_STOP_TERMS or t in seen_terms:
            continue
        seen_terms.add(t)
        filtered_terms.append(t)
    if not filtered_terms:
        return []

    # Prioritize longer, more specific landmark/signage strings first
    filtered_terms.sort(key=lambda s: (-len(s), s))

    cache = book_pages_cache if book_pages_cache is not None else {}
    if not cache:
        spec_by_slug = {spec["book_slug"]: (spec["source_id"], spec["title"]) for spec in BOOK_CATALOG_SPECS}
        for book_dir in sorted(parsed_root.iterdir(), key=lambda p: p.name):
            full_md = book_dir / "full.md"
            if not book_dir.is_dir() or not full_md.is_file():
                continue
            sid, title = spec_by_slug.get(book_dir.name, (book_dir.name, book_dir.name))
            raw_text = full_md.read_text(encoding="utf-8", errors="replace")
            matches = list(PAGE_MARKER_RE.finditer(raw_text))
            pages: dict[int, str] = {}
            for idx, m in enumerate(matches):
                pno = int(m.group(1))
                start = m.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_text)
                pages[pno] = raw_text[start:end]
            cache[book_dir.name] = (sid, title, pages)

    clues: list[str] = []
    used_books: set[str] = set()
    for term in filtered_terms:
        if len(clues) >= max_clues:
            break
        for slug, (sid, title, pages) in cache.items():
            if len(clues) >= max_clues:
                break
            if slug in used_books and len(cache) > max_clues:
                continue
            for pno, page_text in pages.items():
                pos = page_text.find(term)
                if pos == -1:
                    continue
                snippet = re.sub(r"\s+", " ", page_text[max(0, pos - 24) : pos + len(term) + 36]).strip()
                clues.append(f"《{title}》（{sid} p.{pno}）提及「{term}」：…{snippet}…")
                used_books.add(slug)
                break
    return clues


def apply_visual_findings_and_cross_check(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    findings: list[dict[str, Any]],
    entries_path: Path | None = DEFAULT_LOCAL_ENTRIES_PATH,
    parsed_root: Path | None = None,
) -> dict[str, Any]:
    """Merge Stage-2 subagent vision OCR & clues with corpus/gazetteer cross-verification."""
    records = load_manifest(manifest_path)
    by_id = {rec["asset_id"]: rec for rec in records}

    local_entries: list[dict[str, Any]] = []
    if entries_path is not None and entries_path.is_file():
        local_entries = json.loads(entries_path.read_text(encoding="utf-8")).get("entries", [])

    corpus_cache: dict[str, tuple[str, str, dict[int, str]]] = {}
    now = now_iso_cn()
    updated_ids: list[str] = []

    for item in findings:
        aid = str(item.get("asset_id") or "")
        if aid not in by_id:
            raise ValueError(f"Unknown asset_id in findings: {aid!r}")
        rec = by_id[aid]

        if item.get("side") in ALLOWED_SIDES:
            rec["side"] = item["side"]
        if item.get("paired_asset_id"):
            rec["paired_asset_id"] = str(item["paired_asset_id"])
            rec["pair_confidence"] = "visual_verified"
        if isinstance(item.get("back_inscription_ocr"), str):
            rec["back_inscription_ocr"] = item["back_inscription_ocr"].strip() or None
        if isinstance(item.get("visible_text_ocr"), list):
            rec["visible_text_ocr"] = [str(t).strip() for t in item["visible_text_ocr"] if str(t).strip()]
        if isinstance(item.get("visual_clues"), list):
            rec["visual_clues"] = [str(t).strip() for t in item["visual_clues"] if str(t).strip()]
        if isinstance(item.get("title"), str) and item["title"].strip():
            rec["title"] = item["title"].strip()
        if isinstance(item.get("caption"), str) and item["caption"].strip():
            rec["caption"] = item["caption"].strip()
        if isinstance(item.get("roles"), list):
            valid_roles = [r for r in item["roles"] if r in ALLOWED_ROLES]
            if valid_roles:
                rec["roles"] = valid_roles

        # Propagate back inscription text onto paired front photo if applicable
        combined_parts = [
            rec.get("source_rel_path") or "",
            rec.get("title") or "",
            rec.get("caption") or "",
            rec.get("back_inscription_ocr") or "",
            " ".join(rec.get("visible_text_ocr") or []),
            " ".join(rec.get("visual_clues") or []),
            " ".join(item.get("proposed_place_terms") or []),
        ]
        paired_id = rec.get("paired_asset_id")
        if paired_id and paired_id in by_id and by_id[paired_id].get("back_inscription_ocr"):
            combined_parts.append(str(by_id[paired_id]["back_inscription_ocr"]))
        combined_text = "\n".join(p for p in combined_parts if p)

        # Dating update (keep EXIF/user_confirmed precedence unless explicitly overridden)
        dating = infer_zhangqiu_dating_clues(combined_text)
        for clue in dating["clues"]:
            if clue not in rec["corpus_clues"]:
                rec["corpus_clues"].append(clue)

        if item.get("captured_year") is not None and rec.get("time_basis") not in {"exif", "user_confirmed"}:
            rec["captured_year"] = int(item["captured_year"])
            rec["time_label"] = str(item.get("time_label") or f"{rec['captured_year']}年")
            rec["time_basis"] = (
                "back_inscription"
                if rec.get("back_inscription_ocr") or (paired_id and by_id.get(paired_id, {}).get("back_inscription_ocr"))
                else "signage_corpus_inference"
            )
        elif rec.get("time_basis") == "unknown" and (dating["captured_year"] or dating["time_label"]):
            rec["captured_year"] = dating["captured_year"]
            rec["time_label"] = dating["time_label"]
            rec["time_basis"] = "signage_corpus_inference"

        # Spatial update
        new_places = list(rec.get("place_names") or [])
        for term in list(item.get("proposed_place_terms") or []) + discover_places_from_text(combined_text):
            cleaned = str(term).strip()
            if cleaned and cleaned not in new_places:
                new_places.append(cleaned)
        canon_places, _ = canonicalize_places(new_places)
        rec["place_names"] = new_places
        rec["canonical_places"] = canon_places

        if rec.get("place_id") is None and canon_places:
            for cand_place in canon_places:
                resolved = resolve_place(cand_place)
                if resolved is not None:
                    rec["place_id"] = resolved["place_id"]
                    rec["place_name"] = resolved["name"]
                    rec["coordinates_wgs84"] = list(resolved["coordinates"])
                    rec["coord_source"] = "places_registry"
                    rec["coord_precision"] = resolved["precision"]
                    break

        rec["candidate_entry_ids"] = match_candidate_entries(
            canon_places,
            rec.get("place_id"),
            combined_text,
            local_entries,
            captured_year=rec.get("captured_year"),
        )

        if parsed_root is not None:
            lookup_terms = list(rec.get("visible_text_ocr") or []) + list(item.get("proposed_place_terms") or [])
            for clue in search_parsed_corpus_clues(lookup_terms, parsed_root, max_clues=4, book_pages_cache=corpus_cache):
                if clue not in rec["corpus_clues"]:
                    rec["corpus_clues"].append(clue)

        # Conservative privacy rule: NEVER guess private identities; close-up portraits or backs default not_cleared
        has_portraits = bool(item.get("has_identifiable_portraits", rec.get("has_identifiable_portraits", False)))
        rec["has_identifiable_portraits"] = has_portraits
        if has_portraits or rec.get("side") == "back":
            rec["public_status_suggestion"] = "not_cleared"
        else:
            rec["public_status_suggestion"] = "approved"

        if isinstance(item.get("uncertainties"), list):
            rec["uncertainties"] = [str(u).strip() for u in item["uncertainties"] if str(u).strip()]

        rec["updated_at"] = now
        updated_ids.append(aid)

    save_manifest(manifest_path, records)
    return {"updated_count": len(updated_ids), "updated_ids": updated_ids}


def render_review_markdown(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    asset_ids: list[str] | None = None,
    output_path: Path | None = None,
    batch_name: str = "batch-001",
    contact_sheet_path: str | None = None,
) -> str:
    """Stage 3: Render an ultra-concise numbered Markdown review table for one-line human confirmation."""
    records = load_manifest(manifest_path)
    if asset_ids:
        id_set = set(asset_ids)
        order = {aid: idx for idx, aid in enumerate(asset_ids)}
        selected = sorted((r for r in records if r["asset_id"] in id_set), key=lambda r: order[r["asset_id"]])
    else:
        selected = [r for r in records if not r.get("reviewed_by_user")][:15]

    lines = [
        f"# 照片核对清单 · {batch_name}",
        "",
        f"- 批次数量：{len(selected)} 张",
        f"- 默认协议：`{selected[0]['license'] if selected else DEFAULT_LICENSE}`",
        f"- 默认署名：`{selected[0]['attribution'] if selected else DEFAULT_ATTRIBUTION}`",
    ]
    if contact_sheet_path:
        lines.append(f"- 编号缩略图拼版：`{contact_sheet_path}`")
    lines.extend(
        [
            "- **回复示例**：直接用大白话一句拍板即可，如 `“#1-#5 是1994年明水汇泉路，#6改绣惠老城门，#8含家人不公开，其余按此入库”`。",
            "",
            "| 编号 | Asset ID / 文件名 | 时空初判（年代 · 地点 · 依据） | 拟定标题与简述 | 公开建议 | 拟挂接条目 | 存疑点 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )

    def _cell(val: str) -> str:
        return val.replace("|", "\\|").replace("\n", " ").strip() or "—"

    for idx, rec in enumerate(selected, 1):
        side_note = f"（{rec['side']}，配对 {rec['paired_asset_id']}）" if rec.get("paired_asset_id") else ""
        id_col = f"`{rec['asset_id']}`<br>`{rec['original_filename']}`{side_note}"

        time_txt = rec.get("time_label") or (f"{rec['captured_year']}年" if rec.get("captured_year") else "年代待考")
        place_txt = rec.get("place_name") or (" / ".join(rec.get("canonical_places") or []) or "地点待考")
        basis_txt = rec.get("time_basis") or "unknown"
        spacetime_col = f"{time_txt} · {place_txt}（{basis_txt}）"

        title_txt = rec.get("title") or "（待拟标题）"
        caption_txt = rec.get("caption") or ""
        desc_col = f"**{title_txt}**" + (f"：{caption_txt}" if caption_txt else "")

        sugg = rec.get("public_status_suggestion", "not_cleared")
        priv_col = "可公开候选 (`approved`)" if sugg == "approved" else "私有留档 (`not_cleared`)"
        if rec.get("has_identifiable_portraits"):
            priv_col += " · 含近景人物"

        cands = ", ".join(f"`{eid}`" for eid in (rec.get("candidate_entry_ids") or [])[:3]) or "待选/新建"
        uncert_items = list(rec.get("uncertainties") or [])
        book_clues = [c for c in (rec.get("corpus_clues") or []) if c.startswith("《")][:2]
        if book_clues:
            uncert_items.append("文献互证：" + " / ".join(book_clues))
        uncert = "；".join(uncert_items) or "无明显存疑"

        lines.append(
            f"| #{idx} | {_cell(id_col)} | {_cell(spacetime_col)} | {_cell(desc_col)} | {_cell(priv_col)} | {_cell(cands)} | {_cell(uncert)} |"
        )

    md_text = "\n".join(lines) + "\n"
    if output_path is not None:
        _atomic_write_text(output_path, md_text)
    return md_text


def apply_review_decisions(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    decisions: list[dict[str, Any]],
    batch_asset_ids: list[str] | None = None,
    default_license: str = DEFAULT_LICENSE,
    default_attribution: str = DEFAULT_ATTRIBUTION,
) -> dict[str, Any]:
    """Apply user's confirmed batch decisions (by asset_id or #batch_index) to photo_manifest.jsonl."""
    records = load_manifest(manifest_path)
    by_id = {rec["asset_id"]: rec for rec in records}
    now = now_iso_cn()
    updated: list[str] = []

    for patch in decisions:
        aid = str(patch.get("asset_id") or "").strip()
        if not aid and "batch_index" in patch and batch_asset_ids:
            raw_idx = str(patch["batch_index"]).strip().lstrip("#")
            if raw_idx.isdigit():
                pos = int(raw_idx) - 1
                if 0 <= pos < len(batch_asset_ids):
                    aid = batch_asset_ids[pos]
        if aid not in by_id:
            raise ValueError(f"Unknown asset_id in review decisions: {aid!r} (patch={patch!r})")
        rec = by_id[aid]

        status = patch.get("public_status")
        if status is not None:
            if status not in ALLOWED_PUBLIC_STATUSES:
                raise ValueError(f"{aid}: invalid public_status {status!r}")
            rec["public_status"] = status

        if "title" in patch and patch["title"] is not None:
            rec["title"] = str(patch["title"]).strip() or None
        if "caption" in patch and patch["caption"] is not None:
            rec["caption"] = str(patch["caption"]).strip() or None
        if "captured_year" in patch:
            cy = patch["captured_year"]
            rec["captured_year"] = int(cy) if cy is not None else None
            if cy is not None and not patch.get("time_label"):
                rec["time_label"] = f"{int(cy)}年"
            rec["time_basis"] = "user_confirmed"
        if "time_label" in patch and patch["time_label"] is not None:
            rec["time_label"] = str(patch["time_label"]).strip() or None
            rec["time_basis"] = "user_confirmed"

        if "place_name" in patch or "place_id" in patch:
            raw_pname = str(patch.get("place_name") or "").strip()
            explicit_pid = str(patch.get("place_id") or "").strip() or None
            resolved = resolve_place(raw_pname) if raw_pname else None
            if resolved is None and explicit_pid:
                for p_rec in PLACES_REGISTRY.values():
                    if p_rec["place_id"] == explicit_pid:
                        resolved = p_rec
                        break
            if resolved is not None:
                rec["place_id"] = resolved["place_id"]
                rec["place_name"] = resolved["name"]
                if rec.get("coordinates_wgs84") is None or rec.get("coord_source") == "places_registry":
                    rec["coordinates_wgs84"] = list(resolved["coordinates"])
                    rec["coord_source"] = "places_registry"
                    rec["coord_precision"] = resolved["precision"]
                if resolved["name"] not in rec["place_names"]:
                    rec["place_names"].insert(0, resolved["name"])
            elif raw_pname:
                rec["place_name"] = raw_pname
                if explicit_pid:
                    rec["place_id"] = explicit_pid
                if raw_pname not in rec["place_names"]:
                    rec["place_names"].insert(0, raw_pname)
            canon_places, _ = canonicalize_places(rec["place_names"])
            rec["canonical_places"] = canon_places

        if "linked_entry_ids" in patch and isinstance(patch["linked_entry_ids"], list):
            rec["linked_entry_ids"] = [str(e).strip() for e in patch["linked_entry_ids"] if str(e).strip()]
        if "roles" in patch and isinstance(patch["roles"], list):
            valid_roles = [r for r in patch["roles"] if r in ALLOWED_ROLES]
            if valid_roles:
                rec["roles"] = valid_roles
        if "license" in patch and patch["license"]:
            rec["license"] = str(patch["license"]).strip()
        elif not rec.get("license"):
            rec["license"] = default_license
        if "attribution" in patch and patch["attribution"]:
            rec["attribution"] = str(patch["attribution"]).strip()
        elif not rec.get("attribution"):
            rec["attribution"] = default_attribution
        if "notes" in patch:
            rec["notes"] = str(patch["notes"]).strip() or None
        if "uncertainties" in patch and isinstance(patch["uncertainties"], list):
            rec["uncertainties"] = [str(u).strip() for u in patch["uncertainties"] if str(u).strip()]

        rec["reviewed_by_user"] = True
        rec["reviewed_at"] = now
        rec["updated_at"] = now
        updated.append(aid)

    save_manifest(manifest_path, records)
    return {"updated_count": len(updated), "updated_ids": updated}


def encode_stripped_webp(
    src_path: Path,
    dest_path: Path,
    *,
    target_max_bytes: int = DEFAULT_TARGET_WEB_BYTES,
    hard_max_bytes: int = HARD_MAX_WEB_BYTES,
) -> dict[str, Any]:
    """Export an EXIF/GPS-stripped, auto-rotated WebP derivative strictly within size limits."""
    clean_rgb = open_image_transposed_rgb(src_path)

    chosen_bytes: bytes | None = None
    chosen_size: tuple[int, int] = clean_rgb.size
    chosen_quality: int = WEBP_COMPRESSION_LADDER[-1][1]

    for max_edge, quality in WEBP_COMPRESSION_LADDER:
        candidate = clean_rgb.copy()
        candidate.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        candidate.save(buf, format="WEBP", quality=quality, method=6)
        raw_bytes = buf.getvalue()
        chosen_bytes = raw_bytes
        chosen_size = candidate.size
        chosen_quality = quality
        if len(raw_bytes) <= target_max_bytes:
            break

    assert chosen_bytes is not None
    if len(chosen_bytes) > hard_max_bytes:
        raise ValueError(
            f"{src_path.name}: compressed WebP ({len(chosen_bytes):,} B) still exceeds hard limit {hard_max_bytes:,} B"
        )

    _atomic_write_bytes(dest_path, chosen_bytes)

    # Mechanical post-write verification: zero EXIF metadata in exported WebP
    with Image.open(dest_path) as verify_img:
        if len(verify_img.getexif()) != 0 or "exif" in verify_img.info or "xmp" in verify_img.info:
            dest_path.unlink(missing_ok=True)
            raise ValueError(f"{dest_path.name}: exported WebP unexpectedly retained EXIF/XMP metadata")

    return {
        "bytes": len(chosen_bytes),
        "sha256": hashlib.sha256(chosen_bytes).hexdigest(),
        "width": chosen_size[0],
        "height": chosen_size[1],
        "quality": chosen_quality,
    }


def export_approved_web_assets(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    output_dir: Path = DEFAULT_WEB_ASSETS_DIR,
    target_max_bytes: int = DEFAULT_TARGET_WEB_BYTES,
    hard_max_bytes: int = HARD_MAX_WEB_BYTES,
    prune_revoked: bool = True,
) -> dict[str, Any]:
    """Stage 4a: Export lightweight EXIF-stripped WebP files ONLY for user-approved photos."""
    records = load_manifest(manifest_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    now = now_iso_cn()

    exported: list[dict[str, Any]] = []
    skipped_unapproved = 0
    errors: list[str] = []
    approved_filenames: set[str] = set()

    for rec in records:
        aid = str(rec.get("asset_id") or "")
        if rec.get("public_status") != "approved" or not rec.get("reviewed_by_user"):
            skipped_unapproved += 1
            if rec.get("web_asset_path") is not None and prune_revoked:
                rec["web_asset_path"] = None
                rec["web_asset_sha256"] = None
                rec["web_asset_bytes"] = None
                rec["web_width"] = None
                rec["web_height"] = None
                rec["updated_at"] = now
            continue

        if not str(rec.get("license") or "").strip() or not str(rec.get("attribution") or "").strip():
            errors.append(f"{aid}: approved asset requires non-empty license and attribution")
            continue

        src_raw = rec.get("local_original_path")
        if not src_raw or not Path(src_raw).is_file():
            errors.append(f"{aid}: local original photo not found at {src_raw!r}")
            continue

        filename = f"{aid}.webp"
        approved_filenames.add(filename)
        dest_file = output_dir / filename
        rel_asset_path = PurePosixPath("assets", "photos", filename).as_posix()

        res = encode_stripped_webp(
            Path(src_raw),
            dest_file,
            target_max_bytes=target_max_bytes,
            hard_max_bytes=hard_max_bytes,
        )
        rec["web_asset_path"] = rel_asset_path
        rec["web_asset_sha256"] = res["sha256"]
        rec["web_asset_bytes"] = res["bytes"]
        rec["web_width"] = res["width"]
        rec["web_height"] = res["height"]
        rec["updated_at"] = now
        exported.append({"asset_id": aid, "path": rel_asset_path, **res})

    pruned: list[str] = []
    if prune_revoked and output_dir.is_dir():
        for existing_file in sorted(output_dir.glob("ZQ-IMG-*.webp")):
            if existing_file.name not in approved_filenames:
                existing_file.unlink()
                pruned.append(existing_file.name)

    if errors:
        raise ValueError("; ".join(errors))

    save_manifest(manifest_path, records)
    return {
        "exported_count": len(exported),
        "skipped_unapproved": skipped_unapproved,
        "pruned_revoked": pruned,
        "exported": exported,
    }


def project_public_asset(record: dict[str, Any]) -> dict[str, Any] | None:
    """Build a strictly sanitized public Asset dict for entry.assets[] (None if not approved)."""
    if record.get("public_status") != "approved" or not record.get("reviewed_by_user"):
        return None
    web_path = record.get("web_asset_path")
    web_sha = record.get("web_asset_sha256")
    lic = str(record.get("license") or "").strip()
    attr = str(record.get("attribution") or "").strip()
    aid = str(record.get("asset_id") or "").strip()
    if (
        not aid
        or not isinstance(web_path, str)
        or not web_path.startswith("assets/")
        or ".." in PurePosixPath(web_path).parts
        or not isinstance(web_sha, str)
        or not SHA256_RE.match(web_sha)
        or not lic
        or not attr
    ):
        return None

    asset: dict[str, Any] = {
        "asset_id": aid,
        "sha256": web_sha,
        "path": web_path,
        "roles": list(record.get("roles") or ["historical_photo"]),
        "public_status": "approved",
        "title": str(record.get("title") or record.get("place_name") or aid),
        "caption": str(record.get("caption") or record.get("title") or ""),
        "captured_year": record.get("captured_year"),
        "time_label": record.get("time_label")
        or (f"{record['captured_year']}年" if record.get("captured_year") else None),
        "place_id": record.get("place_id"),
        "place_name": record.get("place_name"),
        "license": lic,
        "attribution": attr,
    }
    if isinstance(record.get("web_width"), int) and isinstance(record.get("web_height"), int):
        asset["width"] = record["web_width"]
        asset["height"] = record["web_height"]
    return asset


def load_approved_photo_assets_by_entry(
    manifest_path: Path | None,
    *,
    site_dir: Path | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Index sanitized approved photo assets by linked Tier-1/Tier-2 entry_id."""
    if manifest_path is None or not manifest_path.is_file():
        return {}
    records = load_manifest(manifest_path)
    by_entry: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        asset = project_public_asset(rec)
        if asset is None:
            continue
        if site_dir is not None:
            asset_file = site_dir / Path(*PurePosixPath(asset["path"]).parts)
            if not asset_file.is_file():
                continue
        for eid in rec.get("linked_entry_ids") or []:
            if not isinstance(eid, str) or not eid.strip():
                continue
            bucket = by_entry.setdefault(eid.strip(), [])
            if all(existing.get("asset_id") != asset["asset_id"] for existing in bucket):
                bucket.append(dict(asset))
    return by_entry


def sync_approved_assets_to_curated(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    curated_jsonl: Path = DEFAULT_CURATED_JSONL_PATH,
    site_dir: Path | None = None,
) -> dict[str, Any]:
    """Stage 4b: Sync approved photo assets onto matching Tier-2 canonical_entries.jsonl records."""
    if not curated_jsonl.is_file():
        return {"curated_exists": False, "entries_updated": 0, "assets_attached": 0}

    by_entry = load_approved_photo_assets_by_entry(manifest_path, site_dir=site_dir)
    raw_lines = curated_jsonl.read_text(encoding="utf-8").splitlines()
    updated_records: list[dict[str, Any]] = []
    entries_updated = 0
    assets_attached = 0

    for line_no, raw in enumerate(raw_lines, 1):
        stripped = raw.strip()
        if not stripped:
            continue
        entry = json.loads(stripped)
        if not isinstance(entry, dict):
            raise ValueError(f"{curated_jsonl.name}:{line_no}: expected JSON object")

        candidate_keys = [str(entry.get("entry_id") or "")] + [
            str(eid) for eid in (entry.get("evidence_entry_ids") or []) if isinstance(eid, str)
        ]
        matched_assets: list[dict[str, Any]] = []
        seen_aids: set[str] = set()
        for key in candidate_keys:
            for asset in by_entry.get(key, ()):
                aid = asset["asset_id"]
                if aid not in seen_aids:
                    seen_aids.add(aid)
                    matched_assets.append(dict(asset))

        # Preserve any non-ZQ-IMG manually curated approved assets while refreshing ZQ-IMG-* cleanly
        preserved = [
            a
            for a in (entry.get("assets") or [])
            if isinstance(a, dict) and not ASSET_ID_RE.match(str(a.get("asset_id") or ""))
        ]
        new_assets = preserved + matched_assets
        if new_assets != (entry.get("assets") or []):
            entry["assets"] = new_assets
            entries_updated += 1
        assets_attached += len(matched_assets)
        updated_records.append(entry)

    serialized = "\n".join(json.dumps(r, ensure_ascii=False) for r in updated_records) + (
        "\n" if updated_records else ""
    )
    _atomic_write_text(curated_jsonl, serialized)
    return {
        "curated_exists": True,
        "entries_total": len(updated_records),
        "entries_updated": entries_updated,
        "assets_attached": assets_attached,
    }


def audit_photo_archive(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    site_dir: Path = ROOT / "site",
    max_file_bytes: int = 512 * 1024,
) -> tuple[list[str], dict[str, Any]]:
    """Verify manifest integrity, WebP hashes/sizes, zero EXIF residue, and zero unapproved site leaks."""
    errors: list[str] = []
    records = load_manifest(manifest_path)
    seen_ids: set[str] = set()
    seen_shas: set[str] = set()
    expected_web_files: set[str] = set()
    status_counts: Counter[str] = Counter()

    for idx, rec in enumerate(records, 1):
        aid = str(rec.get("asset_id") or "")
        prefix = f"line {idx} ({aid or '?'})"
        if not ASSET_ID_RE.match(aid):
            errors.append(f"{prefix}: invalid asset_id")
        elif aid in seen_ids:
            errors.append(f"{prefix}: duplicate asset_id")
        seen_ids.add(aid)

        sha = str(rec.get("original_sha256") or "")
        if not SHA256_RE.match(sha):
            errors.append(f"{prefix}: original_sha256 must be a 64-char lowercase hex string")
        elif sha in seen_shas:
            errors.append(f"{prefix}: duplicate original_sha256")
        seen_shas.add(sha)

        status = str(rec.get("public_status") or "")
        status_counts[status] += 1
        if status not in ALLOWED_PUBLIC_STATUSES:
            errors.append(f"{prefix}: invalid public_status {status!r}")

        web_path = rec.get("web_asset_path")
        if status == "approved":
            if not rec.get("reviewed_by_user"):
                errors.append(f"{prefix}: approved photo must have reviewed_by_user=True")
            if not str(rec.get("license") or "").strip() or not str(rec.get("attribution") or "").strip():
                errors.append(f"{prefix}: approved photo missing license or attribution")
            if web_path:
                rel = PurePosixPath(str(web_path))
                if rel.is_absolute() or ".." in rel.parts or rel.parts[:2] != ("assets", "photos"):
                    errors.append(f"{prefix}: web_asset_path must live under assets/photos/ (got {web_path!r})")
                else:
                    expected_web_files.add(rel.name)
                    full_web = site_dir / Path(*rel.parts)
                    if not full_web.is_file():
                        errors.append(f"{prefix}: exported WebP missing on disk: {web_path}")
                    else:
                        size = full_web.stat().st_size
                        if size > max_file_bytes:
                            errors.append(f"{prefix}: {web_path} ({size:,} B) exceeds {max_file_bytes:,} B limit")
                        actual_sha = compute_file_sha256(full_web)
                        if rec.get("web_asset_sha256") != actual_sha:
                            errors.append(f"{prefix}: {web_path} SHA-256 mismatch with manifest")
                        with Image.open(full_web) as img:
                            if len(img.getexif()) != 0 or "exif" in img.info or "xmp" in img.info:
                                errors.append(f"{prefix}: {web_path} contains residual EXIF/XMP metadata")
            proj = project_public_asset(rec)
            if proj is not None:
                leaked = PRIVATE_ASSET_KEYS.intersection(proj.keys())
                if leaked:
                    errors.append(f"{prefix}: public projection leaked private keys {sorted(leaked)}")
        elif web_path:
            errors.append(f"{prefix}: non-approved photo cannot reference web_asset_path {web_path!r}")

    photos_out_dir = site_dir / "assets" / "photos"
    if photos_out_dir.is_dir():
        for child in sorted(photos_out_dir.iterdir(), key=lambda p: p.name):
            if not child.is_file():
                continue
            if child.name not in expected_web_files:
                errors.append(
                    f"site/assets/photos/{child.name}: unapproved or unmanifested image present in public site assets"
                )

    stats = {
        "total_records": len(records),
        "by_public_status": dict(status_counts),
        "exported_web_assets": len(expected_web_files),
    }
    return errors, stats


def summarize_photo_archive(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    site_dir: Path = ROOT / "site",
    batch_size: int = 10,
) -> dict[str, Any]:
    """Return a concise dashboard summary of archive inventory, review progress, and WebP exports."""
    records = load_manifest(manifest_path)
    by_status = Counter(str(r.get("public_status") or "not_cleared") for r in records)
    reviewed = sum(1 for r in records if r.get("reviewed_by_user"))
    unreviewed = len(records) - reviewed
    pairs = sum(1 for r in records if r.get("side") == "front" and r.get("paired_asset_id"))
    near_dups = sum(1 for r in records if r.get("near_duplicate_of"))
    linked_entries = {
        eid
        for r in records
        if r.get("public_status") == "approved"
        for eid in (r.get("linked_entry_ids") or [])
        if isinstance(eid, str) and eid.strip()
    }
    exported_bytes = 0
    exported_count = 0
    for r in records:
        wp = r.get("web_asset_path")
        if wp and r.get("public_status") == "approved":
            fp = site_dir / Path(*PurePosixPath(str(wp)).parts)
            if fp.is_file():
                exported_count += 1
                exported_bytes += fp.stat().st_size

    return {
        "manifest": str(manifest_path),
        "total_photos": len(records),
        "reviewed": reviewed,
        "unreviewed": unreviewed,
        "remaining_batches": math.ceil(unreviewed / max(1, batch_size)) if unreviewed else 0,
        "by_public_status": dict(by_status),
        "front_back_pairs": pairs,
        "near_duplicates_flagged": near_dups,
        "exported_webp_count": exported_count,
        "exported_total_kb": round(exported_bytes / 1024.0, 1),
        "linked_unique_entries": len(linked_entries),
        "heif_decode_ready": can_decode_heif(),
        "default_license": DEFAULT_LICENSE,
        "default_attribution": DEFAULT_ATTRIBUTION,
    }


def sync_photo_manifest_with_drive(
    *,
    photos_dir: Path = DEFAULT_PHOTOS_DIR,
    remote_dir: str = DEFAULT_DRIVE_PHOTOS_REMOTE,
    direction: str = "push",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Align private photo_manifest.jsonl and review_batches/*.md with Google Drive AI-Cloud-Hub."""
    remote_clean = remote_dir.rstrip("/")
    manifest_file = photos_dir / "photo_manifest.jsonl"
    batches_dir = photos_dir / "review_batches"
    commands: list[list[str]] = []

    if direction == "push":
        if manifest_file.is_file():
            commands.append(["rclone", "copy", str(manifest_file), remote_clean])
        if batches_dir.is_dir():
            commands.append(
                [
                    "rclone",
                    "copy",
                    str(batches_dir),
                    f"{remote_clean}/review_batches",
                    "--include",
                    "*.md",
                    "--include",
                    "*.json",
                ]
            )
    elif direction == "pull":
        photos_dir.mkdir(parents=True, exist_ok=True)
        commands.append(["rclone", "copy", f"{remote_clean}/photo_manifest.jsonl", str(photos_dir)])
    else:
        raise ValueError(f"Unsupported sync direction: {direction!r}")

    executed: list[dict[str, Any]] = []
    for cmd in commands:
        if dry_run:
            executed.append({"cmd": cmd, "dry_run": True})
            continue
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"rclone sync failed ({proc.returncode}): {proc.stderr.strip()}")
        executed.append({"cmd": cmd, "returncode": proc.returncode})

    return {
        "direction": direction,
        "remote_dir": remote_clean,
        "dry_run": dry_run,
        "operations": executed,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Stage 1: Lossless inventory, SHA-256 dedup, EXIF/Takeout/GPS & pairing")
    p_scan.add_argument("--source", required=True, help="Local dir, Google Photos Takeout dir/ZIP, or gdrive:... path")
    p_scan.add_argument("--photos-dir", type=Path, default=DEFAULT_PHOTOS_DIR)
    p_scan.add_argument("--manifest", type=Path, default=None)
    p_scan.add_argument("--entries", type=Path, default=DEFAULT_LOCAL_ENTRIES_PATH)
    p_scan.add_argument("--license", default=DEFAULT_LICENSE)
    p_scan.add_argument("--attribution", default=DEFAULT_ATTRIBUTION)
    p_scan.add_argument("--no-proxies", action="store_true")

    p_batch = sub.add_parser("prepare-batch", help="Stage 2 prep: Pick next 10-15 unreviewed photos & render contact sheet")
    p_batch.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_batch.add_argument("--batches-dir", type=Path, default=None)
    p_batch.add_argument("--batch-name", default="batch-001")
    p_batch.add_argument("--batch-size", type=int, default=10)
    p_batch.add_argument("--include-reviewed", action="store_true")

    p_cross = sub.add_parser("cross-check", help="Stage 2: Merge subagent visual findings + corpus/gazetteer matching")
    p_cross.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_cross.add_argument("--findings-json", type=Path, required=True, help="JSON list of per-photo visual OCR findings")
    p_cross.add_argument("--entries", type=Path, default=DEFAULT_LOCAL_ENTRIES_PATH)
    p_cross.add_argument(
        "--parsed-root",
        type=Path,
        default=None,
        help="Optional local MinerU parsed books root for OCR signage corpus verification",
    )
    p_cross.add_argument(
        "--use-corpus",
        action="store_true",
        help="Auto-search local data/private/drive_mirror/parsed books for OCR landmark/signage clues",
    )

    p_review = sub.add_parser("render-review", help="Stage 3: Render concise numbered Markdown review table")
    p_review.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_review.add_argument("--batch-json", type=Path, default=None, help="Optional batch-NNN.json from prepare-batch")
    p_review.add_argument("--batch-name", default="batch-001")
    p_review.add_argument("--output", type=Path, default=None)

    p_apply = sub.add_parser("apply-review", help="Stage 3->4: Apply user-confirmed review decisions JSON")
    p_apply.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_apply.add_argument("--decisions-json", type=Path, required=True)
    p_apply.add_argument("--batch-json", type=Path, default=None, help="Optional batch-NNN.json to resolve #1/#2 batch_index")
    p_apply.add_argument("--license", default=DEFAULT_LICENSE)
    p_apply.add_argument("--attribution", default=DEFAULT_ATTRIBUTION)

    p_export = sub.add_parser("export-web", help="Stage 4a: Export 100-250 KiB EXIF-stripped WebP for approved photos")
    p_export.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_export.add_argument("--output-dir", type=Path, default=DEFAULT_WEB_ASSETS_DIR)
    p_export.add_argument("--target-max-kb", type=int, default=250)
    p_export.add_argument("--hard-max-kb", type=int, default=480)
    p_export.add_argument("--keep-revoked", action="store_true", help="Do not delete revoked WebP files automatically")

    p_curated = sub.add_parser("sync-curated", help="Stage 4b: Sync approved photo assets onto Tier-2 canonical_entries.jsonl")
    p_curated.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_curated.add_argument("--curated-jsonl", type=Path, default=DEFAULT_CURATED_JSONL_PATH)
    p_curated.add_argument("--site-dir", type=Path, default=ROOT / "site")

    p_status = sub.add_parser("status", help="Show photo archive inventory, review progress, and WebP export stats")
    p_status.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_status.add_argument("--site-dir", type=Path, default=ROOT / "site")
    p_status.add_argument("--batch-size", type=int, default=10)

    p_sync = sub.add_parser("sync-drive", help="Sync private photo_manifest.jsonl and review tables with Google Drive")
    p_sync.add_argument("--photos-dir", type=Path, default=DEFAULT_PHOTOS_DIR)
    p_sync.add_argument("--remote", default=DEFAULT_DRIVE_PHOTOS_REMOTE)
    p_sync.add_argument("--direction", choices=("push", "pull"), default="push")
    p_sync.add_argument("--dry-run", action="store_true")

    p_audit = sub.add_parser("audit", help="Audit photo manifest integrity, WebP hashes/sizes, EXIF strip & boundaries")
    p_audit.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    p_audit.add_argument("--site-dir", type=Path, default=ROOT / "site")
    p_audit.add_argument("--max-kb", type=int, default=512)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    if args.command == "scan":
        summary = scan_photos(
            source_spec=args.source,
            photos_dir=args.photos_dir,
            manifest_path=args.manifest,
            entries_path=args.entries,
            default_license=args.license,
            default_attribution=args.attribution,
            create_proxies=not args.no_proxies,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.command == "prepare-batch":
        pack = prepare_review_batch(
            manifest_path=args.manifest,
            batches_dir=args.batches_dir,
            batch_name=args.batch_name,
            batch_size=args.batch_size,
            include_reviewed=args.include_reviewed,
        )
        print(json.dumps(pack, ensure_ascii=False, indent=2))
        return 0

    if args.command == "cross-check":
        findings = json.loads(args.findings_json.read_text(encoding="utf-8"))
        if not isinstance(findings, list):
            print("ERROR: findings JSON must be a list of per-photo objects", file=sys.stderr)
            return 1
        resolved_parsed_root = args.parsed_root
        if resolved_parsed_root is None and args.use_corpus and DEFAULT_PARSED_ROOT.is_dir():
            resolved_parsed_root = DEFAULT_PARSED_ROOT
        res = apply_visual_findings_and_cross_check(
            manifest_path=args.manifest,
            findings=findings,
            entries_path=args.entries,
            parsed_root=resolved_parsed_root,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "render-review":
        asset_ids: list[str] | None = None
        sheet_path: str | None = None
        batch_name = args.batch_name
        if args.batch_json is not None:
            pack = json.loads(args.batch_json.read_text(encoding="utf-8"))
            asset_ids = pack.get("asset_ids")
            sheet_path = pack.get("contact_sheet")
            batch_name = str(pack.get("batch_name") or batch_name)
        md = render_review_markdown(
            manifest_path=args.manifest,
            asset_ids=asset_ids,
            output_path=args.output,
            batch_name=batch_name,
            contact_sheet_path=sheet_path,
        )
        if args.output is None:
            print(md)
        else:
            print(f"Rendered review table -> {args.output}")
        return 0

    if args.command == "apply-review":
        decisions = json.loads(args.decisions_json.read_text(encoding="utf-8"))
        if not isinstance(decisions, list):
            print("ERROR: decisions JSON must be a list of per-photo review objects", file=sys.stderr)
            return 1
        batch_asset_ids: list[str] | None = None
        if args.batch_json is not None:
            pack = json.loads(args.batch_json.read_text(encoding="utf-8"))
            batch_asset_ids = pack.get("asset_ids")
        res = apply_review_decisions(
            manifest_path=args.manifest,
            decisions=decisions,
            batch_asset_ids=batch_asset_ids,
            default_license=args.license,
            default_attribution=args.attribution,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "export-web":
        res = export_approved_web_assets(
            manifest_path=args.manifest,
            output_dir=args.output_dir,
            target_max_bytes=args.target_max_kb * 1024,
            hard_max_bytes=args.hard_max_kb * 1024,
            prune_revoked=not args.keep_revoked,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "sync-curated":
        res = sync_approved_assets_to_curated(
            manifest_path=args.manifest,
            curated_jsonl=args.curated_jsonl,
            site_dir=args.site_dir,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "status":
        res = summarize_photo_archive(
            manifest_path=args.manifest,
            site_dir=args.site_dir,
            batch_size=args.batch_size,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "sync-drive":
        res = sync_photo_manifest_with_drive(
            photos_dir=args.photos_dir,
            remote_dir=args.remote,
            direction=args.direction,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "audit":
        errors, stats = audit_photo_archive(
            manifest_path=args.manifest,
            site_dir=args.site_dir,
            max_file_bytes=args.max_kb * 1024,
        )
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print(json.dumps({"ok": True, **stats}, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
