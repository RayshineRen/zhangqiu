"""Tests for MinerU metadata -> gitignored local site catalog/entries sync."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

SPEC = importlib.util.spec_from_file_location("sync_mineru_to_local", SCRIPTS_DIR / "sync_mineru_to_local.py")
SYNC_MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC_MOD)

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


if __name__ == "__main__":
    unittest.main()
