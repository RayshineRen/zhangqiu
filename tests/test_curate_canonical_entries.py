"""Unit tests for Tier-2 canonical entry discovery, scaffolding, and public compilation."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

SPEC = importlib.util.spec_from_file_location("curate_canonical_entries", SCRIPTS_DIR / "curate_canonical_entries.py")
CURATE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(CURATE)


class CurateCanonicalEntriesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-curate-")
        self.tmpdir = Path(self.tmp.name)
        self.sample_entries = [
            {
                "entry_id": "chengziya-s003-1",
                "title": "城子崖龙山文化遗址发掘概述",
                "summary": "记载1930年城子崖遗址首次科学发掘与蛋壳黑陶出土。",
                "type": "考古遗址",
                "record_type": "historical_record",
                "status": "draft",
                "verification_status": "source_checked",
                "time_label": "1930年",
                "start_year": 1930,
                "end_year": 1931,
                "time_precision": "range",
                "place_names": ["龙山镇城子崖", "龙山"],
                "canonical_places": ["城子崖", "龙山"],
                "places": [],
                "citations": [{"source_id": "ZQ-S003", "physical_page": 18, "printed_page": None, "anchor": "城子崖"}],
                "collation_notes": [{"id": "ZQ-CL-001", "principle": "P1"}],
                "uncertainties": ["城址面积口径需核对1990年发掘报告。"],
            },
            {
                "entry_id": "chengziya-s035-1",
                "title": "城子崖（1934）发掘报告纪要",
                "summary": "记录1934年《城子崖》考古报告对龙山文化城墙与陶器的定名。",
                "type": "考古遗址",
                "record_type": "historical_record",
                "status": "draft",
                "verification_status": "source_checked",
                "time_label": "1934年",
                "start_year": 1934,
                "end_year": 1934,
                "time_precision": "year",
                "place_names": ["城子崖遗址"],
                "canonical_places": ["城子崖"],
                "places": [],
                "citations": [{"source_id": "ZQ-S035", "physical_page": 12, "printed_page": None}],
                "uncertainties": ["原报告旧测图需转WGS84。"],
            },
            {
                "entry_id": "single-book-only-1",
                "title": "单卷孤立条目示例",
                "summary": "仅在单册出现的测试地名。",
                "type": "村镇由来",
                "record_type": "historical_record",
                "status": "draft",
                "verification_status": "source_checked",
                "time_label": "清代",
                "start_year": 1800,
                "end_year": 1850,
                "time_precision": "range",
                "place_names": ["孤立示例村"],
                "canonical_places": ["孤立示例村"],
                "places": [],
                "citations": [{"source_id": "ZQ-S002", "physical_page": 5, "printed_page": None}],
                "uncertainties": ["待考。"],
            },
        ]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_discover_clusters_surfaces_multi_source_places_only(self) -> None:
        clusters = CURATE.discover_clusters(self.sample_entries, min_sources=2, min_entries=2)
        self.assertEqual(1, len(clusters))
        self.assertEqual("城子崖", clusters[0]["cluster"])
        self.assertEqual(2, clusters[0]["source_count"])
        self.assertEqual(["ZQ-CL-001"], clusters[0]["collation_ids"])

    def test_scaffold_builds_valid_tier2_draft_with_evidence_and_wgs84_stubs(self) -> None:
        draft = CURATE.scaffold_canonical_entry(
            "城子崖",
            entries=self.sample_entries,
            entry_id="canonical-chengziya",
        )
        self.assertEqual("canonical-chengziya", draft["entry_id"])
        self.assertEqual("draft", draft["status"])
        self.assertEqual("pending_review", draft["verification_status"])
        self.assertEqual({"chengziya-s003-1", "chengziya-s035-1"}, set(draft["evidence_entry_ids"]))
        self.assertEqual(["ZQ-CL-001"], draft["collation_ids"])
        self.assertEqual(1930, draft["start_year"])
        self.assertEqual(1934, draft["end_year"])
        self.assertNotIn("anchor", draft["citations"][0])
        self.assertTrue(all(p["crs"] == "WGS84" and p["coordinates"] is None for p in draft["places"]))
        self.assertEqual([], CURATE.validate_canonical_record(draft, line_no=1))

    def test_compile_public_excludes_drafts_and_enforces_review_and_wgs84(self) -> None:
        public_catalog = {
            "schema_version": 1,
            "sources": [
                {"source_id": "ZQ-S003", "title": "示例考古图录", "page_count": 200, "public_fulltext": False},
                {"source_id": "ZQ-S035", "title": "示例发掘报告", "page_count": 200, "public_fulltext": False},
            ],
        }
        draft = CURATE.scaffold_canonical_entry(
            "城子崖",
            entries=self.sample_entries,
            entry_id="canonical-chengziya-draft",
        )
        published = CURATE.scaffold_canonical_entry(
            "城子崖",
            entries=self.sample_entries,
            entry_id="canonical-chengziya-pub",
        )
        published["status"] = "published"
        published["verification_status"] = "reviewed"
        published["places"][0]["coordinates"] = [117.358, 36.731]
        published["places"][0]["precision"] = "site_center"
        published["places"][0]["evidence"] = "官方文保范围核验坐标"
        published["places"][0]["verification_status"] = "reviewed"

        curated_path = self.tmpdir / "canonical_entries.jsonl"
        curated_path.write_text(
            json.dumps(draft, ensure_ascii=False) + "\n" + json.dumps(published, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        payload, errors, stats = CURATE.compile_public_entries(
            curated_jsonl=curated_path,
            public_catalog=public_catalog,
        )
        self.assertEqual([], errors)
        self.assertEqual(2, stats["curated_total"])
        self.assertEqual(1, stats["published_compiled"])
        self.assertEqual(1, stats["skipped_non_public"])
        self.assertEqual(["canonical-chengziya-pub"], [e["entry_id"] for e in payload["entries"]])

        # Reject published without reviewed
        bad_unreviewed = dict(published, entry_id="canonical-bad-unrev", verification_status="source_checked")
        bad_path = self.tmpdir / "bad_unrev.jsonl"
        bad_path.write_text(json.dumps(bad_unreviewed, ensure_ascii=False) + "\n", encoding="utf-8")
        _, errs_unrev, _ = CURATE.compile_public_entries(curated_jsonl=bad_path, public_catalog=public_catalog)
        self.assertTrue(any("verification_status='reviewed'" in e for e in errs_unrev), errs_unrev)

        # Reject non-WGS84 coordinates (e.g. GCJ02)
        bad_crs = json.loads(json.dumps(published, ensure_ascii=False))
        bad_crs["entry_id"] = "canonical-bad-crs"
        bad_crs["places"][0]["crs"] = "GCJ02"
        crs_path = self.tmpdir / "bad_crs.jsonl"
        crs_path.write_text(json.dumps(bad_crs, ensure_ascii=False) + "\n", encoding="utf-8")
        _, errs_crs, _ = CURATE.compile_public_entries(curated_jsonl=crs_path, public_catalog=public_catalog)
        self.assertTrue(any("WGS84" in e for e in errs_crs), errs_crs)

        # Missing curated file yields clean empty public entries template
        empty_payload, empty_errors, empty_stats = CURATE.compile_public_entries(
            curated_jsonl=self.tmpdir / "missing.jsonl",
            public_catalog={"schema_version": 1, "sources": []},
        )
        self.assertEqual([], empty_errors)
        self.assertEqual([], empty_payload["entries"])
        self.assertEqual(0, empty_stats["curated_total"])


if __name__ == "__main__":
    unittest.main()
