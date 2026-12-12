"""Tests for MinerU metadata -> gitignored local site catalog/entries sync."""
import importlib.util
import json
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

SPEC = importlib.util.spec_from_file_location("sync_mineru_to_local", SCRIPTS_DIR / "sync_mineru_to_local.py")
SYNC_MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC_MOD)

from validate_collation_checklist import CANONICAL_BOOK_SLUGS  # noqa: E402
from validate_public import validate  # noqa: E402


class SyncMineruToLocalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-sync-mineru-")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_local_catalog_and_validate_without_private_fields(self):
        meta_by_slug = {
            "02-zhangqiu-xianzhi-1992": {
                "page_count": 736,
                "cropped_image_count": 42,
                "non_empty_pages": 734,
                "char_count": 1200000,
                "broken_image_links": 0,
                "engine": "mineru-4.2.3",
                "tier": "basic",
            },
            "04-zhangqiu-wenwu-huikao": {
                "page_count": 175,
                "cropped_image_count": 180,
                "non_empty_pages": 175,
                "char_count": 90000,
                "broken_image_links": 0,
                "engine": "mineru-4.2.3",
                "tier": "basic",
            },
        }
        catalog = SYNC_MOD.build_local_catalog(meta_by_slug)
        entries = SYNC_MOD.normalize_entries_payload({
            "schema_version": 1,
            "entries": [
                {
                    "entry_id": "zhangqiu-name-596",
                    "title": "章丘得名",
                    "status": "draft",
                    "verification_status": "source_checked",
                    "start_year": 596,
                    "end_year": 596,
                    "citations": [{"source_id": "ZQ-S001", "physical_page": 90}],
                }
            ],
        })
        self.assertEqual(catalog["batch_status"], "processing")
        self.assertEqual(catalog["total_physical_pages"], 911)
        self.assertEqual([], validate(catalog, entries))

    def test_logical_pages_are_not_counted_as_pdf_and_incomplete_parse_is_not_done(self):
        catalog = SYNC_MOD.build_local_catalog({
            "02-zhangqiu-xianzhi-1992": {"page_count": 12, "parsed_pages": 10},
            "04-zhangqiu-wenwu-huikao": {"page_count": 7, "engine": "markdown-direct-v1"},
        })
        self.assertEqual((12, 7), (catalog["total_physical_pages"], catalog["total_logical_pages"]))
        sources = {s["source_id"]: s for s in catalog["sources"]}
        self.assertEqual("queued", sources["ZQ-S001"]["status"])
        self.assertEqual("logical", sources["ZQ-S003"]["page_kind"])

    def test_broken_links_keeps_status_queued(self):
        catalog = SYNC_MOD.build_local_catalog({
            "02-zhangqiu-xianzhi-1992": {
                "page_count": 736,
                "cropped_image_count": 10,
                "broken_image_links": 2,
            }
        })
        first = next(s for s in catalog["sources"] if s["source_id"] == "ZQ-S001")
        self.assertEqual(first["status"], "queued")

    def test_canonical_slugs_stay_aligned_with_collation_validator(self):
        spec_slugs = {s["source_id"]: s["book_slug"] for s in SYNC_MOD.BOOK_CATALOG_SPECS}
        self.assertEqual(spec_slugs, CANONICAL_BOOK_SLUGS)

    def test_batch_rclone_copy_and_error_isolation(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[1] == "copy":
                dest = Path(cmd[3])
                s1 = dest / "02-zhangqiu-xianzhi-1992"
                s1.mkdir(parents=True, exist_ok=True)
                (s1 / "metadata.json").write_text(
                    json.dumps(
                        {
                            "page_count": 736,
                            "cropped_image_count": 42,
                            "broken_image_links": 0,
                            "source_sha256": "a" * 64,
                            "created_at": "2026-12-01T00:00:00+00:00",
                        }
                    ),
                    encoding="utf-8",
                )
                return mock.Mock(returncode=0, stdout="", stderr="")
            raise AssertionError(f"Unexpected command: {cmd}")

        with mock.patch.object(SYNC_MOD.subprocess, "run", side_effect=fake_run):
            meta_map = SYNC_MOD.fetch_metadata_batch_via_rclone(
                "rclone",
                "gdrive:AI-Cloud-Hub/datasets/zhangqiu/parsed",
            )
        self.assertEqual(len(calls), 1)
        self.assertIn("02-zhangqiu-xianzhi-1992", meta_map)
        catalog = SYNC_MOD.build_local_catalog(meta_map)
        s001 = next(s for s in catalog["sources"] if s["source_id"] == "ZQ-S001")
        self.assertEqual(s001["source_sha256"], "a" * 64)

        with mock.patch.object(
            SYNC_MOD.subprocess,
            "run",
            return_value=mock.Mock(returncode=1, stdout="", stderr="oauth token expired"),
        ):
            with self.assertRaises(RuntimeError):
                SYNC_MOD.fetch_metadata_batch_via_rclone(
                    "rclone",
                    "gdrive:AI-Cloud-Hub/datasets/zhangqiu/parsed",
                )

    def test_main_preserves_existing_non_empty_local_entries_by_default(self):
        parsed_dir = self.root / "parsed" / "02-zhangqiu-xianzhi-1992"
        parsed_dir.mkdir(parents=True)
        (parsed_dir / "metadata.json").write_text(
            json.dumps({"page_count": 736, "cropped_image_count": 10, "broken_image_links": 0}),
            encoding="utf-8",
        )
        site_dir = self.root / "site"
        (site_dir / "data").mkdir(parents=True)
        preserved_payload = {
            "schema_version": 1,
            "note": "merged shards",
            "entries": [
                {
                    "entry_id": "zhangqiu-name-596",
                    "title": "章丘得名",
                    "status": "draft",
                    "verification_status": "source_checked",
                    "citations": [{"source_id": "ZQ-S001", "physical_page": 90}],
                }
            ],
        }
        entries_file = site_dir / "data" / "entries.local.json"
        entries_file.write_text(json.dumps(preserved_payload, ensure_ascii=False), encoding="utf-8")

        rc = SYNC_MOD.main(["--parsed-root", str(self.root / "parsed"), "--site", str(site_dir)])
        self.assertEqual(rc, 0)
        after = json.loads(entries_file.read_text(encoding="utf-8"))
        self.assertEqual(len(after["entries"]), 1)
        self.assertEqual(after["entries"][0]["entry_id"], "zhangqiu-name-596")


if __name__ == "__main__":
    unittest.main()
