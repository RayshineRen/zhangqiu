"""Synthetic unit & integration tests for private aerial panorama manifest parsing, local preview generation, and public leak guards."""
from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_public  # noqa: E402
import check_repo_boundary  # noqa: E402
import prepare_local_reader as plr  # noqa: E402
import serve_local_rag  # noqa: E402
import validate_public  # noqa: E402

AERIAL_ITEM_ID = "20261229-102207-01-20261229-zhangqiu-douyin-aerial-"
AERIAL_AUTHOR = "🌍我在地球的日子✈️"
AERIAL_URL = "https://v.douyin.com/N2H1wI4li5w/"
AERIAL_LANDMARKS = [
    "章丘全域",
    "山大章丘龙山校区",
    "小清河章丘港区",
    "绣江河公园",
    "明水古城",
    "大站水库",
    "万达广场",
    "唐人中心",
]
SYNTHETIC_SLIDE_SPECS = [
    {
        "index": 1,
        "filename": "slide_01.jpg",
        "title": "第 1 帧 · 章丘全域鸟瞰",
        "landmarks": ["章丘全域"],
        "original_annotations": ["章丘全域", "明水主城方向"],
    },
    {
        "index": 2,
        "filename": "slide_02.jpg",
        "title": "第 2 帧 · 山大章丘龙山校区航拍",
        "landmarks": ["山大章丘龙山校区"],
        "original_annotations": ["山大章丘龙山校区", "经十东路走廊"],
    },
    {
        "index": 3,
        "filename": "slide_03.jpg",
        "title": "第 3 帧 · 小清河章丘港区航拍",
        "landmarks": ["小清河章丘港区"],
        "original_annotations": ["小清河章丘港区", "小清河复航航道"],
    },
    {
        "index": 4,
        "filename": "slide_04.jpg",
        "title": "第 4 帧 · 绣江河公园与明水古城",
        "landmarks": ["绣江河公园", "明水古城"],
        "original_annotations": ["绣江河公园", "明水古城"],
    },
    {
        "index": 5,
        "filename": "slide_05.jpg",
        "title": "第 5 帧 · 大站水库全景",
        "landmarks": ["大站水库"],
        "original_annotations": ["大站水库"],
    },
    {
        "index": 6,
        "filename": "slide_06.jpg",
        "title": "第 6 帧 · 万达广场与唐人中心商圈",
        "landmarks": ["万达广场", "唐人中心"],
        "original_annotations": ["万达广场", "唐人中心"],
    },
]


def _make_synthetic_image_bytes(width: int = 320, height: int = 180, seed: int = 1) -> bytes:
    """Create tiny synthetic JPEG (via Pillow) or valid PNG fallback in memory only."""
    color = ((seed * 47) % 200 + 30, (seed * 83) % 200 + 30, (seed * 129) % 200 + 30)
    try:
        from PIL import Image

        buf = io.BytesIO()
        img = Image.new("RGB", (width, height), color=color)
        img.putpixel((seed % width, seed % height), (255, 250, 220))
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except ImportError:
        raw_rows = b"".join(b"\x00" + bytes(color) * width for _ in range(height))

        def _chunk(kind: bytes, body: bytes) -> bytes:
            crc = zlib.crc32(kind + body) & 0xFFFFFFFF
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        return (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(raw_rows))
            + _chunk(b"IEND", b"")
        )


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
    """Isolate headless browser state per subtest without triggering Chrome 157 --user-data-dir hangs on Linux."""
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


class AerialPanoramaManifestAndBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-aerial-test-")
        self.root = Path(self.tmp.name)
        self.private_root = self.root / "data" / "private"
        self.media_root = self.private_root / "media"
        self.item_dir = self.media_root / "items" / AERIAL_ITEM_ID
        self.item_dir.mkdir(parents=True, exist_ok=True)
        self.slide_bytes: dict[str, bytes] = {}
        for idx in range(1, 7):
            fname = f"slide_0{idx}.jpg"
            blob = _make_synthetic_image_bytes(width=480 + idx * 16, height=270 + idx * 9, seed=idx)
            (self.item_dir / fname).write_bytes(blob)
            self.slide_bytes[fname] = blob

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write_manifest(self, rows: list[dict]) -> Path:
        manifest_path = self.media_root / "media_manifest.jsonl"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
            encoding="utf-8",
        )
        return manifest_path

    def _sample_record(self, **overrides) -> dict:
        base = {
            "schema_version": 1,
            "item_id": AERIAL_ITEM_ID,
            "media_category": "aerial_panorama",
            "platform": "douyin",
            "title": "章丘高空航拍全景组图（6帧合成样例）",
            "summary": "合成测试：章丘高空俯瞰与原图地名标注索引",
            "author": AERIAL_AUTHOR,
            "source_url": AERIAL_URL,
            "captured_year": "unknown",
            "landmarks": list(AERIAL_LANDMARKS),
            "slides": [dict(s) for s in SYNTHETIC_SLIDE_SPECS],
        }
        base.update(overrides)
        return base

    def test_parses_manifest_generates_local_aerial_bundle_and_verifies_bytes(self) -> None:
        spoken_video_row = {
            "item_id": "20261201-090000-01-spoken-demo",
            "platform": "douyin",
            "title": "章丘百脉泉口述讲解合成样例",
            "author": "合成作者",
            "source_url": "https://www.douyin.com/video/7000000000000000001",
            "captured_year": 2024,
            "has_valid_narration": True,
            "three_checks": {
                "license": "copyrighted_reference_only",
                "public_status": "not_cleared",
            },
        }
        aerial_row = self._sample_record()
        self._write_manifest([spoken_video_row, aerial_row])

        # Validate synthetic record against schemas/media_manifest.schema.json when jsonschema is available
        schema = json.loads((ROOT / "schemas" / "media_manifest.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["license"]["default"], "copyrighted_reference_only")
        self.assertEqual(schema["properties"]["public_status"]["default"], "not_cleared")
        try:
            import jsonschema  # type: ignore

            validator = getattr(jsonschema, "Draft202012Validator", None)
            if validator is not None:
                validator(schema).validate(aerial_row)
                validator(schema).validate(spoken_video_row)
        except ImportError:
            pass

        # --check must not write any files
        check_report = plr.prepare_aerial_panoramas(self.root, check_only=True)
        self.assertEqual(check_report["aerial_items"], 1)
        self.assertEqual(check_report["aerial_slides"], 6)
        self.assertEqual(check_report["aerial_landmarks"], 8)
        self.assertFalse((self.root / "site" / "local" / "aerial").exists())

        # Full generation writes panoramas.json + 6 uncropped frame copies
        report = plr.prepare_aerial_panoramas(self.root)
        self.assertEqual(report["aerial_items"], 1)
        self.assertEqual(report["aerial_slides"], 6)
        self.assertEqual(report["aerial_files"], 7)

        pano_path = self.root / "site" / "local" / "aerial" / "panoramas.json"
        self.assertTrue(pano_path.is_file())
        payload = json.loads(pano_path.read_text(encoding="utf-8"))
        self.assertTrue(payload["local_only"])
        self.assertEqual(payload["total_items"], 1)
        self.assertEqual(payload["total_slides"], 6)
        self.assertEqual(payload["landmarks"], AERIAL_LANDMARKS)

        item = payload["items"][0]
        self.assertEqual(item["item_id"], AERIAL_ITEM_ID)
        self.assertEqual(item["author"], AERIAL_AUTHOR)
        self.assertEqual(item["origin_url"], AERIAL_URL)
        self.assertEqual(item["source_url"], AERIAL_URL)
        self.assertEqual(item["captured_year"], "unknown")
        self.assertEqual(item["time_label"], "拍摄年份未知")
        self.assertEqual(item["license"], "copyrighted_reference_only")
        self.assertEqual(item["public_status"], "not_cleared")
        self.assertTrue(item["preserve_original_annotations"])
        self.assertEqual(len(item["slides"]), 6)

        # Verify landmark index & original in-image place annotations + byte-exact uncropped images
        for lm in AERIAL_LANDMARKS:
            self.assertIn(lm, payload["landmark_index"])
            self.assertGreaterEqual(len(payload["landmark_index"][lm]), 1)

        all_slide_annotations = []
        for idx, slide in enumerate(item["slides"], start=1):
            fname = f"slide_0{idx}.jpg"
            self.assertEqual(slide["filename"], fname)
            self.assertEqual(slide["author"], AERIAL_AUTHOR)
            self.assertEqual(slide["origin_url"], AERIAL_URL)
            self.assertEqual(slide["captured_year"], "unknown")
            self.assertEqual(slide["license"], "copyrighted_reference_only")
            self.assertEqual(slide["public_status"], "not_cleared")
            self.assertEqual(slide["width"], 480 + idx * 16)
            self.assertEqual(slide["height"], 270 + idx * 9)
            self.assertTrue(slide["original_annotations"])
            all_slide_annotations.extend(slide["original_annotations"])
            copied = self.root / "site" / slide["path"]
            self.assertEqual(copied.read_bytes(), self.slide_bytes[fname])
            if slide["place_id"] is not None:
                self.assertRegex(slide["place_id"], r"^zq-place-[a-z][a-z0-9-]*$")

        for expected_ann in ("山大章丘龙山校区", "小清河章丘港区", "绣江河公园", "明水古城", "大站水库", "万达广场", "唐人中心"):
            self.assertIn(expected_ann, all_slide_annotations)
            self.assertIn(expected_ann, item["original_annotations"])

        # Ensure no private filesystem paths or Drive IDs leaked into panoramas.json
        raw_json = pano_path.read_text(encoding="utf-8")
        self.assertNotIn(str(self.root), raw_json)
        self.assertNotIn("drive_file_id", raw_json)

        # --verify passes on intact export and fails if tampered or stale extra file exists
        plr.prepare_aerial_panoramas(self.root, verify=True)
        stale_file = self.root / "site" / "local" / "aerial" / "images" / "stale.jpg"
        stale_file.write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, "stale"):
            plr.prepare_aerial_panoramas(self.root, verify=True)
        # Re-running prepare cleans up stale extra files automatically
        plr.prepare_aerial_panoramas(self.root)
        self.assertFalse(stale_file.exists())
        plr.prepare_aerial_panoramas(self.root, verify=True)

    def test_copyright_defaults_and_mandatory_constraints_reject_clearance_escalation(self) -> None:
        # 1. Omitted license & public_status default to copyrighted_reference_only / not_cleared
        default_rec = self._sample_record(captured_year=None)
        default_rec.pop("license", None)
        default_rec.pop("public_status", None)
        parsed = plr.normalize_aerial_manifest_record(
            default_rec,
            media_root=self.media_root,
            private_root=self.private_root,
        )
        assert parsed is not None
        item, _ = parsed
        self.assertEqual(item["license"], "copyrighted_reference_only")
        self.assertEqual(item["public_status"], "not_cleared")
        self.assertEqual(item["captured_year"], "unknown")

        # 2. Escalating public_status or license on unverified Douyin media is strictly rejected
        bad_cases = [
            {"public_status": "approved"},
            {"license": "copyrighted_reference_only", "public_status": "approved"},
            {"license": "CC BY 4.0", "public_status": "not_cleared"},
            {"license": "CC BY 4.0", "public_status": "approved"},
            {"three_checks": {"license": "copyrighted_reference_only", "public_status": "approved"}},
            {"license": "copyrighted_reference_only", "three_checks": {"license": "CC0"}},
            {"captured_year": 0},
            {"captured_year": "2026"},
            {"author": "   "},
            {"source_url": "javascript:alert(1)"},
            {"summary": "Leaked Drive file ID 1SuItDWiO56enF9khHX2XhAB-l-z9pli2"},
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad):
                self._write_manifest([self._sample_record(**bad)])
                with self.assertRaises(ValueError):
                    plr.prepare_aerial_panoramas(self.root, check_only=True)

        # 3. Numeric C-table place_id or path traversal in slide filename is rejected
        bad_slide_num = [dict(SYNTHETIC_SLIDE_SPECS[0], place_id="zq-place-008")]
        self._write_manifest([self._sample_record(slides=bad_slide_num)])
        with self.assertRaisesRegex(ValueError, "numeric C-table"):
            plr.prepare_aerial_panoramas(self.root, check_only=True)

        bad_slide_path = [dict(SYNTHETIC_SLIDE_SPECS[0], filename="../slide_01.jpg")]
        self._write_manifest([self._sample_record(slides=bad_slide_path)])
        with self.assertRaisesRegex(ValueError, "unsafe slide filename"):
            plr.prepare_aerial_panoramas(self.root, check_only=True)

    def test_cli_register_aerial_and_full_prepare_reader_integration(self) -> None:
        slides_json = self.media_root / "slides_spec.json"
        slides_json.write_text(json.dumps(SYNTHETIC_SLIDE_SPECS, ensure_ascii=False), encoding="utf-8")

        rc = plr.main(
            [
                "--root",
                str(self.root),
                "--register-aerial",
                "--aerial-only",
                "--item-id",
                AERIAL_ITEM_ID,
                "--title",
                "章丘高空航拍全景组图（6帧）",
                "--author",
                AERIAL_AUTHOR,
                "--source-url",
                AERIAL_URL,
                "--captured-year",
                "unknown",
                "--landmarks",
                ",".join(AERIAL_LANDMARKS),
                "--slides-json",
                str(slides_json),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(plr.main(["--root", str(self.root), "--aerial-only", "--verify"]), 0)

        # Also verify full prepare_reader() produces both site/local/reading/ and site/local/aerial/
        site_data = self.root / "site" / "data"
        site_data.mkdir(parents=True, exist_ok=True)
        (site_data / "catalog.local.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "sources": [
                        {"source_id": "ZQ-S001", "title": "合成志书", "page_count": 20, "public_fulltext": False}
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        card = {
            "entry_id": "s001-synthetic-mingshui",
            "title": "明水治所合成卡片",
            "summary": "合成单书卡片。",
            "body": "明水泉群与绣江河源头。",
            "type": "村镇",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "source_checked",
            "place_names": ["明水"],
            "places": [],
            "citations": [{"source_id": "ZQ-S001", "physical_page": 3}],
        }
        (site_data / "entries.local.json").write_text(
            json.dumps({"schema_version": 1, "entries": [card]}, ensure_ascii=False),
            encoding="utf-8",
        )
        collation_dir = self.private_root / "collation"
        collation_dir.mkdir(parents=True, exist_ok=True)
        (collation_dir / "corpus_collation_checklist.jsonl").write_text("", encoding="utf-8")
        curated_dir = self.private_root / "curated"
        curated_dir.mkdir(parents=True, exist_ok=True)
        curated_entry = {
            "entry_id": "zq-curated-synthetic-mingshui",
            "title": "明水合成专题",
            "summary": "合成专题摘要。",
            "body": "合成正文（ZQ-S001 p.3）。",
            "type": "村镇",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "pending_review",
            "time_label": "1958年",
            "start_year": 1958,
            "end_year": 1958,
            "time_precision": "year",
            "evidence_entry_ids": ["s001-synthetic-mingshui"],
            "collation_ids": [],
            "place_names": ["明水"],
            "canonical_places": ["明水"],
            "places": [],
            "citations": [{"source_id": "ZQ-S001", "physical_page": 3}],
            "uncertainties": [],
        }
        (curated_dir / "canonical_entries.jsonl").write_text(
            json.dumps(curated_entry, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        (self.private_root / "places_gazetteer.jsonl").write_text(
            json.dumps(
                {
                    "place_id": "zq-place-mingshui",
                    "name": "明水",
                    "category": "township",
                    "township": "明水街道",
                    "coordinates": [117.523, 36.716],
                    "crs": "WGS84",
                    "precision": "township_center",
                    "evidence": "合成测试地名依据",
                    "verification_status": "reviewed",
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        photos_dir = self.private_root / "photos"
        photos_dir.mkdir(parents=True, exist_ok=True)
        (photos_dir / "photo_manifest.jsonl").write_text("", encoding="utf-8")

        full_report = plr.prepare_reader(self.root)
        self.assertEqual(full_report["entries"], 1)
        self.assertEqual(full_report["aerial_items"], 1)
        self.assertEqual(full_report["aerial_slides"], 6)
        self.assertTrue((self.root / "site" / "local" / "reading" / "entries.json").is_file())
        self.assertTrue((self.root / "site" / "local" / "aerial" / "panoramas.json").is_file())
        plr.prepare_reader(self.root, verify=True)

    def test_upsert_aerial_preserves_existing_evidence_and_warnings(self) -> None:
        existing = {
            "schema_version": 1,
            "item_id": AERIAL_ITEM_ID,
            "platform": "douyin",
            "title": "旧标题",
            "author": AERIAL_AUTHOR,
            "source_url": AERIAL_URL,
            "dedup_fingerprint": "fp-synthetic-abc123",
            "candidate_entries": ["zq-entry-001", "zq-entry-002"],
            "canonical_places": ["章丘"],
            "transcript_path": "items/sample/transcript.json",
            "three_checks": {
                "source_check": "repost_trace_original_needed",
                "source_flags": ["possible_repost", "watermark_trimmed"],
                "density_check": "needs_visual_check",
                "license": "copyrighted_reference_only",
                "public_status": "not_cleared",
                "evidence_tier": "social_media_reference",
            },
            "created_at": "2026-12-01T10:00:00+08:00",
        }
        self._write_manifest([existing])
        updated = plr.upsert_aerial_manifest_item(
            self.root,
            item_id=AERIAL_ITEM_ID,
            title="章丘高空航拍全景组图（6帧）",
            author=AERIAL_AUTHOR,
            source_url=AERIAL_URL,
            captured_year="unknown",
            platform="douyin",
            landmarks=["明水古城", "万达广场"],
            original_annotations=["明水古城", "万达广场"],
        )
        self.assertEqual(updated["created_at"], "2026-12-01T10:00:00+08:00")
        self.assertEqual(updated["dedup_fingerprint"], "fp-synthetic-abc123")
        self.assertEqual(updated["candidate_entries"], ["zq-entry-001", "zq-entry-002"])
        self.assertEqual(updated["transcript_path"], "items/sample/transcript.json")
        self.assertIn("章丘", updated["canonical_places"])
        self.assertIn("明水", updated["canonical_places"])
        self.assertIn("万达广场", updated["canonical_places"])
        self.assertEqual(updated["three_checks"]["source_check"], "repost_trace_original_needed")
        self.assertEqual(updated["three_checks"]["source_flags"], ["possible_repost", "watermark_trimmed"])
        self.assertEqual(updated["three_checks"]["density_check"], "needs_visual_check")
        self.assertEqual(updated["three_checks"]["license"], "copyrighted_reference_only")
        self.assertEqual(updated["three_checks"]["public_status"], "not_cleared")
        self.assertEqual(updated["media_category"], "aerial_panorama")
        self.assertEqual(updated["slide_count"], 6)

    def test_public_build_repo_boundary_and_rag_server_prevent_leakage(self) -> None:
        # Copy real site template to temp workspace and populate local aerial preview inside site/local/aerial/
        site_copy = self.root / "site"
        shutil.copytree(ROOT / "site", site_copy)
        self._write_manifest([self._sample_record()])
        plr.prepare_aerial_panoramas(self.root)
        self.assertTrue((site_copy / "local" / "aerial" / "panoramas.json").is_file())

        # 1. Public build & archive strictly exclude site/local/aerial/*
        dist_dir = self.root / "dist_public"
        archive_path = self.root / "public.tar.gz"
        receipt = build_public.build_public_site(site_copy, dist_dir, archive=archive_path)
        self.assertFalse(receipt["private_files_included"])
        self.assertFalse(any("local" in name or "aerial" in name or name.endswith(".jpg") for name in receipt["public_files"]))
        with tarfile.open(archive_path) as bundle:
            names = bundle.getnames()
            self.assertFalse(any("local/" in n or "panoramas.json" in n or "slide_0" in n for n in names))

        # 2. Public validation & build reject copyrighted_reference_only or local/aerial asset references
        bad_catalog = {
            "schema_version": 1,
            "sources": [{"source_id": "S1", "title": "合成来源", "page_count": 5, "public_fulltext": False}],
        }
        for bad_asset in (
            {
                "asset_id": "ZQ-IMG-0001",
                "path": f"local/aerial/images/{AERIAL_ITEM_ID}/slide_01.jpg",
                "public_status": "approved",
                "license": "CC BY 4.0",
                "attribution": "测试",
            },
            {
                "asset_id": "ZQ-IMG-0001",
                "path": "assets/photos/ZQ-IMG-0001.webp",
                "public_status": "approved",
                "license": "copyrighted_reference_only",
                "attribution": AERIAL_AUTHOR,
            },
            {
                "asset_id": "ZQ-IMG-0001",
                "path": "assets/photos/ZQ-IMG-0001.webp",
                "public_status": "not_cleared",
                "license": "copyrighted_reference_only",
                "attribution": AERIAL_AUTHOR,
            },
        ):
            bad_entries = {
                "schema_version": 1,
                "entries": [
                    {
                        "entry_id": "pub-leak-attempt",
                        "status": "published",
                        "verification_status": "reviewed",
                        "citations": [{"source_id": "S1", "physical_page": 1}],
                        "assets": [bad_asset],
                    }
                ],
            }
            self.assertTrue(validate_public.validate(bad_catalog, bad_entries, public_only=True))

        # 3. Repo boundary scanner blocks private manifests, local aerial files, binary images, and Drive IDs
        boundary_root = self.root / "boundary_repo"
        forbidden_rel_paths = [
            "data/private/media/media_manifest.jsonl",
            "docs/media_manifest.jsonl",
            "docs/panoramas.json",
            f"site/local/aerial/images/{AERIAL_ITEM_ID}/slide_01.jpg",
            "site/assets/aerial/slide_01.jpg",
            "docs/slide_01.jpg",
            "site/stray.png",
            "docs/leak_drive_id.md",
        ]
        for rel in forbidden_rel_paths:
            target = boundary_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith(".md"):
                target.write_text("Leaked Drive ID: 1SuItDWiO56enF9khHX2XhAB-l-z9pli-\n", encoding="utf-8")
            else:
                target.write_bytes(b"synthetic-private-payload")
        errors = check_repo_boundary.scan_files(boundary_root, forbidden_rel_paths)
        self.assertEqual(len(errors), len(forbidden_rel_paths), errors)

        # Meanwhile, docs referencing the public digest folder slug (without Drive IDs) pass cleanly
        clean_doc = boundary_root / "docs" / "AERIAL_SYNC_EXAMPLE.md"
        clean_doc.write_text(
            f"rclone copy gdrive:AI-Cloud-Hub/datasets/zhangqiu/media/{AERIAL_ITEM_ID} data/private/media/items/{AERIAL_ITEM_ID}\n",
            encoding="utf-8",
        )
        self.assertEqual([], check_repo_boundary.scan_files(boundary_root, ["docs/AERIAL_SYNC_EXAMPLE.md"]))

        # 4. Loopback server serves local aerial assets only to loopback Host headers
        parsed_root = self.root / "parsed_empty"
        parsed_root.mkdir()
        collation_empty = self.root / "empty_collation.jsonl"
        collation_empty.write_text("", encoding="utf-8")
        engine = serve_local_rag.LocalRagEngine(
            site_dir=site_copy,
            parsed_root=parsed_root,
            collation_path=collation_empty,
        )
        server = serve_local_rag.create_server(engine=engine, site_dir=site_copy, host="127.0.0.1", port=0, quiet=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            with urlopen(f"{base_url}/local/aerial/panoramas.json", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                served_json = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(served_json["total_slides"], 6)
            with urlopen(f"{base_url}/local/aerial/images/{AERIAL_ITEM_ID}/slide_01.jpg", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.read(), self.slide_bytes["slide_01.jpg"])

            evil_req = Request(f"{base_url}/local/aerial/panoramas.json", headers={"Host": "evil.example.com"})
            with self.assertRaises(HTTPError) as ctx:
                urlopen(evil_req, timeout=5)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            engine.close()

    def test_frontend_js_syntax_and_photo_viewer_zoom_pan_logic_via_node(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available for JS syntax and viewer unit check")

        for rel_js in ("site/app.js", "site/js/photo-viewer.js", "site/js/reading-room.js"):
            proc = subprocess.run([node, "--check", str(ROOT / rel_js)], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, f"{rel_js} syntax check failed: {proc.stderr}")

        viewer_code = (ROOT / "site" / "js" / "photo-viewer.js").read_text(encoding="utf-8")
        harness = f"""
const listeners = new Map();
function makeEl(id, extra = {{}}) {{
  const classes = new Set();
  const attrs = new Map();
  const el = {{
    id,
    textContent: "",
    disabled: false,
    scrollLeft: 0,
    scrollTop: 0,
    clientWidth: 800,
    clientHeight: 500,
    style: {{
      width: "",
      height: "",
      removeProperty(k) {{ this[k] = ""; }}
    }},
    classList: {{
      add(c) {{ classes.add(c); }},
      remove(c) {{ classes.delete(c); }},
      contains(c) {{ return classes.has(c); }}
    }},
    setAttribute(k, v) {{ attrs.set(k, String(v)); }},
    getAttribute(k) {{ return attrs.get(k); }},
    scrollTo(x, y) {{ this.scrollLeft = x; this.scrollTop = y; }},
    focus() {{}},
    setPointerCapture() {{}},
    addEventListener(type, fn) {{
      const key = id + ":" + type;
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    }},
    emit(type, ev = {{}}) {{
      for (const fn of (listeners.get(id + ":" + type) || [])) fn(ev);
    }},
    getBoundingClientRect() {{
      const w = parseFloat(this.style.width) || 800;
      const h = parseFloat(this.style.height) || 450;
      return {{ left: 0, top: 0, width: w, height: h }};
    }},
    ...extra
  }};
  return el;
}}
const els = {{
  "photo-stage": makeEl("photo-stage"),
  "photo-lightbox-img": makeEl("photo-lightbox-img", {{ complete: true, naturalWidth: 3840, naturalHeight: 2160 }}),
  "photo-fit": makeEl("photo-fit"),
  "photo-zoom-in": makeEl("photo-zoom-in"),
  "photo-zoom-out": makeEl("photo-zoom-out"),
  "photo-zoom-level": makeEl("photo-zoom-level")
}};
globalThis.window = {{ addEventListener() {{}} }};
globalThis.document = {{ getElementById(id) {{ return els[id]; }} }};
{viewer_code}
const v = globalThis.window.ZhangqiuPhotoViewer;
let stepped = 0;
v.init(delta => {{ stepped += delta; }});
if (v.zoomed() || els["photo-zoom-level"].textContent !== "100%") throw new Error("initial state");
els["photo-zoom-in"].emit("click");
if (!v.zoomed() || v.getScale() < 2) throw new Error("zoom in 1 failed");
const s1 = v.getScale();
els["photo-zoom-in"].emit("click");
if (v.getScale() <= s1) throw new Error("zoom in 2 failed");
// Mouse drag panning while zoomed
els["photo-stage"].emit("pointerdown", {{ isPrimary: true, button: 0, clientX: 300, clientY: 200, pointerId: 1, pointerType: "mouse" }});
const beforeLeft = els["photo-stage"].scrollLeft;
els["photo-stage"].emit("pointermove", {{ clientX: 180, clientY: 150, pointerId: 1, pointerType: "mouse" }});
els["photo-stage"].emit("pointerup", {{ clientX: 180, clientY: 150, pointerId: 1, pointerType: "mouse" }});
if (els["photo-stage"].scrollLeft <= beforeLeft) throw new Error("drag pan failed");
// Keyboard arrow pan while zoomed
const left2 = els["photo-stage"].scrollLeft;
els["photo-stage"].emit("keydown", {{ key: "ArrowRight", preventDefault() {{}} }});
if (els["photo-stage"].scrollLeft <= left2) throw new Error("keyboard pan failed");
// Zoom out and reset
els["photo-zoom-out"].emit("click");
if (v.getScale() >= s1 * 1.5) throw new Error("zoom out failed");
v.reset();
if (v.zoomed() || els["photo-zoom-level"].textContent !== "100%") throw new Error("reset failed");
// Swipe when unzoomed switches frame
els["photo-stage"].emit("pointerdown", {{ isPrimary: true, button: 0, clientX: 300, clientY: 200, pointerId: 2, pointerType: "touch" }});
els["photo-stage"].emit("pointerup", {{ clientX: 200, clientY: 205, pointerId: 2, pointerType: "touch" }});
if (stepped !== 1) throw new Error("unzoomed swipe step failed: " + stepped);
console.log("VIEWER_OK");
"""
        harness_path = self.root / "viewer_harness.js"
        harness_path.write_text(harness, encoding="utf-8")
        run_proc = subprocess.run([node, str(harness_path)], capture_output=True, text=True, timeout=10)
        self.assertEqual(run_proc.returncode, 0, run_proc.stderr)
        self.assertIn("VIEWER_OK", run_proc.stdout)

        # Also exercise reading-room.js renderPhotos in both public mode (localMode=false) and localMode=true
        self._write_manifest([self._sample_record()])
        plr.prepare_aerial_panoramas(self.root)
        pano_json_text = (self.root / "site" / "local" / "aerial" / "panoramas.json").read_text(encoding="utf-8")
        room_code = (ROOT / "site" / "js" / "reading-room.js").read_text(encoding="utf-8")
        room_harness = f"""
const PANO_PAYLOAD = {pano_json_text};
function runScenario(localMode) {{
  const dom = new Map();
  let fetchCalls = [];
  let openedLightbox = null;
  function getEl(id) {{
    if (!dom.has(id)) {{
      dom.set(id, {{
        id,
        value: "",
        innerHTML: "",
        textContent: "",
        hidden: true,
        open: false,
        addEventListener() {{}},
        querySelector() {{ return null; }},
        replaceChildren() {{}},
        classList: {{ toggle() {{}}, contains() {{ return false; }} }}
      }});
    }}
    return dom.get(id);
  }}
  globalThis.location = {{ hash: "#photos" }};
  globalThis.localStorage = {{ getItem() {{ return "{{}}"; }}, setItem() {{}} }};
  globalThis.fetch = async (url) => {{
    fetchCalls.push(url);
    return {{ ok: true, json: async () => PANO_PAYLOAD }};
  }};
  globalThis.window = {{
    addEventListener() {{}},
    ZhangqiuLookup: {{ fold: s => String(s ?? "").toLowerCase() }},
    ZhangqiuApp: {{
      localMode,
      state: {{ records: new Map(), essays: [], entries: [], photos: [], view: "photos" }},
      esc: v => String(v ?? ""),
      safeUrl: u => /^https?:\\/\\//.test(u) ? u : null,
      visibleStoryEntries: () => [],
      approvedAssets: () => [],
      isLocalAerialSlide: a => Boolean(
        localMode && a?.is_local_aerial === true &&
        /^local\\/aerial\\/images\\/[\\w-]+\\/[\\w-]+\\.(?:jpg|jpeg|png|webp)$/.test(a.path) &&
        /^[a-f0-9]{{64}}$/.test(a.sha256) &&
        typeof a.author === "string" && a.author.trim() &&
        a.license === "copyrighted_reference_only" && a.public_status === "not_cleared"
      ),
      openPhotoLightbox: (asset, opts) => {{ openedLightbox = {{ asset, opts }}; }},
      updateHash() {{}},
      showToast() {{}}
    }}
  }};
  globalThis.document = {{
    getElementById: getEl,
    addEventListener() {{}}
  }};
  {room_code}
  const room = globalThis.window.ZhangqiuRoom;
  room.prepare();
  return {{ room, getEl, fetchCalls: () => fetchCalls, getOpened: () => openedLightbox }};
}}

(async () => {{
  // 1. Public mode must NOT fetch local/aerial/panoramas.json or show 高空全景
  const pub = runScenario(false);
  await pub.room.renderPhotos(new URLSearchParams("group=高空全景"));
  if (pub.fetchCalls().length !== 0) throw new Error("public mode fetched private aerial manifest");
  if (pub.getEl("photo-groups").innerHTML.includes("高空全景")) throw new Error("public mode exposed 高空全景 tab");
  if (!pub.getEl("photo-landmark-toolbar").hidden) throw new Error("public mode exposed landmark toolbar");
  if (!pub.getEl("photo-aerial-notice").hidden) throw new Error("public mode exposed aerial notice");

  // 2. Local mode (?local=1) loads panoramas.json, filters by landmark, and preserves annotations & metadata
  const loc = runScenario(true);
  await loc.room.renderPhotos(new URLSearchParams("group=高空全景"));
  if (loc.fetchCalls().length !== 1 || loc.fetchCalls()[0] !== "local/aerial/panoramas.json") {{
    throw new Error("local mode did not fetch panoramas.json once");
  }}
  if (!loc.getEl("photo-groups").innerHTML.includes("高空全景")) throw new Error("missing 高空全景 tab in local mode");
  if (loc.getEl("photo-aerial-notice").hidden) throw new Error("missing copyright notice in local mode");
  if (loc.getEl("photo-landmark-toolbar").hidden) throw new Error("missing landmark toolbar in local mode");
  const gridAll = loc.getEl("photo-grid").innerHTML;
  if (!gridAll.includes("🌍我在地球的日子✈️") || !gridAll.includes("https://v.douyin.com/N2H1wI4li5w/") ||
      !gridAll.includes("年份未知（unknown）") || !gridAll.includes("版权受限 · 仅本机参考")) {{
    throw new Error("missing required attribution/link/year/copyright metadata in local aerial cards");
  }}
  for (const lm of ["章丘全域", "山大章丘龙山校区", "小清河章丘港区", "绣江河公园", "明水古城", "大站水库", "万达广场", "唐人中心"]) {{
    if (!loc.getEl("photo-landmarks").innerHTML.includes(lm)) throw new Error("missing landmark chip: " + lm);
  }}
  await loc.room.renderPhotos(new URLSearchParams("group=高空全景&landmark=明水古城"));
  if (loc.getEl("photo-count").textContent !== "1 张影像") {{
    throw new Error("landmark filter 明水古城 expected 1 frame, got: " + loc.getEl("photo-count").textContent);
  }}
  if (!loc.getEl("photo-grid").innerHTML.includes("原图地名标注：绣江河公园、明水古城")) {{
    throw new Error("filtered card missing original annotations");
  }}
  console.log("ROOM_OK");
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
        room_harness_path = self.root / "room_harness.js"
        room_harness_path.write_text(room_harness, encoding="utf-8")
        room_proc = subprocess.run([node, str(room_harness_path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        self.assertEqual(room_proc.returncode, 0, room_proc.stderr)
        self.assertIn("ROOM_OK", room_proc.stdout)

    def test_frontend_local_vs_public_aerial_panorama_viewer_in_browser(self) -> None:
        browser = _chromium()
        if not browser:
            self.skipTest("Chromium/Chrome not available for headless UI verification")

        site_copy = self.root / "site_ui"
        build_public.build_public_site(ROOT / "site", site_copy)
        # Prepare local aerial files inside site_copy/local/aerial/
        shutil.copytree(site_copy, self.root / "site")
        self._write_manifest([self._sample_record()])
        plr.prepare_aerial_panoramas(self.root)
        shutil.copytree(self.root / "site" / "local", site_copy / "local")

        browser_script = """
(async () => {
  const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
  const pause = ms => new Promise(r => setTimeout(r, ms));
  const el = id => document.getElementById(id);
  try {
    const app = window.ZhangqiuApp;
    for (let i = 0; i < 200 && !app?.state?.dataLoaded; i++) await pause(15);
    assert(app.state.dataLoaded, "app failed to load");

    if (!app.localMode) {
      await pause(80);
      assert(!el("photo-groups").textContent.includes("高空全景"), "aerial group leaked in public mode");
      assert(el("photo-landmark-toolbar").hidden, "landmark bar visible in public mode");
      assert(el("photo-aerial-notice").hidden, "aerial notice visible in public mode");
      document.documentElement.dataset.aerialUiCheck = "ok";
      return;
    }

    for (let i = 0; i < 200 && !el("photo-groups").textContent.includes("高空全景"); i++) await pause(15);
    // On 全部 tab, restricted aerial notice and aerial-only landmark bar stay hidden.
    assert(el("photo-aerial-notice").hidden, "aerial notice should stay hidden on 全部 tab");
    assert(el("photo-landmark-toolbar").hidden, "landmark bar should stay hidden on 全部 tab");
    assert(!el("photo-grid").classList.contains("is-aerial-grid"), "全部 tab should keep masonry layout");

    const aerialTab = [...el("photo-groups").querySelectorAll("button")].find(b => b.dataset.group === "高空全景");
    assert(aerialTab && aerialTab.textContent.includes("6"), "expected 6 aerial slides in category tab");
    aerialTab.click();
    await pause(30);
    assert(!el("photo-aerial-notice").hidden, "missing local aerial copyright notice");
    assert(!el("photo-landmark-toolbar").hidden, "missing landmark filter toolbar");
    assert(el("photo-grid").classList.contains("is-aerial-grid"), "高空全景 tab should use row-major grid");
    assert(el("photo-grid").querySelectorAll(".photo-card-aerial").length === 6, "expected 6 aerial cards");

    // Filter by landmark 明水古城 -> should narrow to slide_04 (1 frame)
    const lmBtn = [...el("photo-landmarks").querySelectorAll("button")].find(b => b.dataset.landmark === "明水古城");
    assert(Boolean(lmBtn), "missing 明水古城 landmark chip");
    lmBtn.click();
    await pause(30);
    assert(el("photo-grid").querySelectorAll(".photo-card-aerial").length === 1, "landmark filter 明水古城 count mismatch");
    assert(el("photo-grid").textContent.includes("绣江河公园"), "filtered card missing paired landmark");

    // Reset landmark filter to 全部 and open lightbox on frame 1
    el("photo-landmarks").querySelector('[data-landmark="全部"]').click();
    await pause(30);
    el("photo-grid").querySelector("[data-image='0']").click();
    for (let i = 0; i < 100 && (!el("photo-lightbox").open || !el("photo-lightbox-img").complete); i++) await pause(15);
    assert(el("photo-lightbox").open, "lightbox did not open");
    assert(el("photo-lightbox-attr").textContent.includes("🌍我在地球的日子✈️"), "author attribution missing");
    assert(el("photo-lightbox-origin-link").href === "https://v.douyin.com/N2H1wI4li5w/", "origin link mismatch");
    assert(el("photo-lightbox-year").textContent.includes("unknown"), "unknown year label missing");
    assert(!el("photo-lightbox-copyright-warn").hidden &&
           el("photo-lightbox-copyright-warn").textContent.includes("copyrighted_reference_only"), "copyright warning missing");
    assert(el("photo-lightbox-annotations").textContent.includes("章丘全域"), "original annotations missing");

    // Multi-level zoom in / out / reset
    const viewer = window.ZhangqiuPhotoViewer;
    el("photo-zoom-in").click();
    assert(viewer.zoomed() && viewer.getScale() >= 2, "zoom in failed");
    const firstScale = viewer.getScale();
    el("photo-zoom-in").click();
    assert(viewer.getScale() > firstScale, "second zoom step failed");
    viewer.panBy(40, 25);
    el("photo-zoom-out").click();
    assert(viewer.getScale() < firstScale * 1.5, "zoom out failed");
    el("photo-fit").click();
    assert(!viewer.zoomed() && viewer.getScale() === 1, "zoom reset failed");

    // Frame navigation (next / prev)
    el("photo-lightbox-next").click();
    assert(el("photo-lightbox-title").textContent.includes("山大章丘龙山校区"), "next frame switch failed");
    el("photo-stage-prev").click();
    assert(el("photo-lightbox-title").textContent.includes("章丘全域"), "stage prev switch failed");

    document.documentElement.dataset.aerialUiCheck = "ok";
  } catch (err) {
    document.documentElement.dataset.aerialUiCheck = err.message || String(err);
  }
})();
"""
        page = site_copy / "index.html"
        page.write_text(
            page.read_text(encoding="utf-8").replace("</body>", '<script src="aerial-check.js" defer></script></body>'),
            encoding="utf-8",
        )
        (site_copy / "aerial-check.js").write_text(browser_script, encoding="utf-8")

        requests: list[str] = []

        class QuietHandler(SimpleHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                requests.append(self.path)
                super().do_GET()

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(site_copy)))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for idx, (host, query, expect_local) in enumerate(
                (
                    ("127.0.0.1", "", False),
                    ("public.example.test", "?local=1", False),
                    ("127.0.0.1", "?local=1", True),
                )
            ):
                with self.subTest(host=host, query=query):
                    requests.clear()
                    iso_args, browser_env = _isolated_browser_args_and_env(self.root / f"browser_prof_{idx}")
                    cmd = [
                        browser,
                        "--headless",
                        "--disable-gpu",
                        "--no-first-run",
                        "--no-proxy-server",
                        "--disable-background-networking",
                        "--host-resolver-rules=MAP public.example.test 127.0.0.1",
                        "--window-size=1280,900",
                        "--virtual-time-budget=8000",
                        *iso_args,
                        "--dump-dom",
                    ]
                    if sys.platform.startswith("linux"):
                        cmd.extend(["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"])
                    url = f"http://{host}:{server.server_port}/{query}#photos"
                    proc = subprocess.run(
                        cmd + [url],
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        env=browser_env,
                        timeout=40,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
                    m = re.search(r'data-aerial-ui-check="([^"]+)"', proc.stdout)
                    self.assertEqual("ok", m.group(1) if m else f"UI check did not finish: {proc.stdout[-500:]}")
                    aerial_reqs = [r for r in requests if "/local/aerial/" in r]
                    if expect_local:
                        self.assertIn("/local/aerial/panoramas.json", aerial_reqs)
                    else:
                        self.assertEqual([], aerial_reqs)
                    if sys.platform.startswith("linux"):
                        self.assertTrue(any((self.root / f"browser_prof_{idx}" / "config").iterdir()))
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)

    def test_isolated_browser_args_and_env_isolates_xdg_and_home(self) -> None:
        prof = self.root / "iso_unit_prof"
        extra_args, env = _isolated_browser_args_and_env(prof)
        self.assertIn("--password-store=basic", extra_args)
        self.assertIn("--no-default-browser-check", extra_args)
        self.assertEqual(env["HOME"], str(prof / "home"))
        self.assertEqual(env["XDG_CONFIG_HOME"], str(prof / "config"))
        self.assertEqual(env["XDG_CACHE_HOME"], str(prof / "cache"))
        self.assertEqual(env["XDG_DATA_HOME"], str(prof / "data"))
        self.assertEqual(env["XDG_STATE_HOME"], str(prof / "state"))
        self.assertNotIn("CHROME_CONFIG_HOME", env)
        self.assertNotIn("CHROME_USER_DATA_DIR", env)
        if sys.platform.startswith("linux"):
            self.assertFalse(any(a.startswith("--user-data-dir=") for a in extra_args))
        else:
            self.assertTrue(any(a.startswith("--user-data-dir=") for a in extra_args))

    def test_preview_aerial_manifest_opt_in_only_when_catalog_declares_it(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available for JS harness")
        room_code = (ROOT / "site" / "js" / "reading-room.js").read_text(encoding="utf-8")
        sample_sha = "a" * 64
        preview_payload = {
            "schema_version": 1,
            "preview_reference": True,
            "media_category": "aerial_panorama",
            "notice": "内测参考素材（版权归原作者所有）：如涉版权异议请联系即删。",
            "total_items": 1,
            "total_slides": 1,
            "landmarks": ["明水古城"],
            "items": [
                {
                    "item_id": AERIAL_ITEM_ID,
                    "platform": "douyin",
                    "title": "章丘高空航拍全景组图",
                    "author": AERIAL_AUTHOR,
                    "origin_url": AERIAL_URL,
                    "captured_year": "unknown",
                    "time_label": "拍摄年份未知",
                    "slide_count": 1,
                    "landmarks": ["明水古城"],
                    "slides": [
                        {
                            "slide_id": f"{AERIAL_ITEM_ID}--1",
                            "index": 1,
                            "frame_number": 1,
                            "slide_count": 1,
                            "filename": "slide_01.jpg",
                            "path": f"assets/aerial/{AERIAL_ITEM_ID}/slide_01.jpg",
                            "sha256": sample_sha,
                            "width": 1440,
                            "height": 1920,
                            "title": "明水古城航拍",
                            "author": AERIAL_AUTHOR,
                            "origin_url": AERIAL_URL,
                            "captured_year": "unknown",
                            "time_label": "拍摄年份未知",
                            "landmarks": ["明水古城"],
                            "original_annotations": ["明水古城"],
                        }
                    ],
                }
            ],
        }
        harness = f"""
const PREVIEW_PAYLOAD = {json.dumps(preview_payload, ensure_ascii=False)};
function runScenario(catalog) {{
  const dom = new Map();
  const fetchCalls = [];
  function getEl(id) {{
    if (!dom.has(id)) {{
      dom.set(id, {{
        id,
        value: "",
        innerHTML: "",
        textContent: "",
        hidden: true,
        open: false,
        addEventListener() {{}},
        querySelector() {{ return null; }},
        replaceChildren() {{}},
        classList: {{ toggle() {{}}, contains() {{ return false; }} }}
      }});
    }}
    return dom.get(id);
  }}
  globalThis.location = {{ hash: "#photos" }};
  globalThis.localStorage = {{ getItem() {{ return "{{}}"; }}, setItem() {{}} }};
  globalThis.fetch = async url => {{
    fetchCalls.push(url);
    return {{ ok: true, json: async () => PREVIEW_PAYLOAD }};
  }};
  globalThis.window = {{
    addEventListener() {{}},
    ZhangqiuLookup: {{ fold: s => String(s ?? "").toLowerCase() }},
    ZhangqiuApp: {{
      localMode: false,
      state: {{ catalog, records: new Map(), essays: [], entries: [], photos: [], view: "photos" }},
      esc: v => String(v ?? ""),
      safeUrl: u => /^https?:\\/\\//.test(u) ? u : null,
      visibleStoryEntries: () => [],
      approvedAssets: () => [],
      isLocalAerialSlide: () => false,
      isPreviewAerialSlide: a => Boolean(
        catalog?.preview_aerial_manifest === "data/aerial_preview.json" &&
        a?.is_preview_aerial === true &&
        /^assets\\/aerial\\/[\\w-]+\\/[\\w-]+\\.(?:jpg|jpeg|png|webp)$/.test(a.path) &&
        /^[a-f0-9]{{64}}$/.test(a.sha256) &&
        typeof a.author === "string" && a.author.trim() &&
        /^https?:\\/\\//.test(a.origin_url || "")
      ),
      openPhotoLightbox() {{}},
      updateHash() {{}},
      showToast() {{}}
    }}
  }};
  globalThis.document = {{ getElementById: getEl, addEventListener() {{}} }};
  {room_code}
  const room = globalThis.window.ZhangqiuRoom;
  room.prepare();
  return {{ room, getEl, fetchCalls }};
}}
(async () => {{
  const off = runScenario({{}});
  await off.room.renderPhotos(new URLSearchParams("group=高空全景"));
  if (off.fetchCalls.length !== 0) throw new Error("public mode without opt-in fetched aerial manifest");
  if (off.getEl("photo-groups").innerHTML.includes("高空全景")) throw new Error("public mode without opt-in showed 高空全景");

  const on = runScenario({{ preview_aerial_manifest: "data/aerial_preview.json" }});
  await on.room.renderPhotos(new URLSearchParams(""));
  if (on.fetchCalls.length !== 1 || on.fetchCalls[0] !== "data/aerial_preview.json") {{
    throw new Error("preview mode did not fetch data/aerial_preview.json: " + on.fetchCalls.join(","));
  }}
  if (!on.getEl("photo-aerial-notice").hidden || !on.getEl("photo-landmark-toolbar").hidden) {{
    throw new Error("全部 tab should hide aerial notice and landmark toolbar in preview mode");
  }}
  await on.room.renderPhotos(new URLSearchParams("group=高空全景"));
  if (on.getEl("photo-aerial-notice").hidden || on.getEl("photo-landmark-toolbar").hidden) {{
    throw new Error("高空全景 tab should show preview notice and landmark toolbar");
  }}
  const html = on.getEl("photo-grid").innerHTML;
  if (!html.includes("内测参考 · 版权归原作者") || !html.includes("🌍我在地球的日子✈️") || !html.includes("https://v.douyin.com/N2H1wI4li5w/") || !html.includes("原图地名标注：明水古城")) {{
    throw new Error("preview aerial card missing required credit/annotation metadata");
  }}
  if (html.includes("仅本机参考")) throw new Error("preview card should not show local-only badge");
  console.log("PREVIEW_OPT_IN_OK");
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
        harness_path = self.root / "preview_opt_in_harness.js"
        harness_path.write_text(harness, encoding="utf-8")
        proc = subprocess.run([node, str(harness_path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PREVIEW_OPT_IN_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
