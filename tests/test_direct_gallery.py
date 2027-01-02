"""Automated tests for deployment-time direct gallery packaging, WebP-in-.jpg handling,
default-entry 46-photo rendering (without ?local=1 or catalog opt-in), missing-manifest
fallback, and public repository boundary protection.
"""
from __future__ import annotations

from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_direct_gallery as bdg  # noqa: E402
import build_public  # noqa: E402
import check_repo_boundary  # noqa: E402
import entry_bundle  # noqa: E402
import validate_public  # noqa: E402


def _make_webp_bytes(width: int = 160, height: int = 120, seed: int = 1, *, with_exif: bool = False) -> bytes:
    from PIL import Image

    color = ((seed * 37) % 190 + 30, (seed * 71) % 190 + 30, (seed * 113) % 190 + 30)
    img = Image.new("RGB", (width, height), color=color)
    img.putpixel((seed % width, seed % height), (252, 246, 224))
    buf = io.BytesIO()
    save_kwargs: dict[str, object] = {"format": "WEBP", "quality": 88}
    if with_exif:
        exif = Image.Exif()
        exif[0x010E] = "Synthetic private camera tag"
        save_kwargs["exif"] = exif.tobytes()
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def _make_jpeg_bytes(width: int = 160, height: int = 120, seed: int = 1) -> bytes:
    from PIL import Image

    color = ((seed * 53) % 190 + 30, (seed * 97) % 190 + 30, (seed * 131) % 190 + 30)
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome"):
        if binary := shutil.which(name):
            return binary
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for app in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            path = Path(os.environ.get(base, "")) / app
            if path.is_file():
                return str(path)
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return str(mac) if mac.is_file() else None


def _isolated_browser_args_and_env(profile_root: Path) -> tuple[list[str], dict[str, str]]:
    home_dir = profile_root / "home"
    config_dir = profile_root / "config"
    cache_dir = profile_root / "cache"
    data_dir = profile_root / "data"
    state_dir = profile_root / "state"
    for folder in (home_dir, config_dir, cache_dir, data_dir, state_dir):
        folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("CHROME_CONFIG_HOME", None)
    env.pop("CHROME_USER_DATA_DIR", None)
    env["HOME"] = str(home_dir)
    env["XDG_CONFIG_HOME"] = str(config_dir)
    env["XDG_CACHE_HOME"] = str(cache_dir)
    env["XDG_DATA_HOME"] = str(data_dir)
    env["XDG_STATE_HOME"] = str(state_dir)
    extra_args = ["--password-store=basic", "--no-default-browser-check"]
    if not sys.platform.startswith("linux"):
        extra_args.append(f"--user-data-dir={profile_root / 'udd'}")
    return extra_args, env


def _populate_synthetic_legacy_edition(site_dir: Path, *, include_local: bool = True) -> dict[str, object]:
    """Overlay synthetic legacy catalog (with preview_aerial_manifest), schema_version 2
    sharded entries (with approved ZQ-IMG-*.webp assets), legacy aerial_preview.json,
    heritage/historic map overlays, and optional ?local=1 fixtures onto a built site dir.
    """
    data_dir = site_dir / "data"
    photos_dir = site_dir / "assets" / "photos"
    aerial_dir = site_dir / "assets" / "aerial" / "synth-preview-item"
    hist_layer_dir = site_dir / "layers" / "historic_maps"
    for folder in (data_dir, photos_dir, aerial_dir, hist_layer_dir):
        folder.mkdir(parents=True, exist_ok=True)

    # 1. Synthetic legacy approved entry photos (assets/photos/ZQ-IMG-0001..0004.webp)
    legacy_assets: list[dict[str, object]] = []
    photo_places = [
        ("zq-place-chengziya", "城子崖"),
        ("zq-place-mingshui", "明水"),
        ("zq-place-baimaiquan", "百脉泉"),
        ("zq-place-xiuhui", "绣惠"),
    ]
    for idx in range(1, 5):
        aid = f"ZQ-IMG-{idx:04d}"
        blob = _make_webp_bytes(160, 120, seed=200 + idx)
        rel_path = f"assets/photos/{aid}.webp"
        (site_dir / rel_path).write_bytes(blob)
        pid, pname = photo_places[idx - 1]
        legacy_assets.append(
            {
                "asset_id": aid,
                "path": rel_path,
                "sha256": hashlib.sha256(blob).hexdigest(),
                "width": 160,
                "height": 120,
                "public_status": "approved",
                "license": "CC BY 4.0",
                "attribution": "摄影：合成测试者 / 来源：合成测试集",
                "title": f"{pname}合成旧影图版第{idx}幅",
                "caption": f"{pname}合成历史阅读插图说明 {idx}。",
                "captured_year": 1995 + idx,
                "time_label": f"{1995 + idx}年",
                "place_id": pid,
                "place_name": pname,
                "roles": ["historical_photo"],
            }
        )

    # 2. Synthetic legacy preview aerial manifest + 6 slides (assets/aerial/.../slide_01..06.jpg)
    preview_slides: list[dict[str, object]] = []
    preview_landmarks = ["明水古城", "百脉泉广场", "绣江河公园"]
    for idx in range(1, 7):
        fname = f"slide_{idx:02d}.jpg"
        blob = _make_jpeg_bytes(180, 120, seed=300 + idx)
        rel_path = f"assets/aerial/synth-preview-item/{fname}"
        (site_dir / rel_path).write_bytes(blob)
        lm = preview_landmarks[(idx - 1) % len(preview_landmarks)]
        preview_slides.append(
            {
                "slide_id": f"synth-preview-item--{idx}",
                "asset_id": f"synth-preview-item--{idx}",
                "item_id": "synth-preview-item",
                "index": idx,
                "frame_number": idx,
                "slide_count": 6,
                "filename": fname,
                "path": rel_path,
                "sha256": hashlib.sha256(blob).hexdigest(),
                "width": 180,
                "height": 120,
                "title": f"合成旧版内测航拍第{idx}帧",
                "caption": f"合成旧版内测航拍说明 {idx}",
                "author": "合成旧版航拍作者",
                "origin_url": "https://example.test/legacy-preview-aerial",
                "captured_year": "unknown",
                "time_label": "拍摄年份未知",
                "landmarks": [lm],
                "original_annotations": [lm],
                "place_id": "zq-place-mingshui",
                "place_name": lm,
            }
        )
    (data_dir / "aerial_preview.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "preview_reference": True,
                "media_category": "aerial_panorama",
                "notice": "内测参考素材（版权归原作者所有）：合成旧版高空航拍提示文案。",
                "total_items": 1,
                "total_slides": 6,
                "landmarks": preview_landmarks,
                "items": [
                    {
                        "item_id": "synth-preview-item",
                        "media_category": "aerial_panorama",
                        "platform": "douyin",
                        "title": "合成旧版高空航拍（6帧）",
                        "summary": "合成内测航拍摘要。",
                        "author": "合成旧版航拍作者",
                        "origin_url": "https://example.test/legacy-preview-aerial",
                        "captured_year": "unknown",
                        "time_label": "拍摄年份未知",
                        "slide_count": 6,
                        "landmarks": preview_landmarks,
                        "original_annotations": preview_landmarks,
                        "slides": preview_slides,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 3. Synthetic non-empty catalog.json (6 sources + preview_aerial_manifest + public_layers)
    categories = ["地方官志", "考古报告", "地名专志", "文史汇编", "古籍刻本", "泉水专卷"]
    sources: list[dict[str, object]] = []
    for idx in range(1, 7):
        sid = f"ZQ-S{idx:03d}"
        sources.append(
            {
                "source_id": sid,
                "title": f"合成章丘地方文献第{idx}卷",
                "short_title": f"合成文献卷{idx}",
                "subtitle": f"合成测试副题 {idx}",
                "category": categories[idx - 1],
                "status": "done",
                "verification_status": "reviewed",
                "bibliographic_status": "reviewed",
                "page_count": 150 + idx * 10,
                "publication_year": 1990 + idx,
                "page_kind": "pdf",
                "public_fulltext": False,
                "description": f"用于回归测试的合成书目描述 {idx}。",
                "suggested_topics": ["合成专题"],
            }
        )
    (data_dir / "catalog.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "project": "zhangqiu",
                "public_layers": ["heritage", "historic"],
                "preview_aerial_manifest": "data/aerial_preview.json",
                "sources": sources,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 4. Synthetic schema_version 2 sharded entries.json (places-<hash>.json + multiple entries-<hash>.json)
    places_pool = [
        {
            "place_id": "zq-place-chengziya",
            "name": "城子崖",
            "aliases": ["平陵故址"],
            "category": "archaeological_site",
            "township": "龙山街道",
            "coordinates": [117.353, 36.737],
            "crs": "WGS84",
            "precision": "exact_site",
            "evidence": "合成测试地理定位依据一",
            "verification_status": "reviewed",
        },
        {
            "place_id": "zq-place-mingshui",
            "name": "明水",
            "aliases": ["明水镇"],
            "category": "township",
            "township": "明水街道",
            "coordinates": [117.523, 36.716],
            "crs": "WGS84",
            "precision": "township_center",
            "evidence": "合成测试地理定位依据二",
            "verification_status": "reviewed",
        },
        {
            "place_id": "zq-place-baimaiquan",
            "name": "百脉泉",
            "aliases": ["明水诸泉"],
            "category": "spring",
            "township": "明水街道",
            "coordinates": [117.530, 36.721],
            "crs": "WGS84",
            "precision": "exact_site",
            "evidence": "合成测试地理定位依据三",
            "verification_status": "reviewed",
        },
        {
            "place_id": "zq-place-xiuhui",
            "name": "绣惠",
            "aliases": ["老县城"],
            "category": "ancient_seat",
            "township": "绣惠街道",
            "coordinates": [117.468, 36.816],
            "crs": "WGS84",
            "precision": "township_center",
            "evidence": "合成测试地理定位依据四",
            "verification_status": "reviewed",
        },
        {
            "place_id": "zq-place-jinyangguan",
            "name": "锦阳关",
            "aliases": ["通齐关口"],
            "category": "pass",
            "township": "文祖街道",
            "coordinates": [117.495, 36.498],
            "crs": "WGS84",
            "precision": "exact_site",
            "evidence": "合成测试地理定位依据五",
            "verification_status": "reviewed",
        },
    ]

    entry_types = ["遗址考古", "建置村镇", "山泉水文", "古城治所", "关隘山岭", "人物风俗", "水文泉群", "村镇沿革"]
    entries: list[dict[str, object]] = []
    for idx in range(1, 9):
        place = places_pool[(idx - 1) % len(places_pool)]
        sid = f"ZQ-S{((idx - 1) % 6) + 1:03d}"
        attached = [legacy_assets[idx - 1]] if idx <= 4 else []
        entries.append(
            {
                "entry_id": f"zq-synth-entry-{idx:02d}",
                "title": f"{place['name']}合成考述第{idx}篇：地方沿革测试条目",
                "summary": f"围绕{place['name']}编写的合成测试摘要第{idx}篇（{sid} p.{idx * 5}）。",
                "body": (
                    f"### 合成章节一\n"
                    f"本段为{place['name']}合成测试正文第{idx}篇，仅用于验证旧站条目分片加载（{sid} p.{idx * 5}）。\n\n"
                    f"### 合成章节二\n"
                    f"补充合成段落以确保打包时切分为多个 entries 分片文件，核验跨分片重组逻辑。"
                ),
                "type": entry_types[idx - 1],
                "record_type": "historical_record",
                "status": "published",
                "verification_status": "reviewed",
                "start_year": 1600 + idx * 30,
                "end_year": 1610 + idx * 30,
                "time_label": f"{1600 + idx * 30}年前后",
                "place_names": [place["name"]],
                "canonical_places": [place["name"]],
                "places": [place],
                "citations": [{"source_id": sid, "physical_page": idx * 5, "section": f"合成卷节{idx}"}],
                "assets": attached,
                "tags": ["heritage:zq-wb-901"] if idx == 1 else [],
                "uncertainties": [],
            }
        )

    packed = entry_bundle.pack_entries({"schema_version": 1, "entries": entries}, split=True, limit=2400)
    for fname, raw_bytes in packed.items():
        (data_dir / fname).write_bytes(raw_bytes)
    entry_shards = [k for k in packed if k.startswith("entries-")]
    place_shards = [k for k in packed if k.startswith("places-")]
    assert len(entry_shards) >= 2 and len(place_shards) == 1, f"expected multi-shard bundle, got {list(packed)}"

    # 5. Synthetic heritage_sites.json and historic_maps.json overlays
    (data_dir / "heritage_sites.json").write_text(
        json.dumps(
            {
                "public_status": "approved",
                "type": "FeatureCollection",
                "attribution": "© OpenStreetMap contributors (ODbL 1.0)",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [117.353, 36.737]},
                        "properties": {
                            "heritage_id": "zq-wb-901",
                            "place_id": "zq-place-chengziya",
                            "name": "合成文保遗址点",
                            "level": "国家级",
                            "era_label": "史前",
                            "status": "现存",
                            "address": "合成测试地址",
                            "coord_precision": "exact_site",
                            "coord_evidence": "合成测试文保坐标依据",
                            "verification_status": "reviewed",
                            "linked_entry_ids": ["zq-synth-entry-01"],
                            "linked_entry_count": 1,
                        },
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    hist_img = _make_webp_bytes(64, 64, seed=401)
    (hist_layer_dir / "synth-daoguang.webp").write_bytes(hist_img)
    (data_dir / "historic_maps.json").write_text(
        json.dumps(
            {
                "maps": [
                    {
                        "map_id": "synth-daoguang",
                        "title": "合成古舆图底本",
                        "source_id": "ZQ-S001",
                        "pdf_page": "1-2",
                        "era_year": 1833,
                        "width": 64,
                        "height": 64,
                        "image": "layers/historic_maps/synth-daoguang.webp",
                        "affine": [0.004, 0.0, 0.0, -0.004, 117.25, 36.95],
                        "gcp_count": 8,
                        "rmse_km": 0.6,
                        "attribution": "合成古舆图出处说明",
                        "public_status": "approved",
                        "verification_status": "reviewed",
                        "license_note": "Public domain synthetic test fixture",
                        "sha256": hashlib.sha256(hist_img).hexdigest(),
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 6. Optional ?local=1 synthetic fixtures
    if include_local:
        (data_dir / "catalog.local.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "sources": sources[:2],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (data_dir / "entries.local.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "entries": [
                        {
                            "entry_id": "local-draft-01",
                            "title": "本机合成草稿摘记",
                            "summary": "本机试读合成摘要。",
                            "body": "本机试读合成正文（ZQ-S001 p.3）。",
                            "type": "村镇",
                            "record_type": "historical_record",
                            "status": "draft",
                            "verification_status": "source_checked",
                            "place_names": ["城子崖"],
                            "places": [places_pool[0]],
                            "citations": [{"source_id": "ZQ-S001", "physical_page": 3}],
                            "assets": [legacy_assets[0]],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        local_aerial_img_dir = site_dir / "local" / "aerial" / "images" / "synth-local-aerial"
        local_aerial_img_dir.mkdir(parents=True, exist_ok=True)
        local_slides: list[dict[str, object]] = []
        for idx in (1, 2):
            fname = f"slide_{idx:02d}.jpg"
            blob = _make_jpeg_bytes(160, 120, seed=500 + idx)
            rel_path = f"local/aerial/images/synth-local-aerial/{fname}"
            (site_dir / rel_path).write_bytes(blob)
            local_slides.append(
                {
                    "slide_id": f"synth-local-aerial--{idx}",
                    "index": idx,
                    "frame_number": idx,
                    "slide_count": 2,
                    "filename": fname,
                    "path": rel_path,
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "width": 160,
                    "height": 120,
                    "title": f"本机私有航拍第{idx}帧",
                    "author": "合成私有航拍作者",
                    "origin_url": "https://example.test/local-private-aerial",
                    "captured_year": "unknown",
                    "time_label": "拍摄年份未知",
                    "license": "copyrighted_reference_only",
                    "public_status": "not_cleared",
                    "landmarks": ["明水古城"],
                    "original_annotations": ["明水古城"],
                    "place_id": "zq-place-mingshui",
                    "place_name": "明水古城",
                }
            )
        (site_dir / "local" / "aerial" / "panoramas.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "local_only": True,
                    "copyright_notice": "本机私有参考模式：仅限 ?local=1 核对空间方位。",
                    "total_items": 1,
                    "total_slides": 2,
                    "landmarks": ["明水古城"],
                    "items": [
                        {
                            "item_id": "synth-local-aerial",
                            "platform": "douyin",
                            "title": "本机私有高空航拍（2帧）",
                            "author": "合成私有航拍作者",
                            "origin_url": "https://example.test/local-private-aerial",
                            "captured_year": "unknown",
                            "time_label": "拍摄年份未知",
                            "license": "copyrighted_reference_only",
                            "public_status": "not_cleared",
                            "slide_count": 2,
                            "landmarks": ["明水古城"],
                            "slides": local_slides,
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    return {
        "source_count": len(sources),
        "entry_count": len(entries),
        "legacy_photo_count": len(legacy_assets),
        "preview_aerial_count": len(preview_slides),
        "entry_shards": entry_shards,
        "place_shards": place_shards,
    }


class DirectGalleryPackagingAndFrontendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-direct-gallery-")
        self.root = Path(self.tmp.name)
        self.staging_dir = self.root / "staging-media"
        self.sizhong_dir = self.staging_dir / "sizhong"
        self.aerial_dir = self.staging_dir / "aerial"
        self.reports_dir = self.staging_dir / "reports"
        self.sizhong_dir.mkdir(parents=True, exist_ok=True)
        self.aerial_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)

        self.sizhong_raw: dict[str, bytes] = {}
        sizhong_slide_paths: list[str] = []
        for idx in range(1, 32):
            fname = f"slide_{idx:02d}.jpg"
            # Real staging files are RIFF/WEBP bytes saved under a .jpg extension.
            # Also mix in an EXIF-bearing WebP on slide_04 and real JPEG on slide_05 to test all paths.
            if idx == 4:
                blob = _make_webp_bytes(200, 150, seed=idx, with_exif=True)
            elif idx == 5:
                blob = _make_jpeg_bytes(200, 150, seed=idx)
            else:
                blob = _make_webp_bytes(200, 150, seed=idx)
            (self.sizhong_dir / fname).write_bytes(blob)
            self.sizhong_raw[fname] = blob
            sizhong_slide_paths.append(
                f"/data/internal/transcriber/20270102-082007-02-20270102-zhangqiu-douyin-sizhong/{fname}"
            )

        (self.sizhong_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "platform": "douyin",
                    "video_id": "7725890537546353946",
                    "title": "2008年的章丘四中生活圈。高中毕业后，08年初又回到章丘明水，拍了拍住校时常去地方：西北风面馆，清照路，网吧一条街，温馨生日屋.... #章丘 #章丘四中",
                    "author": "纪实的中登",
                    "is_image_note": True,
                    "total_slides": 31,
                    "downloaded_slides": 31,
                    "duplicate_of": "20270102-052407-01-20270102-zhangqiu-douyin-sizhong",
                    "slide_paths": sizhong_slide_paths,
                    "source_url": "https://www.douyin.com/video/7725890537546353946",
                    "resolved_url": "https://www.iesdouyin.com/share/note/7725890537546353946/?did=MS4wLjABAAAAnjG7zSBwlKMzn7-HKBU0OueUFoqDS19IyeZXdsfpbPR4bUQi1Pj83TAe-jdUg2QN",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.aerial_raw: dict[str, bytes] = {}
        aerial_slide_paths: list[str] = []
        for idx in range(1, 16):
            fname = f"slide_{idx:02d}.jpg"
            blob = _make_webp_bytes(180, 240, seed=100 + idx)
            (self.aerial_dir / fname).write_bytes(blob)
            self.aerial_raw[fname] = blob
            aerial_slide_paths.append(
                f"/data/internal/transcriber/20270102-082007-01-20270102-zhangqiu-douyin-aerial-/{fname}"
            )

        (self.aerial_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "platform": "douyin",
                    "video_id": "7724342156693593833",
                    "title": "飞机上看章丘，明水古城、章丘政务区、大站水库、山大章丘龙山校区、章丘港、文祖街道…你看到了哪里？",
                    "author": "🌍我在地球的日子✈️",
                    "is_image_note": True,
                    "total_slides": 15,
                    "downloaded_slides": 15,
                    "duplicate_of": "20261229-102207-01-20261229-zhangqiu-douyin-aerial-",
                    "slide_paths": aerial_slide_paths,
                    "source_url": "https://www.douyin.com/video/7724342156693593833",
                    "resolved_url": "https://www.iesdouyin.com/share/note/7724342156693593833/?did=MS4wLjABAAAAnjG7zSBwlKMzn7-HKBU0OueUFoqDS19IyeZXdsfpbPR4bUQi1Pj83TAe-jdUg2QN",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        (self.reports_dir / "sizhong-report").write_text(
            "# 2008 四中报告\n> **疑似重复媒体投递**\n## 逐图说明\n**第 1 张**　百脉泉广场迎奥运拱门。\n## 提取链接（URLs）\n- https://v.douyin.com/wu6L-nfGbi4/\n",
            encoding="utf-8",
        )
        (self.reports_dir / "aerial-report").write_text(
            "# 高空航拍报告\n> **疑似重复媒体投递**\n## 逐图说明\n**第 1 张**　客机俯瞰章丘全域。\n## 提取链接（URLs）\n- https://v.douyin.com/N2H1wI4li5w/\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_build_direct_gallery_handles_webp_in_jpg_preserves_order_and_blocks_leaks(self) -> None:
        out_site = self.root / "dist_site"
        summary = bdg.build_direct_gallery(
            site_output=out_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        self.assertEqual(summary["total_collections"], 2)
        self.assertEqual(summary["total_slides"], 46)

        # CLI --verify passes on the built output
        self.assertEqual(bdg.main(["--verify", "--site-output", str(out_site)]), 0)

        manifest_path = out_site / "data" / "direct_gallery.json"
        self.assertTrue(manifest_path.is_file())
        manifest_text = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)

        # Validate against schemas/direct_gallery.schema.json
        schema = json.loads((ROOT / "schemas" / "direct_gallery.schema.json").read_text(encoding="utf-8"))
        try:
            import jsonschema  # type: ignore

            validator = getattr(jsonschema, "Draft202012Validator", None)
            if validator is not None:
                validator(schema).validate(manifest)
        except ImportError:
            pass

        # Ensure empty public templates in out_site remain untouched (no catalog opt-in needed)
        self.assertEqual(
            json.loads((out_site / "data" / "catalog.json").read_text(encoding="utf-8")),
            check_repo_boundary.SITE_TEMPLATES["site/data/catalog.json"],
        )
        self.assertEqual(
            json.loads((out_site / "data" / "entries.json").read_text(encoding="utf-8")),
            check_repo_boundary.SITE_TEMPLATES["site/data/entries.json"],
        )

        # Verify 31 + 15 = 46 ordering, attribution, original links, and WebP normalization
        self.assertEqual(manifest["total_slides"], 46)
        c_sizhong, c_aerial = manifest["collections"]
        self.assertEqual(c_sizhong["collection_id"], "sizhong-2008")
        self.assertEqual(c_sizhong["slide_count"], 31)
        self.assertEqual(c_sizhong["author"], "纪实的中登")
        self.assertEqual(c_sizhong["origin_url"], "https://v.douyin.com/wu6L-nfGbi4/")
        self.assertEqual(c_sizhong["captured_year"], 2008)
        self.assertEqual(c_sizhong["time_label"], "2008 年初")
        self.assertEqual(
            [s["filename"] for s in c_sizhong["slides"]],
            [f"slide_{i:02d}.webp" for i in range(1, 32)],
        )

        self.assertEqual(c_aerial["collection_id"], "aerial-panorama")
        self.assertEqual(c_aerial["slide_count"], 15)
        self.assertEqual(c_aerial["author"], "🌍我在地球的日子✈️")
        self.assertEqual(c_aerial["origin_url"], "https://v.douyin.com/N2H1wI4li5w/")
        self.assertEqual(c_aerial["captured_year"], "unknown")
        self.assertEqual(
            [s["filename"] for s in c_aerial["slides"]],
            [f"slide_{i:02d}.webp" for i in range(1, 16)],
        )

        # Clean WebP-in-.jpg (e.g. slide_01.jpg) is preserved byte-exact as slide_01.webp
        s1_out = (out_site / "assets/gallery/sizhong-2008/slide_01.webp").read_bytes()
        self.assertEqual(s1_out, self.sizhong_raw["slide_01.jpg"])
        self.assertEqual(c_sizhong["slides"][0]["sha256"], hashlib.sha256(s1_out).hexdigest())

        # EXIF-bearing WebP (slide_04.jpg) and real JPEG (slide_05.jpg) are converted to clean EXIF-free WebP
        for idx in (4, 5):
            data = (out_site / f"assets/gallery/sizhong-2008/slide_{idx:02d}.webp").read_bytes()
            self.assertEqual(data[:4], b"RIFF")
            self.assertEqual(data[8:12], b"WEBP")
            self.assertFalse(bdg._webp_has_metadata_chunks(data))

        # No internal paths, resolved_url device tokens, Drive IDs, or server IPs leak into manifest
        self.assertNotIn("/data/internal/", manifest_text)
        self.assertNotIn("iesdouyin.com", manifest_text)
        self.assertNotIn("duplicate_of", manifest_text)

        # Refuses writing directly inside the Git-tracked site/ directory
        with self.assertRaisesRegex(ValueError, "Git-tracked site/"):
            bdg.build_direct_gallery(site_output=ROOT / "site", staging_dir=self.staging_dir)

        # Sensitive leak guard blocks Google Drive File IDs and server IPv4 addresses
        for leaked in (
            {**manifest, "title": "Leak 1SuItDWiO56enF9khHX2XhAB-l-z9pli2"},
            {**manifest, "title": "Server 198.51.100.42"},
            {**manifest, "drive_file_id": "abc"},
        ):
            with self.assertRaises(ValueError):
                bdg._check_no_sensitive_manifest_content(leaked)

        # Tampering with an exported WebP causes verify_direct_gallery to fail
        (out_site / "assets/gallery/aerial-panorama/slide_15.webp").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
            bdg.verify_direct_gallery(out_site)

    def test_repo_boundary_blocks_direct_gallery_manifest_images_and_drive_ids(self) -> None:
        fake_repo = self.root / "boundary_check"
        blocked_files = [
            "site/data/direct_gallery.json",
            "docs/direct_gallery.json",
            "site/assets/gallery/sizhong-2008/slide_01.webp",
            "site/assets/gallery/aerial-panorama/slide_01.jpg",
            "docs/leak_id.md",
        ]
        for rel in blocked_files:
            target = fake_repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith(".md"):
                target.write_text("Leaked Drive ID 1SuItDWiO56enF9khHX2XhAB-l-z9pli2\n", encoding="utf-8")
            elif rel.endswith(".json"):
                target.write_text('{"direct_exhibition": true}\n', encoding="utf-8")
            else:
                target.write_bytes(self.sizhong_raw["slide_01.jpg"])

        errors = check_repo_boundary.scan_files(fake_repo, blocked_files)
        self.assertEqual(len(errors), len(blocked_files), errors)

    def test_default_entry_renders_46_photos_and_missing_manifest_falls_back_via_node(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required for frontend integration harness")

        deployed_site = self.root / "deployed_site"
        bdg.build_direct_gallery(
            site_output=deployed_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        plain_site = self.root / "plain_site"
        build_public.build_public_site(ROOT / "site", plain_site)

        harness_code = r"""
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeElement(id, doc) {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  return {
    id,
    tagName: "DIV",
    hidden: false,
    disabled: false,
    checked: false,
    open: false,
    value: "",
    src: "",
    href: "",
    alt: "",
    textContent: "",
    _innerHTML: "",
    dataset: {},
    children: [],
    complete: true,
    naturalWidth: 1600,
    naturalHeight: 1200,
    clientWidth: 900,
    clientHeight: 600,
    scrollLeft: 0,
    scrollTop: 0,
    options: [],
    style: {
      width: "",
      height: "",
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { this[k] = ""; }
    },
    classList: {
      add(...cs) { cs.forEach(c => classes.add(c)); },
      remove(...cs) { cs.forEach(c => classes.delete(c)); },
      toggle(c, force) {
        const next = force === undefined ? !classes.has(c) : Boolean(force);
        if (next) classes.add(c); else classes.delete(c);
        return next;
      },
      contains(c) { return classes.has(c); }
    },
    set innerHTML(val) {
      this._innerHTML = String(val ?? "");
      this.textContent = this._innerHTML.replace(/<[^>]*>/g, " ");
      if (id === "story-period" || id === "story-source" || id === "story-record-type" || id === "source-order") {
        const opts = [];
        const re = /<option\s+value="([^"]*)"/g;
        let m;
        while ((m = re.exec(this._innerHTML)) !== null) opts.push({ value: m[1] });
        this.options = opts;
      }
    },
    get innerHTML() { return this._innerHTML; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    toggleAttribute(k, force) {
      const next = force === undefined ? !attrs.has(k) : Boolean(force);
      if (next) attrs.set(k, ""); else attrs.delete(k);
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    emit(type, ev = {}) {
      for (const fn of (listeners.get(type) || [])) fn(ev);
    },
    showModal() { this.open = true; },
    close() { this.open = false; this.emit("close"); },
    focus() {},
    scrollTo(x, y) {
      if (typeof x === "object" && x) { this.scrollTop = x.top || 0; }
      else { this.scrollLeft = x || 0; this.scrollTop = y || 0; }
    },
    scrollIntoView() {},
    append(...nodes) { this.children.push(...nodes); },
    appendChild(node) { this.children.push(node); return node; },
    replaceChildren(...nodes) { this.innerHTML = ""; this.children = [...nodes]; },
    getBoundingClientRect() {
      const w = parseFloat(this.style.width) || 800;
      const h = parseFloat(this.style.height) || 600;
      return { left: 0, top: 0, right: w, bottom: h, width: w, height: h };
    },
    querySelector(sel) {
      if (typeof sel === "string" && sel.startsWith("#") && doc) return doc.getElementById(sel.slice(1));
      return makeElement(id + ":" + sel, doc);
    },
    querySelectorAll() { return []; },
    closest() { return null; }
  };
}

async function bootSite(siteDir, initialUrl) {
  const parsed = new URL(initialUrl);
  const elements = new Map();
  const fetches = [];
  const navLinks = ["map", "stories", "sources", "photos", "roam", "shelf", "about"].map(v => {
    const link = makeElement("nav-" + v);
    link.dataset.view = v;
    return link;
  });
  const doc = {
    title: "",
    activeElement: { tagName: "BODY" },
    documentElement: { dataset: {} },
    body: null,
    createElement(tag) {
      const el = makeElement("created-" + tag, doc);
      el.tagName = String(tag || "DIV").toUpperCase();
      return el;
    },
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, makeElement(id, doc));
      return elements.get(id);
    },
    querySelector(sel) {
      if (sel === '.main-nav [data-view="roam"]') return navLinks.find(l => l.dataset.view === "roam");
      if (sel === ".photo-lightbox-details") return doc.getElementById("photo-lightbox-details");
      if (sel === "#view-stories .story-controls") return doc.getElementById("story-controls");
      return null;
    },
    querySelectorAll(sel) {
      if (sel === ".main-nav [data-view]") return navLinks;
      if (sel === "dialog[open]") return [...elements.values()].filter(e => e.open);
      if (sel === "dialog") return [];
      return [];
    },
    addEventListener() {}
  };
  doc.body = makeElement("body", doc);

  for (const v of ["map", "sources", "stories", "read", "photos", "roam", "shelf", "about", "checks"]) {
    doc.getElementById("view-" + v).hidden = v !== "map";
  }
  doc.getElementById("load-error").hidden = true;
  doc.getElementById("supplement-error").hidden = true;
  doc.getElementById("photo-aerial-notice").hidden = true;
  doc.getElementById("photo-collections-summary").hidden = true;
  doc.getElementById("photo-landmark-toolbar").hidden = true;
  doc.getElementById("photo-lightbox-copyright-warn").hidden = true;

  const locationObj = {
    href: parsed.href,
    origin: parsed.origin,
    protocol: parsed.protocol,
    host: parsed.host,
    hostname: parsed.hostname,
    pathname: parsed.pathname,
    search: parsed.search,
    hash: parsed.hash
  };

  const sandbox = {
    console,
    URL,
    URLSearchParams,
     Set, Map, Promise, Math, Number, String, Boolean, Array, Object, RegExp, Error, JSON,
    setTimeout, clearTimeout,
    requestAnimationFrame: fn => setTimeout(fn, 0),
    cancelAnimationFrame: id => clearTimeout(id),
    location: locationObj,
    history: {
      state: null,
      replaceState(st, _t, url) {
        this.state = st;
        if (url) {
          const u = new URL(url, locationObj.origin);
          locationObj.hash = u.hash;
          locationObj.search = u.search;
          locationObj.href = u.href;
        }
      },
      pushState(st, _t, url) { this.replaceState(st, _t, url); }
    },
    localStorage: { getItem: () => "{}", setItem() {} },
    navigator: {},
    document: doc,
    fetch: async (relUrl) => {
      const clean = String(relUrl).replace(/^\//, "");
      fetches.push(clean);
      const filePath = path.join(siteDir, clean);
      if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
        return { ok: false, status: 404, json: async () => { throw new Error("404"); } };
      }
      const raw = fs.readFileSync(filePath, "utf8");
      return { ok: true, status: 200, json: async () => JSON.parse(raw), text: async () => raw };
    }
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  const winListeners = new Map();
  sandbox.addEventListener = (type, fn) => {
    if (!winListeners.has(type)) winListeners.set(type, []);
    winListeners.get(type).push(fn);
  };
  sandbox.emitWindow = (type, ev = {}) => {
    for (const fn of (winListeners.get(type) || [])) fn(ev);
  };
  sandbox.scrollTo = () => {};

  // Minimal stubs for sibling views not under photo gallery test
  sandbox.ZhangqiuChecks = { render() {}, showNote() {}, placeUrl: () => "#map", describe: () => "", areaNote: () => "" };
  sandbox.ZhangqiuReader = { render: () => null };
  sandbox.ZhangqiuShareCard = { openForStory() {}, openForPlace() {} };
  sandbox.ZhangqiuSourcePage = { show() {} };
  sandbox.ZhangqiuSpacetimeMap = {
    init() {},
    onDataLoaded() {},
    onViewChange() {},
    applyRouteParams() {},
    lookupItems: () => [],
    hasPlace: pid => ["zq-place-baimaiquan", "zq-place-mingshui", "zq-place-shuyuquan", "zq-place-longshan", "zq-place-xiaoqinghe", "zq-place-xiuyuanhe", "zq-place-shuangshan", "zq-place-wenzu"].includes(pid)
  };
  sandbox.ZhangqiuRagAssistant = { init() {}, onDataLoaded() {}, open() {}, available: async () => false, hasOriginals: () => false };
  sandbox.ZhangqiuRoam = { init() {}, pause() {}, render: async () => {} };

  const ctx = vm.createContext(sandbox);
  for (const scriptRel of ["js/collection.js", "js/lookup.js", "js/reading-room.js", "js/photo-viewer.js", "app.js"]) {
    const code = fs.readFileSync(path.join(siteDir, scriptRel), "utf8");
    vm.runInContext(code, ctx, { filename: scriptRel });
  }

  for (let i = 0; i < 50 && !sandbox.ZhangqiuApp?.state?.dataLoaded; i++) {
    await new Promise(r => setTimeout(r, 10));
  }
  await new Promise(r => setTimeout(r, 20));
  return { sandbox, doc, fetches, navLinks };
}

(async () => {
  const [deployedDir, plainDir] = process.argv.slice(2);

  // 1. Default entry (no ?local=1, no #hash, untouched empty catalog.json) with deployed direct gallery
  const deployed = await bootSite(deployedDir, "https://preview.example.test/");
  const app = deployed.sandbox.ZhangqiuApp;
  const room = deployed.sandbox.ZhangqiuRoom;
  const el = id => deployed.doc.getElementById(id);

  if (!app.state.dataLoaded) throw new Error("deployed site failed to load");
  if (app.state.view !== "photos" || el("view-photos").hidden || !el("view-map").hidden) {
    throw new Error("default entry did not open photos view directly: view=" + app.state.view);
  }
  if (el("photo-count").textContent !== "46 张影像") {
    throw new Error("expected 46 photos at default entry, got: " + el("photo-count").textContent);
  }

  // Verify exact order of all 46 rendered img src attributes: 31 sizhong followed by 15 aerial
  const gridHtml = el("photo-grid").innerHTML;
  const srcs = [...gridHtml.matchAll(/<img\s+src="([^"]+)"/g)].map(m => m[1]);
  if (srcs.length !== 46) throw new Error("expected 46 <img> tags, got: " + srcs.length);
  for (let i = 1; i <= 31; i++) {
    const expected = `assets/gallery/sizhong-2008/slide_${String(i).padStart(2, "0")}.webp`;
    if (srcs[i - 1] !== expected) throw new Error(`item ${i} mismatch: ${srcs[i - 1]} != ${expected}`);
  }
  for (let i = 1; i <= 15; i++) {
    const expected = `assets/gallery/aerial-panorama/slide_${String(i).padStart(2, "0")}.webp`;
    if (srcs[30 + i] !== expected) throw new Error(`item ${31 + i} mismatch: ${srcs[30 + i]} != ${expected}`);
  }

  // Verify authors, original links, and timestamps
  for (const requiredText of [
    "纪实的中登",
    "https://v.douyin.com/wu6L-nfGbi4/",
    "2008 年初",
    "🌍我在地球的日子✈️",
    "https://v.douyin.com/N2H1wI4li5w/",
    "拍摄年份未知（unknown）"
  ]) {
    if (!gridHtml.includes(requiredText) && !el("photo-collections-summary").innerHTML.includes(requiredText)) {
      throw new Error("missing required attribution/link/time: " + requiredText);
    }
  }

  // Verify NO restricted / local-only / preview-gate copy appears anywhere
  const combinedText = el("photo-collections-summary").innerHTML + "\n" + gridHtml;
  for (const forbidden of ["仅本机参考", "版权受限", "内测参考", "copyrighted_reference_only"]) {
    if (combinedText.includes(forbidden)) {
      throw new Error("forbidden gating copy leaked into direct gallery: " + forbidden);
    }
  }
  if (!el("photo-aerial-notice").hidden) throw new Error("restricted aerial notice must stay hidden");

  // Verify two group filters (31 and 15) and landmark filter
  await room.renderPhotos(new URLSearchParams("group=2008四中与明水老照片"));
  if (el("photo-count").textContent !== "31 张影像") {
    throw new Error("group 1 count mismatch: " + el("photo-count").textContent);
  }
  await room.renderPhotos(new URLSearchParams("group=当代章丘高空全景"));
  if (el("photo-count").textContent !== "15 张影像") {
    throw new Error("group 2 count mismatch: " + el("photo-count").textContent);
  }
  await room.renderPhotos(new URLSearchParams("group=当代章丘高空全景&landmark=明水古城"));
  if (el("photo-count").textContent !== "2 张影像") {
    throw new Error("landmark 明水古城 expected 2 aerial slides, got: " + el("photo-count").textContent);
  }

  // Verify lightbox opening, zoom/pan controls, prev/next switching, and clean non-gated metadata
  await room.renderPhotos(new URLSearchParams(""));
  app.openPhotoLightbox(app.state.photos[0], { gallery: app.state.photos, index: 0 });
  if (!el("photo-lightbox").open) throw new Error("lightbox failed to open");
  if (!el("photo-lightbox-attr").textContent.includes("纪实的中登")) throw new Error("lightbox author 1 mismatch");
  if (el("photo-lightbox-origin-link").href !== "https://v.douyin.com/wu6L-nfGbi4/") throw new Error("lightbox link 1 mismatch");
  if (!el("photo-lightbox-copyright-warn").hidden) throw new Error("lightbox copyright warn must be hidden");
  if (el("photo-lightbox-license").classList.contains("is-restricted")) throw new Error("lightbox license must not be marked restricted");

  const viewer = deployed.sandbox.ZhangqiuPhotoViewer;
  el("photo-zoom-in").emit("click");
  if (!viewer.zoomed() || viewer.getScale() < 2) throw new Error("viewer zoomIn failed");
  const beforeScrollLeft = el("photo-stage").scrollLeft;
  viewer.panBy(50, 30);
  if (el("photo-stage").scrollLeft !== beforeScrollLeft + 50) throw new Error("viewer panBy failed");
  viewer.reset();

  // Jump to slide 32 (first aerial slide) via next button from index 30
  app.openPhotoLightbox(app.state.photos[30], { gallery: app.state.photos, index: 30 });
  el("photo-lightbox-next").onclick();
  if (!el("photo-lightbox-attr").textContent.includes("🌍我在地球的日子✈️")) {
    throw new Error("stepping from slide 31 to slide 32 did not switch to aerial collection");
  }
  if (el("photo-lightbox-origin-link").href !== "https://v.douyin.com/N2H1wI4li5w/") {
    throw new Error("lightbox link 2 mismatch");
  }
  el("photo-lightbox").close();

  // Explicit #map navigation still renders the map view cleanly
  deployed.sandbox.location.hash = "#map";
  deployed.sandbox.emitWindow("hashchange");
  if (app.state.view !== "map" || el("view-map").hidden || !el("view-photos").hidden) {
    throw new Error("switching to #map failed when direct gallery is active");
  }

  // 2. Missing manifest fallback: plain public build works identically to baseline without errors
  const plain = await bootSite(plainDir, "https://preview.example.test/");
  if (!plain.sandbox.ZhangqiuApp.state.dataLoaded) throw new Error("plain site failed to load when manifest missing");
  if (plain.sandbox.ZhangqiuApp.state.view !== "map") {
    throw new Error("plain site without manifest should default to map view, got: " + plain.sandbox.ZhangqiuApp.state.view);
  }
  if (!plain.doc.getElementById("load-error").hidden || !plain.doc.getElementById("supplement-error").hidden) {
    throw new Error("missing direct_gallery.json should not trigger error banners");
  }
  await plain.sandbox.ZhangqiuRoom.renderPhotos(new URLSearchParams(""));
  if (plain.doc.getElementById("photo-count").textContent !== "0 张影像") {
    throw new Error("plain site expected 0 photos");
  }

  // 3. ?local=1 loopback isolation: does not fetch data/direct_gallery.json
  const localBoot = await bootSite(deployedDir, "http://127.0.0.1:8080/?local=1#map");
  if (localBoot.fetches.includes("data/direct_gallery.json")) {
    throw new Error("?local=1 mode must not fetch deployment direct_gallery.json");
  }

  console.log("DIRECT_GALLERY_FRONTEND_OK");
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
        harness_path = self.root / "direct_gallery_harness.js"
        harness_path.write_text(harness_code, encoding="utf-8")
        proc = subprocess.run(
            [node, str(harness_path), str(deployed_site), str(plain_site)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DIRECT_GALLERY_FRONTEND_OK", proc.stdout)

    def test_headless_browser_default_entry_46_photos_and_map_coexistence(self) -> None:
        browser = _chromium()
        if not browser:
            self.skipTest("Chromium/Chrome/Edge not installed in this environment")

        deployed_site = self.root / "browser_deployed"
        bdg.build_direct_gallery(
            site_output=deployed_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        browser_check = """
(async () => {
  const assert = (ok, msg) => { if (!ok) throw new Error(msg); };
  const pause = ms => new Promise(r => setTimeout(r, ms));
  const el = id => document.getElementById(id);
  try {
    const app = window.ZhangqiuApp;
    for (let i = 0; i < 250 && !(app?.state?.dataLoaded && el("photo-grid").querySelectorAll(".photo-card-direct").length === 46); i++) {
      await pause(15);
    }
    assert(app.state.dataLoaded, "app did not finish loading");
    assert(app.state.view === "photos" && !el("view-photos").hidden, "default URL did not land on photos view");
    const cards = [...el("photo-grid").querySelectorAll(".photo-card-direct")];
    assert(cards.length === 46, "expected 46 direct cards, got " + cards.length);
    assert(cards.slice(0, 31).every(c => c.dataset.collection === "sizhong-2008"), "first 31 cards must be sizhong-2008");
    assert(cards.slice(31).every(c => c.dataset.collection === "aerial-panorama"), "last 15 cards must be aerial-panorama");
    const imgs = cards.map(c => c.querySelector("img"));
    for (let i = 0; i < 200 && !imgs.every(im => im.complete && im.naturalWidth > 0); i++) await pause(15);
    assert(imgs.every(im => im.complete && im.naturalWidth > 0), "not all 46 WebP images decoded cleanly");
    assert(!el("view-photos").textContent.includes("仅本机参考") && !el("view-photos").textContent.includes("内测参考"), "restricted copy visible");

    // Verify map layers still work when switching to #map
    location.hash = "map";
    for (let i = 0; i < 200 && (el("view-map").hidden || !el("map-status-line").textContent.includes("4/4")); i++) {
      await pause(15);
    }
    assert(!el("view-map").hidden && el("map-status-line").textContent.includes("4/4"), "map layers failed after direct gallery");
    document.documentElement.dataset.directGalleryBrowser = "ok";
  } catch (err) {
    document.documentElement.dataset.directGalleryBrowser = err.message || String(err);
  }
})();
"""
        index_html = deployed_site / "index.html"
        index_html.write_text(
            index_html.read_text(encoding="utf-8").replace("</body>", '<script src="direct-check.js" defer></script></body>'),
            encoding="utf-8",
        )
        (deployed_site / "direct-check.js").write_text(browser_check, encoding="utf-8")

        image_statuses: list[tuple[str, int]] = []

        class RecordingHandler(SimpleHTTPRequestHandler):
            def send_response(self, code: int, message: str | None = None) -> None:
                if self.path.startswith("/assets/gallery/"):
                    image_statuses.append((self.path, code))
                super().send_response(code, message)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(RecordingHandler, directory=str(deployed_site)))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            iso_args, browser_env = _isolated_browser_args_and_env(self.root / "browser_prof")
            cmd = [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--no-proxy-server",
                "--disable-background-networking",
                "--window-size=1280,900",
                "--virtual-time-budget=10000",
                *iso_args,
                "--dump-dom",
            ]
            if sys.platform.startswith("linux"):
                cmd.extend(["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"])
            # Bare default URL without ?local=1 and without #photos
            url = f"http://127.0.0.1:{server.server_port}/"
            proc = subprocess.run(
                [*cmd, url],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                env=browser_env,
                timeout=45,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
            match = re.search(r'data-direct-gallery-browser="([^"]+)"', proc.stdout)
            self.assertEqual("ok", match.group(1) if match else f"Browser check incomplete: {proc.stdout[-500:]}")
            ok_paths = {p for p, code in image_statuses if code == 200}
            self.assertEqual(len(ok_paths), 46)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)

    def test_coexistence_with_legacy_catalog_sharded_entries_and_aerial_preview_via_node(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required for frontend coexistence integration test")

        coexist_site = self.root / "coexist_site"
        bdg.build_direct_gallery(
            site_output=coexist_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        meta = _populate_synthetic_legacy_edition(coexist_site, include_local=True)
        self.assertEqual(meta["source_count"], 6)
        self.assertEqual(meta["entry_count"], 8)
        expanded = entry_bundle.expand_entries(
            json.loads((coexist_site / "data" / "entries.json").read_text(encoding="utf-8")),
            lambda name: (coexist_site / "data" / name).read_bytes(),
        )
        self.assertEqual(
            [],
            validate_public.validate(
                json.loads((coexist_site / "data" / "catalog.json").read_text(encoding="utf-8")),
                expanded,
                public_only=True,
            ),
        )

        legacy_only_site = self.root / "legacy_only_site"
        shutil.copytree(coexist_site, legacy_only_site)
        (legacy_only_site / "data" / "direct_gallery.json").unlink()

        harness_code = r"""
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeElement(id, doc) {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  return {
    id,
    tagName: "DIV",
    hidden: false,
    disabled: false,
    checked: false,
    open: false,
    value: "",
    src: "",
    href: "",
    alt: "",
    textContent: "",
    _innerHTML: "",
    dataset: {},
    children: [],
    complete: true,
    naturalWidth: 1600,
    naturalHeight: 1200,
    clientWidth: 900,
    clientHeight: 600,
    scrollLeft: 0,
    scrollTop: 0,
    options: [],
    style: {
      width: "",
      height: "",
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { this[k] = ""; }
    },
    classList: {
      add(...cs) { cs.forEach(c => classes.add(c)); },
      remove(...cs) { cs.forEach(c => classes.delete(c)); },
      toggle(c, force) {
        const next = force === undefined ? !classes.has(c) : Boolean(force);
        if (next) classes.add(c); else classes.delete(c);
        return next;
      },
      contains(c) { return classes.has(c); }
    },
    set innerHTML(val) {
      this._innerHTML = String(val ?? "");
      this.textContent = this._innerHTML.replace(/<[^>]*>/g, " ");
      if (["story-period", "story-source", "story-record-type", "source-order", "rag-era-filter", "rag-record-filter"].includes(id)) {
        const opts = [];
        const re = /<option\s+value="([^"]*)"/g;
        let m;
        while ((m = re.exec(this._innerHTML)) !== null) opts.push({ value: m[1] });
        this.options = opts;
      }
    },
    get innerHTML() { return this._innerHTML; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    toggleAttribute(k, force) {
      const next = force === undefined ? !attrs.has(k) : Boolean(force);
      if (next) attrs.set(k, ""); else attrs.delete(k);
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    emit(type, ev = {}) {
      for (const fn of (listeners.get(type) || [])) fn(ev);
    },
    click() {
      if (typeof this.onclick === "function") this.onclick({});
      this.emit("click", {});
    },
    reset() {},
    showModal() { this.open = true; },
    close() { this.open = false; this.emit("close"); },
    focus() {},
    scrollTo(x, y) {
      if (typeof x === "object" && x) { this.scrollTop = x.top || 0; }
      else { this.scrollLeft = x || 0; this.scrollTop = y || 0; }
    },
    scrollIntoView() {},
    append(...nodes) {
      this.children.push(...nodes);
      const extra = nodes.map(n => typeof n === "string" ? n : (n?.textContent || "")).join("");
      if (extra) this.textContent += extra;
    },
    appendChild(node) { this.append(node); return node; },
    replaceChildren(...nodes) { this._innerHTML = ""; this.textContent = ""; this.children = []; this.append(...nodes); },
    getBoundingClientRect() {
      const w = parseFloat(this.style.width) || 800;
      const h = parseFloat(this.style.height) || 600;
      return { left: 0, top: 0, right: w, bottom: h, width: w, height: h };
    },
    querySelector(sel) {
      if (typeof sel === "string" && sel.startsWith("#") && doc) return doc.getElementById(sel.slice(1));
      if (sel === "input" && id === "lookup-dialog" && doc) return doc.getElementById("lookup-input");
      return makeElement(id + ":" + sel, doc);
    },
    querySelectorAll() { return []; },
    closest() { return null; }
  };
}

async function bootSite(siteDir, initialUrl) {
  const parsed = new URL(initialUrl);
  const elements = new Map();
  const fetches = [];
  const navLinks = ["map", "stories", "sources", "photos", "roam", "shelf", "about"].map(v => {
    const link = makeElement("nav-" + v);
    link.dataset.view = v;
    return link;
  });
  const doc = {
    title: "",
    activeElement: { tagName: "BODY" },
    documentElement: { dataset: {} },
    body: null,
    createElement(tag) {
      const name = String(tag || "DIV").toLowerCase();
      const el = makeElement(name === "dialog" ? "lookup-dialog" : ("created-" + name), doc);
      el.tagName = name.toUpperCase();
      return el;
    },
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, makeElement(id, doc));
      return elements.get(id);
    },
    querySelector(sel) {
      if (sel === '.main-nav [data-view="roam"]') return navLinks.find(l => l.dataset.view === "roam");
      if (sel === ".photo-lightbox-details") return doc.getElementById("photo-lightbox-details");
      if (sel === "#view-stories .story-controls") return doc.getElementById("story-controls");
      return null;
    },
    querySelectorAll(sel) {
      if (sel === ".main-nav [data-view]") return navLinks;
      if (sel === "dialog[open]") return [...elements.values()].filter(e => e.open);
      if (sel === "dialog") return [];
      return [];
    },
    addEventListener() {}
  };
  doc.body = makeElement("body", doc);

  for (const v of ["map", "sources", "stories", "read", "photos", "roam", "shelf", "about", "checks"]) {
    doc.getElementById("view-" + v).hidden = v !== "map";
  }
  doc.getElementById("load-error").hidden = true;
  doc.getElementById("supplement-error").hidden = true;
  doc.getElementById("photo-aerial-notice").hidden = true;
  doc.getElementById("photo-collections-summary").hidden = true;
  doc.getElementById("photo-landmark-toolbar").hidden = true;
  doc.getElementById("photo-lightbox-copyright-warn").hidden = true;
  doc.getElementById("story-record-type").value = "all";
  doc.getElementById("story-source").value = "all";
  doc.getElementById("story-period").value = "all";
  doc.getElementById("source-order").value = "id";

  const locationObj = {
    href: parsed.href,
    origin: parsed.origin,
    protocol: parsed.protocol,
    host: parsed.host,
    hostname: parsed.hostname,
    pathname: parsed.pathname,
    search: parsed.search,
    hash: parsed.hash
  };

  const sandbox = {
    console,
    URL,
    URLSearchParams,
    TextDecoder,
    Uint8Array,
    ArrayBuffer,
    crypto: crypto.webcrypto,
    AbortController,
    Set, Map, Promise, Math, Number, String, Boolean, Array, Object, RegExp, Error, JSON,
    setTimeout, clearTimeout,
    requestAnimationFrame: fn => setTimeout(fn, 0),
    cancelAnimationFrame: id => clearTimeout(id),
    location: locationObj,
    history: {
      state: null,
      replaceState(st, _t, url) {
        this.state = st;
        if (url) {
          const u = new URL(url, locationObj.origin);
          locationObj.hash = u.hash;
          locationObj.search = u.search;
          locationObj.href = u.href;
        }
      },
      pushState(st, _t, url) { this.replaceState(st, _t, url); }
    },
    localStorage: { getItem: () => "{}", setItem() {} },
    navigator: {},
    document: doc,
    fetch: async (relUrl) => {
      const clean = String(relUrl).replace(/^\//, "");
      fetches.push(clean);
      const filePath = path.join(siteDir, clean);
      if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
        return { ok: false, status: 404, json: async () => { throw new Error("404"); } };
      }
      const rawBuf = fs.readFileSync(filePath);
      const rawText = rawBuf.toString("utf8");
      return {
        ok: true,
        status: 200,
        arrayBuffer: async () => rawBuf.buffer.slice(rawBuf.byteOffset, rawBuf.byteOffset + rawBuf.byteLength),
        json: async () => JSON.parse(rawText),
        text: async () => rawText
      };
    }
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  const winListeners = new Map();
  sandbox.addEventListener = (type, fn) => {
    if (!winListeners.has(type)) winListeners.set(type, []);
    winListeners.get(type).push(fn);
  };
  sandbox.emitWindow = (type, ev = {}) => {
    for (const fn of (winListeners.get(type) || [])) fn(ev);
  };
  sandbox.scrollTo = () => {};

  sandbox.ZhangqiuChecks = { render() {}, showNote() {}, placeUrl: () => "#map", describe: () => "", areaNote: () => "" };
  sandbox.ZhangqiuReader = { render: () => null };
  sandbox.ZhangqiuShareCard = { openForStory() {}, openForPlace() {} };
  sandbox.ZhangqiuSourcePage = { show() {} };
  sandbox.ZhangqiuRuler = { summary: () => "" };
  sandbox.ZhangqiuSpacetimeMap = {
    init() {},
    onDataLoaded() {},
    onViewChange() {},
    applyRouteParams() {},
    matchDistance: () => null,
    lookupItems: () => [],
    hasPlace: pid => ["zq-place-baimaiquan", "zq-place-mingshui", "zq-place-shuyuquan", "zq-place-longshan", "zq-place-chengziya", "zq-place-xiuhui", "zq-place-jinyangguan"].includes(pid)
  };
  sandbox.ZhangqiuRoam = { init() {}, pause() {}, render: async () => {} };

  const ctx = vm.createContext(sandbox);
  for (const scriptRel of ["js/collection.js", "js/lookup.js", "js/reading-room.js", "js/photo-viewer.js", "js/rag-assistant.js", "app.js"]) {
    const code = fs.readFileSync(path.join(siteDir, scriptRel), "utf8");
    vm.runInContext(code, ctx, { filename: scriptRel });
  }

  for (let i = 0; i < 60 && !sandbox.ZhangqiuApp?.state?.dataLoaded; i++) {
    await new Promise(r => setTimeout(r, 10));
  }
  await new Promise(r => setTimeout(r, 25));
  return { sandbox, doc, fetches };
}

(async () => {
  const [coexistDir, legacyOnlyDir] = process.argv.slice(2);
  const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

  // === Scenario 1: direct_gallery.json + non-empty catalog (with preview_aerial_manifest) + sharded entries (with legacy ZQ-IMG-*.webp) ===
  const coexist = await bootSite(coexistDir, "https://preview.example.test/");
  const app = coexist.sandbox.ZhangqiuApp;
  const room = coexist.sandbox.ZhangqiuRoom;
  const el = id => coexist.doc.getElementById(id);

  assert(app.state.dataLoaded, "coexistence site failed to finish loading");
  assert(app.state.sources.size === 6, "expected 6 legacy catalog sources, got " + app.state.sources.size);
  assert(app.state.entries.length === 8, "expected 8 sharded entries, got " + app.state.entries.length);
  assert(!coexist.fetches.includes("data/aerial_preview.json"), "coexistence mode must NOT fetch legacy data/aerial_preview.json");
  assert(coexist.fetches.some(f => /^data\/places-[a-f0-9]{20}\.json$/.test(f)), "expected places shard fetch");
  assert(coexist.fetches.filter(f => /^data\/entries-[a-f0-9]{20}\.json$/.test(f)).length >= 2, "expected multiple entries shard fetches");

  // Default entry opens photos view with strictly 46 direct gallery photos in original 31 + 15 order
  assert(app.state.view === "photos" && !el("view-photos").hidden, "default entry must open photos view");
  assert(app.state.photos.length === 46, "state.photos must have strictly 46 items, got " + app.state.photos.length);
  assert(el("photo-count").textContent === "46 张影像", "expected 46 张影像, got " + el("photo-count").textContent);

  const gridHtml = el("photo-grid").innerHTML;
  const srcs = [...gridHtml.matchAll(/<img\s+src="([^"]+)"/g)].map(m => m[1]);
  assert(srcs.length === 46, "expected 46 <img> tags in photo-grid, got " + srcs.length);
  for (let i = 1; i <= 31; i++) {
    const exp = `assets/gallery/sizhong-2008/slide_${String(i).padStart(2, "0")}.webp`;
    assert(srcs[i - 1] === exp, `slide ${i} mismatch: ${srcs[i - 1]} != ${exp}`);
  }
  for (let i = 1; i <= 15; i++) {
    const exp = `assets/gallery/aerial-panorama/slide_${String(i).padStart(2, "0")}.webp`;
    assert(srcs[30 + i] === exp, `slide ${31 + i} mismatch: ${srcs[30 + i]} != ${exp}`);
  }
  assert(srcs.every(s => s.startsWith("assets/gallery/")), "all 影像志 images must come from assets/gallery/");
  assert(!gridHtml.includes("assets/photos/") && !gridHtml.includes("assets/aerial/"), "legacy photos or aerial images leaked into photo-grid");

  // Group tabs must strictly be direct gallery groups (no 高空全景, no 旧影与图版, etc.)
  const groupLabels = [...el("photo-groups").innerHTML.matchAll(/data-group="([^"]+)"/g)].map(m => m[1]);
  assert(
    JSON.stringify(groupLabels) === JSON.stringify(["全部", "2008四中与明水老照片", "当代章丘高空全景"]),
    "unexpected photo group tabs: " + JSON.stringify(groupLabels)
  );

  // Even explicit legacy URL params cannot resurrect legacy groups or legacy images
  for (const legacyQuery of ["group=高空全景", "group=旧影与图版", "image=ZQ-IMG-0001", "image=synth-preview-item--1"]) {
    await room.renderPhotos(new URLSearchParams(legacyQuery));
    assert(el("photo-count").textContent === "46 张影像", `legacy param ${legacyQuery} altered count: ${el("photo-count").textContent}`);
    const tabsAfter = [...el("photo-groups").innerHTML.matchAll(/data-group="([^"]+)"/g)].map(m => m[1]);
    assert(
      JSON.stringify(tabsAfter) === JSON.stringify(["全部", "2008四中与明水老照片", "当代章丘高空全景"]),
      `legacy param ${legacyQuery} leaked group tabs: ${JSON.stringify(tabsAfter)}`
    );
    assert(!el("photo-lightbox").open, `legacy image param ${legacyQuery} must not open lightbox`);
  }

  // Attempting to force-open a legacy entry photo or preview aerial slide while on #photos is rejected
  const entryWithAsset = app.state.entries.find(e => app.approvedAssets(e).length > 0);
  assert(entryWithAsset, "expected synthetic entry with approved ZQ-IMG asset");
  app.openPhotoLightbox(entryWithAsset.assets[0]);
  assert(!el("photo-lightbox").open, "legacy entry photo must not open in lightbox while view === photos");

  // Authors, original links, and absence of gating copy in gallery & lightbox
  const fullPhotosViewHtml = el("photo-collections-summary").innerHTML + "\n" + el("photo-groups").innerHTML + "\n" + gridHtml;
  for (const req of ["纪实的中登", "https://v.douyin.com/wu6L-nfGbi4/", "🌍我在地球的日子✈️", "https://v.douyin.com/N2H1wI4li5w/"]) {
    assert(fullPhotosViewHtml.includes(req), "missing author or link in photos view: " + req);
  }
  for (const forbidden of ["内测参考", "版权受限", "仅本机参考", "copyrighted_reference_only", "合成旧版航拍作者", "合成旧影图版"]) {
    assert(!fullPhotosViewHtml.includes(forbidden), "forbidden legacy text leaked into photos view: " + forbidden);
  }
  assert(el("photo-aerial-notice").hidden, "photo-aerial-notice must remain hidden");

  for (const idx of [0, 30, 31, 45]) {
    app.openPhotoLightbox(app.state.photos[idx], { gallery: app.state.photos, index: idx });
    assert(el("photo-lightbox").open, "lightbox failed to open at index " + idx);
    assert(el("photo-lightbox-copyright-warn").hidden, "copyright warn must stay hidden at index " + idx);
    assert(!el("photo-lightbox-license").classList.contains("is-restricted"), "restricted class leaked at index " + idx);
    const lbText = [
      el("photo-lightbox-eyebrow").textContent,
      el("photo-lightbox-license").textContent,
      el("photo-lightbox-title").textContent,
      el("photo-lightbox-desc").textContent,
      el("photo-lightbox-copyright-warn").textContent,
      el("photo-lightbox-attr").textContent,
      el("photo-lightbox-id").textContent
    ].join(" | ");
    for (const forbidden of ["内测参考", "版权受限", "仅本机参考"]) {
      assert(!lbText.includes(forbidden), `forbidden text ${forbidden} in lightbox at index ${idx}: ${lbText}`);
    }
  }
  el("photo-lightbox").close();
  assert(app.state.lightboxGallery.length === 0, "closing lightbox should clear lightboxGallery");

  // Lookup (Ctrl+K) & RAG (问章丘) photo queries only index/return direct gallery items
  el("open-lookup").click();
  el("lookup-input").value = "旧影图版";
  el("lookup-input").emit("input");
  assert(el("lookup-list").children.length === 0, "Ctrl+K lookup must not index legacy ZQ-IMG photos under 影像");
  el("lookup-input").value = "合成文献卷1";
  el("lookup-input").emit("input");
  assert(el("lookup-list").children.some(c => c.textContent.includes("书目")), "Ctrl+K lookup must still index legacy catalog books");
  el("lookup-dialog").close();

  const pqOld = room.photoQuestion("看看城子崖的老照片");
  assert(pqOld && pqOld.group === "2008四中与明水老照片" && pqOld.images.length === 0 && pqOld.all === 0,
    "photoQuestion for 城子崖老照片 must not pull legacy ZQ-IMG-0001 or 旧影与图版: " + JSON.stringify(pqOld));
  const pqMingshui = room.photoQuestion("看看明水的老照片");
  assert(pqMingshui && pqMingshui.group === "2008四中与明水老照片" && pqMingshui.images.length > 0 &&
    pqMingshui.images.every(p => p.path.startsWith("assets/gallery/sizhong-2008/")),
    "photoQuestion for 明水老照片 must return only direct gallery slides");
  const pqAerial = room.photoQuestion("看看章丘的高空全景");
  assert(pqAerial && pqAerial.group === "当代章丘高空全景" && pqAerial.images.length === 15 &&
    pqAerial.images.every(p => p.path.startsWith("assets/gallery/aerial-panorama/")),
    "photoQuestion for 高空全景 must return only 15 direct gallery aerial slides");

  // 地方书房 (#sources) renders all 6 synthetic books
  coexist.sandbox.location.hash = "#sources";
  coexist.sandbox.emitWindow("hashchange");
  assert(app.state.view === "sources" && !el("view-sources").hidden, "failed to switch to #sources");
  assert(el("stat-sources").textContent === "6" || el("stat-sources").textContent === 6, "stat-sources mismatch");
  assert(el("result-count").textContent === "6 份资料", "sources result-count mismatch: " + el("result-count").textContent);
  const sourceCards = [...el("source-grid").innerHTML.matchAll(/class="source-card"/g)];
  assert(sourceCards.length === 6, "expected 6 rendered source cards, got " + sourceCards.length);

  // 读章丘 (#stories) renders all 8 sharded entries and keeps their ZQ-IMG-*.webp reading thumbnails
  coexist.sandbox.location.hash = "#stories";
  coexist.sandbox.emitWindow("hashchange");
  assert(app.state.view === "stories" && !el("view-stories").hidden, "failed to switch to #stories");
  assert(el("story-result-count").textContent === "8 / 8 篇", "story-result-count mismatch: " + el("story-result-count").textContent);
  assert(el("story-photos-filter-label").textContent === "含图 4", "expected 含图 4 on #stories, got " + el("story-photos-filter-label").textContent);
  assert(el("story-list").innerHTML.includes("assets/photos/ZQ-IMG-0001.webp"), "#stories cards should still show approved entry thumbnails");

  // Returning to #photos after browsing #stories/#read still renders strictly the 46 direct gallery photos
  coexist.sandbox.location.hash = "#read?id=zq-synth-entry-01";
  coexist.sandbox.emitWindow("hashchange");
  app.openPhotoLightbox(entryWithAsset.assets[0], { gallery: entryWithAsset.assets, index: 0 });
  assert(el("photo-lightbox").open, "article reading photo should still open in lightbox on #read");
  coexist.sandbox.location.hash = "#photos";
  coexist.sandbox.emitWindow("hashchange");
  assert(!el("photo-lightbox").open, "navigating to #photos must close open article lightbox");
  assert(el("photo-count").textContent === "46 张影像", "returning to #photos must keep 46 direct gallery photos");

  // === Scenario 2: direct_gallery.json absent -> legacy preview_aerial_manifest + entry assets preserved ===
  const legacyOnly = await bootSite(legacyOnlyDir, "https://preview.example.test/");
  assert(legacyOnly.sandbox.ZhangqiuApp.state.view === "map", "without direct_gallery.json default view must be map");
  await legacyOnly.sandbox.ZhangqiuRoom.renderPhotos(new URLSearchParams(""));
  assert(legacyOnly.fetches.includes("data/aerial_preview.json"), "without direct_gallery.json preview aerial must load");
  assert(legacyOnly.doc.getElementById("photo-count").textContent === "10 张影像",
    "expected 4 entry photos + 6 preview aerial = 10 photos when direct_gallery.json is absent, got " +
    legacyOnly.doc.getElementById("photo-count").textContent);
  await legacyOnly.sandbox.ZhangqiuRoom.renderPhotos(new URLSearchParams("group=高空全景"));
  assert(!legacyOnly.doc.getElementById("photo-aerial-notice").hidden, "legacy preview aerial notice should appear when direct_gallery.json is absent");
  assert(legacyOnly.doc.getElementById("photo-grid").innerHTML.includes("内测参考 · 版权归原作者"), "legacy preview badge should appear when direct_gallery.json is absent");

  // === Scenario 3: ?local=1 loopback mode on coexistence site -> unchanged local behavior ===
  const localBoot = await bootSite(coexistDir, "http://127.0.0.1:8080/?local=1#photos?group=高空全景");
  assert(!localBoot.fetches.includes("data/direct_gallery.json"), "?local=1 must not fetch data/direct_gallery.json");
  assert(!localBoot.fetches.includes("data/aerial_preview.json"), "?local=1 must not fetch public data/aerial_preview.json");
  assert(localBoot.fetches.includes("local/aerial/panoramas.json"), "?local=1 must fetch local/aerial/panoramas.json");
  await localBoot.sandbox.ZhangqiuRoom.renderPhotos(new URLSearchParams("group=高空全景"));
  assert(localBoot.doc.getElementById("photo-count").textContent === "2 张影像",
    "?local=1 expected 2 local aerial slides, got " + localBoot.doc.getElementById("photo-count").textContent);
  assert(localBoot.doc.getElementById("photo-grid").innerHTML.includes("版权受限 · 仅本机参考"),
    "?local=1 local aerial badge should remain intact");

  console.log("COEXISTENCE_NODE_OK");
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
        harness_path = self.root / "coexistence_harness.js"
        harness_path.write_text(harness_code, encoding="utf-8")
        proc = subprocess.run(
            [node, str(harness_path), str(coexist_site), str(legacy_only_site)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("COEXISTENCE_NODE_OK", proc.stdout)

    def test_headless_browser_coexistence_with_legacy_catalog_sharded_entries_and_aerial_preview(self) -> None:
        browser = _chromium()
        if not browser:
            self.skipTest("Chromium/Chrome/Edge not installed in this environment")

        coexist_site = self.root / "browser_coexist"
        bdg.build_direct_gallery(
            site_output=coexist_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        _populate_synthetic_legacy_edition(coexist_site, include_local=True)

        coexist_check = """
(async () => {
  const assert = (ok, msg) => { if (!ok) throw new Error(msg); };
  const pause = ms => new Promise(r => setTimeout(r, ms));
  const el = id => document.getElementById(id);
  try {
    const app = window.ZhangqiuApp;
    for (let i = 0; i < 250 && !app?.state?.dataLoaded; i++) await pause(10);
    assert(app.state.dataLoaded, "app did not finish loading");

    if (app.localMode) {
      for (let i = 0; i < 200 && !el("photo-groups").textContent.includes("高空全景"); i++) await pause(10);
      assert(el("photo-count").textContent === "2 张影像", "local mode expected 2 local aerial slides, got " + el("photo-count").textContent);
      assert(!el("photo-aerial-notice").hidden, "local mode aerial notice must be visible");
      assert(el("photo-grid").textContent.includes("版权受限 · 仅本机参考"), "local mode restricted tag missing");
      document.documentElement.dataset.coexistBrowser = "local-ok";
      return;
    }

    if (!app.state.directGallery) {
      assert(app.state.view === "map" && !el("view-map").hidden, "missing direct_gallery.json must default to map view");
      location.hash = "photos";
      for (let i = 0; i < 200 && el("photo-count").textContent !== "10 张影像"; i++) await pause(10);
      assert(el("photo-count").textContent === "10 张影像", "fallback expected 10 legacy photos, got " + el("photo-count").textContent);
      const aerialBtn = [...el("photo-groups").querySelectorAll("button")].find(b => b.dataset.group === "高空全景");
      assert(aerialBtn, "fallback missing 高空全景 group");
      aerialBtn.click();
      for (let i = 0; i < 100 && el("photo-aerial-notice").hidden; i++) await pause(10);
      assert(el("view-photos").textContent.includes("内测参考"), "fallback missing 内测参考 copy");
      document.documentElement.dataset.coexistBrowser = "fallback-ok";
      return;
    }

    // Coexistence default entry (no ?local=1): strictly 46 direct gallery cards in 31 + 15 order
    for (let i = 0; i < 200 && el("photo-grid").querySelectorAll("figure").length !== 46; i++) await pause(10);
    assert(app.state.view === "photos" && !el("view-photos").hidden, "default URL did not land on photos view");
    assert(el("photo-count").textContent === "46 张影像", "expected 46 张影像, got " + el("photo-count").textContent);

    const figures = [...el("photo-grid").querySelectorAll("figure")];
    assert(figures.length === 46, "expected 46 figure elements, got " + figures.length);
    assert(figures.every(f => f.classList.contains("photo-card-direct")), "every card must be .photo-card-direct");
    assert(figures.slice(0, 31).every(f => f.dataset.collection === "sizhong-2008"), "first 31 must be sizhong-2008");
    assert(figures.slice(31).every(f => f.dataset.collection === "aerial-panorama"), "last 15 must be aerial-panorama");

    const imgs = figures.map(f => f.querySelector("img"));
    const srcs = imgs.map(im => im.getAttribute("src") || "");
    for (let i = 1; i <= 31; i++) {
      const exp = `assets/gallery/sizhong-2008/slide_${String(i).padStart(2, "0")}.webp`;
      assert(srcs[i - 1] === exp, `card ${i} src mismatch: ${srcs[i - 1]}`);
    }
    for (let i = 1; i <= 15; i++) {
      const exp = `assets/gallery/aerial-panorama/slide_${String(i).padStart(2, "0")}.webp`;
      assert(srcs[30 + i] === exp, `card ${31 + i} src mismatch: ${srcs[30 + i]}`);
    }
    assert(srcs.every(s => s.startsWith("assets/gallery/")), "non-gallery src detected");
    assert(!srcs.some(s => s.includes("assets/photos/") || s.includes("assets/aerial/")), "legacy photo/aerial leaked");
    for (let i = 0; i < 200 && !imgs.every(im => im.complete && im.naturalWidth > 0); i++) await pause(10);
    assert(imgs.every(im => im.complete && im.naturalWidth > 0), "not all 46 WebP images decoded");

    const groupTabs = [...el("photo-groups").querySelectorAll("button")].map(b => b.dataset.group);
    assert(
      JSON.stringify(groupTabs) === JSON.stringify(["全部", "2008四中与明水老照片", "当代章丘高空全景"]),
      "unexpected group tabs: " + JSON.stringify(groupTabs)
    );
    const photosText = el("view-photos").textContent;
    for (const bad of ["内测参考", "版权受限", "仅本机参考"]) {
      assert(!photosText.includes(bad), "forbidden gating copy in #view-photos: " + bad);
    }
    assert(photosText.includes("纪实的中登") && photosText.includes("🌍我在地球的日子✈️"), "missing author credits");
    const originLinks = [...el("view-photos").querySelectorAll('a[href*="douyin.com"]')].map(a => a.href);
    assert(originLinks.includes("https://v.douyin.com/wu6L-nfGbi4/") && originLinks.includes("https://v.douyin.com/N2H1wI4li5w/"),
      "missing original Douyin links");

    // Open lightbox on slide 31 and step to slide 32: verify clean metadata without gating copy
    figures[30].querySelector("button[data-image]").click();
    assert(el("photo-lightbox").open, "lightbox did not open");
    for (const bad of ["内测参考", "版权受限", "仅本机参考"]) {
      assert(!el("photo-lightbox").textContent.includes(bad), "forbidden gating copy in lightbox slide 31: " + bad);
    }
    el("photo-lightbox-next").click();
    assert(el("photo-lightbox-attr").textContent.includes("🌍我在地球的日子✈️"), "lightbox step to slide 32 failed");
    for (const bad of ["内测参考", "版权受限", "仅本机参考"]) {
      assert(!el("photo-lightbox").textContent.includes(bad), "forbidden gating copy in lightbox slide 32: " + bad);
    }
    el("close-photo-lightbox").click();

    // Verify 地方书房 (#sources) renders all 6 synthetic books
    location.hash = "sources";
    for (let i = 0; i < 150 && (el("view-sources").hidden || el("source-grid").querySelectorAll(".source-card").length !== 6); i++) {
      await pause(10);
    }
    assert(!el("view-sources").hidden && el("source-grid").querySelectorAll(".source-card").length === 6,
      "expected 6 books in #sources, got " + el("source-grid").querySelectorAll(".source-card").length);

    // Verify 读章丘 (#stories) renders all 8 sharded entries and their ZQ-IMG thumbnails
    location.hash = "stories";
    for (let i = 0; i < 150 && (el("view-stories").hidden || el("story-list").querySelectorAll(".story-card").length !== 8); i++) {
      await pause(10);
    }
    assert(!el("view-stories").hidden && el("story-list").querySelectorAll(".story-card").length === 8,
      "expected 8 entries in #stories, got " + el("story-list").querySelectorAll(".story-card").length);
    assert(el("story-result-count").textContent === "8 / 8 篇", "unexpected story-result-count");
    assert(el("story-list").querySelector('img[src="assets/photos/ZQ-IMG-0001.webp"]'), "missing legacy thumbnail on #stories card");

    // Verify article detail (#read) renders legacy illustration without polluting #photos
    location.hash = "read?id=zq-synth-entry-01";
    for (let i = 0; i < 150 && (el("view-read").hidden || !el("reader").querySelector('img[src="assets/photos/ZQ-IMG-0001.webp"]')); i++) {
      await pause(10);
    }
    assert(el("reader").querySelector('img[src="assets/photos/ZQ-IMG-0001.webp"]'), "missing article figure in #read");

    // Verify map layers & overlays load and jump back to #photos preserves strictly 46 cards
    location.hash = "map";
    for (
      let i = 0;
      i < 200 &&
      (el("view-map").hidden ||
        !el("map-status-line").textContent.includes("4/4") ||
        document.querySelector('#map-layer-bar [data-layer="heritage"]')?.hidden ||
        document.querySelector('#map-layer-bar [data-layer="historic"]')?.hidden);
      i++
    ) {
      await pause(10);
    }
    assert(!el("view-map").hidden && el("map-status-line").textContent.includes("4/4"), "map base layers failed");
    assert(!document.querySelector('#map-layer-bar [data-layer="heritage"]')?.hidden, "heritage layer button failed to enable");
    assert(!document.querySelector('#map-layer-bar [data-layer="historic"]')?.hidden, "historic map layer button failed to enable");
    location.hash = "photos";
    for (let i = 0; i < 100 && el("view-photos").hidden; i++) await pause(10);
    assert(el("photo-grid").querySelectorAll(".photo-card-direct").length === 46 &&
      el("photo-grid").querySelectorAll("figure").length === 46, "returning to #photos did not preserve strictly 46 cards");

    document.documentElement.dataset.coexistBrowser = "coexist-ok";
  } catch (err) {
    document.documentElement.dataset.coexistBrowser = err.message || String(err);
  }
})();
"""
        index_html = coexist_site / "index.html"
        index_html.write_text(
            index_html.read_text(encoding="utf-8").replace("</body>", '<script src="coexist-check.js" defer></script></body>'),
            encoding="utf-8",
        )
        (coexist_site / "coexist-check.js").write_text(coexist_check, encoding="utf-8")

        legacy_only_site = self.root / "browser_legacy_only"
        shutil.copytree(coexist_site, legacy_only_site)
        (legacy_only_site / "data" / "direct_gallery.json").unlink()

        def run_browser_against(site_dir: Path, path_and_query: str, profile_name: str) -> tuple[str, list[tuple[str, int]]]:
            recorded: list[tuple[str, int]] = []

            class Handler(SimpleHTTPRequestHandler):
                def send_response(self, code: int, message: str | None = None) -> None:
                    recorded.append((self.path.split("?", 1)[0], code))
                    super().send_response(code, message)

                def log_message(self, *args) -> None:
                    pass

            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(site_dir)))
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                iso_args, browser_env = _isolated_browser_args_and_env(self.root / profile_name)
                cmd = [
                    browser,
                    "--headless",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-proxy-server",
                    "--disable-background-networking",
                    "--window-size=1280,900",
                    "--virtual-time-budget=15000",
                    *iso_args,
                    "--dump-dom",
                ]
                if sys.platform.startswith("linux"):
                    cmd.extend(["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"])
                url = f"http://127.0.0.1:{srv.server_port}{path_and_query}"
                proc = subprocess.run(
                    [*cmd, url],
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    env=browser_env,
                    timeout=45,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
                m = re.search(r'data-coexist-browser="([^"]+)"', proc.stdout)
                status = m.group(1) if m else f"Browser check incomplete: {proc.stdout[-500:]}"
                return status, recorded
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(timeout=5)

        # 1. Coexistence default entry (no ?local=1)
        coexist_status, coexist_reqs = run_browser_against(coexist_site, "/", "prof_coexist")
        self.assertEqual(coexist_status, "coexist-ok")
        req_paths = {p for p, code in coexist_reqs if code == 200}
        self.assertEqual(len({p for p in req_paths if p.startswith("/assets/gallery/")}), 46)
        self.assertNotIn("/data/aerial_preview.json", {p for p, _ in coexist_reqs})
        self.assertFalse(any(p.startswith("/assets/aerial/") for p, _ in coexist_reqs))

        # 2. Missing direct_gallery.json fallback on legacy-populated site
        fallback_status, fallback_reqs = run_browser_against(legacy_only_site, "/", "prof_fallback")
        self.assertEqual(fallback_status, "fallback-ok")
        self.assertIn("/data/aerial_preview.json", {p for p, code in fallback_reqs if code == 200})

        # 3. ?local=1 loopback mode on coexistence site
        local_status, local_reqs = run_browser_against(
            coexist_site, "/?local=1#photos?group=%E9%AB%98%E7%A9%BA%E5%85%A8%E6%99%AF", "prof_local"
        )
        self.assertEqual(local_status, "local-ok")
        self.assertNotIn("/data/direct_gallery.json", {p for p, _ in local_reqs})
        self.assertIn("/local/aerial/panoramas.json", {p for p, code in local_reqs if code == 200})


if __name__ == "__main__":
    unittest.main()
