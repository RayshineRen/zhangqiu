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
        self.assertEqual(4, draft["span_years"])
        self.assertNotIn("anchor", draft["citations"][0])
        place_ids = [p["place_id"] for p in draft["places"]]
        self.assertIn("zq-place-chengziya", place_ids)
        self.assertIn("zq-place-longshan", place_ids)
        self.assertTrue(
            all(
                p["crs"] == "WGS84"
                and isinstance(p["coordinates"], list)
                and p["precision"] in CURATE.ALLOWED_PRECISIONS
                for p in draft["places"]
            )
        )
        self.assertEqual([], CURATE.validate_canonical_record(draft, line_no=1))

        # Unknown place keeps unpinned stub with precision=None (never "unverified")
        unknown_draft = CURATE.scaffold_canonical_entry(
            "孤立示例村",
            entries=self.sample_entries,
            entry_id="canonical-unknown-village",
        )
        self.assertEqual(1, len(unknown_draft["places"]))
        self.assertIsNone(unknown_draft["places"][0]["coordinates"])
        self.assertIsNone(unknown_draft["places"][0]["precision"])
        self.assertEqual([], CURATE.validate_canonical_record(unknown_draft, line_no=1))

    def test_scaffold_accepts_b_overrides_and_references_are_checked(self):
        point = dict(CURATE.resolve_entry_places(["城子崖"])[0], coordinates=[117.455, 36.78])
        draft = CURATE.scaffold_canonical_entry(
            "城子崖", entries=self.sample_entries, gazetteer={"城子崖": point},
        )
        self.assertIn(point["coordinates"], [p["coordinates"] for p in draft["places"]])
        path = self.tmpdir / "canonical.jsonl"
        for field, bad in (("evidence_entry_ids", ["unknown"]), ("collation_ids", ["ZQ-CL-999"]),
                           ("citations", [{"source_id": "ZQ-S003", "physical_page": 88}])):
            with self.subTest(field=field):
                path.write_bytes((json.dumps(dict(draft, **{field: bad})) + "\r\n").encode("utf-8-sig"))
                _, errors = CURATE.read_canonical_records(path, self.sample_entries, {"ZQ-CL-001": {}})
                self.assertTrue(errors)
                self.assertNotIn("invalid JSON", " ".join(errors))
        draft["places"][0]["place_id"] = "zq-place-014"
        self.assertIn("numeric", " ".join(CURATE.validate_canonical_record(draft, line_no=1)))

    def test_uses_verification_not_resolution_for_image_warning(self):
        item = dict(id="ZQ-CL-123", item_type="variant_conflict", principle="P2", topic="年代",
                    error_classification="variant", resolution_status="open")
        for status in ("model_conclusion_unverified", "text_verified_pending_image", "image_verified"):
            item["verification_status"] = status
            note, = CURATE._project_public_collation_notes([item["id"]], {item["id"]: item})
            self.assertNotIn("id", note)
            self.assertEqual(status != "image_verified", "待核原书影像" in note["warning"])
            local_note, = CURATE._project_public_collation_notes(
                [item["id"]], {item["id"]: item}, include_details=True, include_ids=True
            )
            self.assertEqual("ZQ-CL-123", local_note["id"])
            self.assertEqual("年代", local_note["topic"])

    def test_compile_public_excludes_drafts_and_enforces_review_and_wgs84(self) -> None:
        public_catalog = {
            "schema_version": 1,
            "sources": [
                {"source_id": "ZQ-S003", "title": "示例考古图录", "page_count": 200, "public_fulltext": False},
                {"source_id": "ZQ-S035", "title": "示例发掘报告", "page_count": 200, "public_fulltext": False},
            ],
        }
        collation_items = [
            {
                "id": "ZQ-CL-001",
                "principle": "P1",
                "item_type": "variant_conflict",
                "error_classification": "factual_or_date_error",
                "verification_status": "model_conclusion_unverified",
                "resolution_status": "revisit_on_new_ingest",
                "topic": "城子崖城址年代与面积口径",
                "visible_mark_spec": {
                    "erroneous_reading": "旧说面积",
                    "proposed_reading": "1990年实测面积",
                },
                "source_sha256": "deadbeef" * 8,
            }
        ]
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
        self.assertTrue(any("scaffold" in e for e in CURATE.validate_canonical_record(published, line_no=1)))
        published.update(title="示例文章", summary="仅用于回归测试", body="合成文稿。", uncertainties=[], editor_comment="internal")
        published["citations"][0]["review_notes"] = "internal"
        published["start_year"] = -1
        published["end_year"] = 1
        for pl in published["places"]:
            pl["precision"] = "exact_site"
            pl["evidence"] = "官方文保范围核验坐标"
            pl["verification_status"] = "reviewed"

        curated_path = self.tmpdir / "canonical_entries.jsonl"
        curated_path.write_text(
            json.dumps(draft, ensure_ascii=False) + "\n" + json.dumps(published, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        payload, errors, stats = CURATE.compile_public_entries(
            curated_jsonl=curated_path,
            public_catalog=public_catalog,
            collation_items=collation_items,
            evidence=self.sample_entries,
        )
        self.assertEqual([], errors)
        self.assertEqual(2, stats["curated_total"])
        self.assertEqual(1, stats["published_compiled"])
        self.assertEqual(1, stats["skipped_non_public"])
        self.assertEqual(["canonical-chengziya-pub"], [e["entry_id"] for e in payload["entries"]])
        compiled = payload["entries"][0]
        self.assertNotIn("internal", json.dumps(compiled))
        self.assertNotIn("旧说面积", json.dumps(compiled, ensure_ascii=False))
        self.assertEqual(1, compiled["span_years"])
        self.assertTrue(all("location_note" not in pl for pl in compiled["places"]))
        self.assertEqual(1, len(compiled.get("collation_notes") or []))
        note = compiled["collation_notes"][0]
        self.assertEqual({"principle", "topic", "warning"}, set(note.keys()))
        self.assertNotIn("ZQ-CL-", json.dumps(note, ensure_ascii=False))
        self.assertIn("待核原书影像", note["warning"])

        # Reject published without reviewed
        bad_unreviewed = dict(published, entry_id="canonical-bad-unrev", verification_status="source_checked")
        bad_path = self.tmpdir / "bad_unrev.jsonl"
        bad_path.write_text(json.dumps(bad_unreviewed, ensure_ascii=False) + "\n", encoding="utf-8")
        _, errs_unrev, _ = CURATE.compile_public_entries(curated_jsonl=bad_path, public_catalog=public_catalog)
        self.assertTrue(any("verification_status='reviewed'" in e for e in errs_unrev), errs_unrev)

        # Reject published entry with unreviewed coordinates
        bad_place_rev = json.loads(json.dumps(published, ensure_ascii=False))
        bad_place_rev["entry_id"] = "canonical-bad-place-rev"
        bad_place_rev["places"][0]["verification_status"] = "source_checked"
        bad_place_path = self.tmpdir / "bad_place_rev.jsonl"
        bad_place_path.write_text(json.dumps(bad_place_rev, ensure_ascii=False) + "\n", encoding="utf-8")
        _, errs_place_rev, _ = CURATE.compile_public_entries(curated_jsonl=bad_place_path, public_catalog=public_catalog)
        self.assertTrue(any("verification_status='reviewed'" in e for e in errs_place_rev), errs_place_rev)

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
