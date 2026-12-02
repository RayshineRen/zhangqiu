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


if __name__ == "__main__":
    unittest.main()
