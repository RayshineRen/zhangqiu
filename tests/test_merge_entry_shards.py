"""Unit tests for per-book entry shard validation, anchor checking, and merging."""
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

SPEC = importlib.util.spec_from_file_location("merge_entry_shards", SCRIPTS_DIR / "merge_entry_shards.py")
MERGE_MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MERGE_MOD)


class MergeEntryShardsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-shards-")
        self.root = Path(self.tmp.name)
        self.catalog = {
            "schema_version": 1,
            "sources": [
                {
                    "source_id": "ZQ-S001",
                    "title": "示例县志",
                    "page_count": 100,
                    "public_fulltext": False,
                },
                {
                    "source_id": "ZQ-S005",
                    "title": "示例故事集",
                    "page_count": 50,
                    "public_fulltext": False,
                },
            ],
        }
        self.parsed_root = self.root / "parsed"
        s001_dir = self.parsed_root / "02-zhangqiu-xianzhi-1992"
        s001_dir.mkdir(parents=True)
        (s001_dir / "full.md").write_text(
            "# header\n<!-- page: 1 -->\n封面\n<!-- page: 90 -->\n隋开皇十六年改高唐县为章丘县。\n",
            encoding="utf-8",
        )
        s005_dir = self.parsed_root / "05-zhangqiu-minjian-gushi-100"
        s005_dir.mkdir(parents=True)
        (s005_dir / "full.md").write_text(
            "<!-- page: 12 -->\n相传百脉泉边有一段民间传说。\n",
            encoding="utf-8",
        )
        self.shards_dir = self.root / "shards"
        self.shards_dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _sample_entry(self, **overrides):
        base = {
            "entry_id": "sample-zhangqiu-596",
            "title": "示例建置条目",
            "summary": "合成测试摘要：记载设县沿革。",
            "body": "合成测试正文：依据示例志书物理第90页整理，保留待考信息。",
            "type": "建置沿革",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "source_checked",
            "time_label": "隋开皇十六年（596）",
            "start_year": 596,
            "end_year": 596,
            "time_precision": "year",
            "place_names": ["章丘"],
            "places": [],
            "citations": [
                {
                    "source_id": "ZQ-S001",
                    "physical_page": 90,
                    "printed_page": None,
                    "section": "建置",
                    "anchor": "隋开皇十六年",
                }
            ],
            "uncertainties": ["坐标尚未核验。"],
        }
        base.update(overrides)
        return base

    def test_merge_valid_shards_and_strip_anchors(self):
        shard1 = self.shards_dir / "ZQ-S001.entries.jsonl"
        shard1.write_text(json.dumps(self._sample_entry(), ensure_ascii=False) + "\n", encoding="utf-8")

        folklore = self._sample_entry(
            entry_id="sample-baimai-folklore",
            title="示例泉水传说",
            record_type="folklore",
            type="民间传说",
            time_label="年代待考",
            start_year=None,
            end_year=None,
            time_precision="unknown",
            citations=[
                {
                    "source_id": "ZQ-S005",
                    "physical_page": 12,
                    "printed_page": None,
                    "section": "泉水故事",
                    "anchor": "百脉泉边有一段民间传说",
                }
            ],
        )
        shard5 = self.shards_dir / "ZQ-S005.entries.jsonl"
        shard5.write_text(json.dumps(folklore, ensure_ascii=False) + "\n", encoding="utf-8")

        payload, errors, stats = MERGE_MOD.merge_shards(
            catalog=self.catalog,
            shards_dir=self.shards_dir,
            parsed_root=self.parsed_root,
            require_anchors=True,
        )
        self.assertEqual([], errors)
        self.assertEqual(2, stats["total_entries"])
        self.assertNotIn("anchor", payload["entries"][0]["citations"][0])

    def test_reject_wrong_page_anchor_and_duplicate_ids(self):
        bad = self._sample_entry()
        bad["citations"][0]["anchor"] = "不存在的原文片段"
        shard1 = self.shards_dir / "ZQ-S001.entries.jsonl"
        shard1.write_text(
            json.dumps(bad, ensure_ascii=False) + "\n" + json.dumps(bad, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        _, errors, _ = MERGE_MOD.merge_shards(
            catalog=self.catalog,
            shards_dir=self.shards_dir,
            parsed_root=self.parsed_root,
            require_anchors=True,
        )
        self.assertTrue(any("not found on ZQ-S001 physical_page 90" in e for e in errors))
        self.assertTrue(any("duplicate entry_id" in e for e in errors))

    def test_anchor_checks_require_real_pages_even_without_a_cache(self):
        entry = self._sample_entry()
        args = dict(label="card", source_map={s["source_id"]: s for s in self.catalog["sources"]},
                    require_anchors=True)
        self.assertTrue(MERGE_MOD.validate_entry_record(entry, **args))
        self.assertTrue(MERGE_MOD.validate_entry_record(entry, parsed_root=self.root / "empty", **args))
        self.assertEqual([], MERGE_MOD.validate_entry_record(entry, parsed_root=self.parsed_root, **args))
        entry["citations"][0]["anchor"] = "#-"
        self.assertTrue(MERGE_MOD.validate_entry_record(entry, parsed_root=self.parsed_root, **args))
        md = next(self.parsed_root.glob("02-*/full.md"))
        for bad in ("", "not paginated", "<!-- page: 90 -->隋开皇十六年<!-- page: 90 -->隋开皇十六年"):
            md.write_text(bad, encoding="utf-8")
            entry = self._sample_entry()
            self.assertTrue(MERGE_MOD.validate_entry_record(entry, parsed_root=self.parsed_root, **args))

    def test_image_reference_requires_an_existing_asset_and_is_not_a_text_anchor(self):
        entry = self._sample_entry()
        args = dict(label="card", source_map={s["source_id"]: s for s in self.catalog["sources"]},
                    require_anchors=True, parsed_root=self.parsed_root)
        md = next(self.parsed_root.glob("02-*/full.md"))
        md.write_text("<!-- page: 90 -->\n![](images/sample.jpg)", encoding="utf-8")
        entry["citations"][0]["anchor"] = "sample"
        self.assertTrue(MERGE_MOD.validate_entry_record(entry, **args))
        entry["citations"][0]["anchor"] = "images/sample.jpg"
        self.assertTrue(MERGE_MOD.validate_entry_record(entry, **args))
        (md.parent / "images").mkdir()
        (md.parent / "images/sample.jpg").write_bytes(b"synthetic")
        self.assertEqual([], MERGE_MOD.validate_entry_record(entry, **args))
        citation = MERGE_MOD.strip_internal_citation_fields(entry)["citations"][0]
        self.assertEqual("image", citation["anchor_kind"])
        self.assertNotIn("anchor", citation)

    def test_windows_shard_and_manual_coordinate_protection(self):
        path = self.shards_dir / "ZQ-S001.entries.jsonl"
        path.write_bytes((json.dumps(self._sample_entry(), ensure_ascii=False) + "\r\n").encode("utf-8-sig"))
        self.assertEqual(([self._sample_entry()], []), MERGE_MOD.load_shard_jsonl(path))
        with self.assertRaises(FileNotFoundError):
            MERGE_MOD.merge_shards(catalog=self.catalog, gazetteer_path=self.root / "missing.jsonl")

    def test_reject_private_markers(self):
        leaked = self._sample_entry(uncertainties=["来自 z-library 扫描版"])
        shard1 = self.shards_dir / "ZQ-S001.entries.jsonl"
        shard1.write_text(json.dumps(leaked, ensure_ascii=False) + "\n", encoding="utf-8")
        _, errors, _ = MERGE_MOD.merge_shards(
            catalog=self.catalog,
            shards_dir=self.shards_dir,
            parsed_root=self.parsed_root,
            require_anchors=True,
        )
        self.assertTrue(any("forbidden private filename marker" in e for e in errors))

    def test_span_uses_historical_years(self):
        undated = self._sample_entry(start_year=None, end_year=None, span_years=98)
        self.assertNotIn("span_years", MERGE_MOD.enrich_entry_metadata(undated))
        for start, end, span in ((-1, 1, 1), (-2, 1, 2), (-2, -1, 1), (1, 2, 1)):
            with self.subTest(start=start, end=end):
                entry = self._sample_entry(start_year=start, end_year=end)
                self.assertEqual(span, MERGE_MOD.enrich_entry_metadata(entry)["span_years"])

    def test_auto_geocodes_places_preserves_manual_and_normalizes_time_span(self):
        auto_entry = self._sample_entry(
            entry_id="sample-mingshui-range-drift",
            place_names=["章丘", "明水镇"],
            places=[],
            start_year=596,
            end_year=1958,
            time_precision="year",
        )
        manual_place = {
            "place_id": "zq-place-manual-only",
            "name": "手动点位",
            "aliases": ["手动点位"],
            "category": "landmark",
            "township": "明水街道",
            "coordinates": [117.5100, 36.7100],
            "crs": "WGS84",
            "precision": "exact_site",
            "evidence": "人工核定坐标",
            "location_note": "保留既有手动坐标",
            "verification_status": "source_checked",
        }
        manual_entry = self._sample_entry(
            entry_id="sample-manual-place-preserved",
            place_names=["明水"],
            places=[manual_place],
            start_year=596,
            end_year=596,
            time_precision="year",
        )
        override_entry = self._sample_entry(
            entry_id="sample-gazetteer-override",
            place_names=["自定义测试村"],
            places=[],
            start_year=None,
            end_year=None,
            time_precision="unknown",
        )
        shard1 = self.shards_dir / "ZQ-S001.entries.jsonl"
        shard1.write_text(
            "\n".join(
                json.dumps(item, ensure_ascii=False)
                for item in (auto_entry, manual_entry, override_entry)
            )
            + "\n",
            encoding="utf-8",
        )
        gaz_path = self.root / "custom_gaz.jsonl"
        gaz_path.write_text(
            json.dumps(
                {
                    "place_id": "zq-place-custom-village",
                    "name": "自定义测试村",
                    "aliases": ["自定义测试村"],
                    "category": "historic_village",
                    "township": "明水街道",
                    "coordinates": [117.5200, 36.7200],
                    "crs": "WGS84",
                    "precision": "village_center",
                    "evidence": "自定义地名表",
                    "location_note": "覆盖测试",
                    "verification_status": "source_checked",
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        payload, errors, stats = MERGE_MOD.merge_shards(
            catalog=self.catalog,
            shards_dir=self.shards_dir,
            parsed_root=self.parsed_root,
            gazetteer_path=gaz_path,
            require_anchors=True,
        )
        self.assertEqual([], errors)
        by_id = {e["entry_id"]: e for e in payload["entries"]}

        # Auto-geocoded MingShui only (macro 章丘 unpinned) + year->range drift fixed + span_years attached
        e_auto = by_id["sample-mingshui-range-drift"]
        self.assertEqual(["zq-place-mingshui"], [p["place_id"] for p in e_auto["places"]])
        self.assertEqual("range", e_auto["time_precision"])
        self.assertEqual(1362, e_auto["span_years"])

        # Manual place preserved + single-year keeps precision=="year" and span_years==0
        e_manual = by_id["sample-manual-place-preserved"]
        self.assertEqual(["zq-place-manual-only"], [p["place_id"] for p in e_manual["places"]])
        self.assertEqual("year", e_manual["time_precision"])
        self.assertEqual(0, e_manual["span_years"])

        # Gazetteer override resolved + null years omit span_years
        e_override = by_id["sample-gazetteer-override"]
        self.assertEqual(["zq-place-custom-village"], [p["place_id"] for p in e_override["places"]])
        self.assertNotIn("span_years", e_override)

        self.assertEqual(3, stats["entries_with_coordinates"])
        self.assertEqual(3, stats["unique_geocoded_places"])


if __name__ == "__main__":
    unittest.main()
