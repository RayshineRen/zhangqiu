"""Unit tests for entity alias normalization, collation attachment, Markdown rendering, and topic pack assembly."""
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


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


ALIASES = _load_script("entity_aliases")
MERGE = _load_script("merge_entry_shards")
RENDER = _load_script("render_collation_markdown")
TOPIC_PACK = _load_script("build_topic_pack")


class TopicPackAndCollationIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-topic-pack-")
        self.tmpdir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_place_alias_normalization_unifies_historical_variants(self) -> None:
        self.assertEqual("明水", ALIASES.normalize_place_name("明水镇"))
        self.assertEqual("明水", ALIASES.normalize_place_name("明水街道"))
        self.assertEqual("绣惠", ALIASES.normalize_place_name("旧章丘城"))
        self.assertEqual("白云湖", ALIASES.normalize_place_name("芽庄湖"))
        self.assertEqual("龙山", ALIASES.normalize_place_name("历城县龙山镇"))

        canon, extra = ALIASES.canonicalize_places(["明水镇", "明水", "芽庄湖"])
        self.assertEqual(["明水", "白云湖"], canon)
        self.assertIn("白云湖镇", extra)

    def test_collation_markdown_renderer_roundtrips_validator(self) -> None:
        sample_jsonl = ROOT / "tests" / "fixtures" / "collation_checklist_sample.jsonl"
        out_md = self.tmpdir / "RENDERED_CHECKLIST.md"
        rc = RENDER.main([str(sample_jsonl), str(out_md), "--forbid-private-ids"])
        self.assertEqual(0, rc)
        self.assertTrue(out_md.is_file())
        self.assertIn("CHECKLIST_SUMMARY_JSON", out_md.read_text(encoding="utf-8"))

    def test_merge_attaches_collation_notes_and_topic_pack_recalls_aliases(self) -> None:
        sample_cl = ROOT / "tests" / "fixtures" / "collation_checklist_sample.jsonl"
        cl_items = [
            json.loads(line)
            for line in sample_cl.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # Adapt synthetic sample item 0 to ZQ-S001 page 90 & 白云湖 for attachment + topic pack testing
        cl_items[0]["volumes_involved"] = ["ZQ-S001"]
        cl_items[0]["entities"] = ["白云湖", "芽庄湖"]
        cl_items[0]["variants"][0]["citations"][0]["source_id"] = "ZQ-S001"
        cl_items[0]["variants"][0]["citations"][0]["book_slug"] = "02-zhangqiu-xianzhi-1992"
        cl_items[0]["variants"][0]["citations"][0]["physical_pages"] = "90"
        cl_items[0]["visible_mark_spec"]["target_source_id"] = "ZQ-S001"
        cl_items[0]["visible_mark_spec"]["target_locus"] = "p.90"

        cl_path = self.tmpdir / "checklist.jsonl"
        cl_path.write_text(
            "\n".join(json.dumps(it, ensure_ascii=False) for it in cl_items) + "\n",
            encoding="utf-8",
        )

        catalog = {
            "schema_version": 1,
            "sources": [
                {"source_id": "ZQ-S001", "title": "示例县志", "page_count": 200, "public_fulltext": False},
                {"source_id": "ZQ-S002", "title": "示例地名志", "page_count": 200, "public_fulltext": False},
            ],
        }
        shards_dir = self.tmpdir / "shards"
        shards_dir.mkdir()
        e1 = {
            "entry_id": "baiyunhu-yazhuang-1",
            "title": "芽庄湖渔业往事",
            "summary": "记载芽庄湖（今白云湖）沿岸村落与水产。",
            "body": "合成测试正文：依据示例志书物理第90页整理芽庄湖历史记载。",
            "type": "泉水风物",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "source_checked",
            "time_label": "清代",
            "start_year": 1750,
            "end_year": 1850,
            "time_precision": "range",
            "place_names": ["芽庄湖"],
            "places": [],
            "citations": [{"source_id": "ZQ-S001", "physical_page": 90, "printed_page": None}],
            "uncertainties": ["水面范围待考。"],
        }
        e2 = {
            "entry_id": "baiyunhu-modern-2",
            "title": "白云湖镇湿地生态",
            "summary": "记载白云湖镇现代生态治理。",
            "body": "合成测试正文：依据示例地名志物理第35页整理白云湖镇沿革。",
            "type": "村镇由来",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "source_checked",
            "time_label": "当代",
            "start_year": 1995,
            "end_year": 2000,
            "time_precision": "range",
            "place_names": ["白云湖镇"],
            "places": [],
            "citations": [{"source_id": "ZQ-S002", "physical_page": 35, "printed_page": None}],
            "uncertainties": ["面积口径待核。"],
        }
        (shards_dir / "ZQ-S001.entries.jsonl").write_text(json.dumps(e1, ensure_ascii=False) + "\n", encoding="utf-8")
        (shards_dir / "ZQ-S002.entries.jsonl").write_text(json.dumps(e2, ensure_ascii=False) + "\n", encoding="utf-8")

        payload, errors, stats = MERGE.merge_shards(
            catalog=catalog,
            shards_dir=shards_dir,
            collation_jsonl=cl_path,
        )
        self.assertEqual([], errors)
        self.assertEqual(1, stats["entries_with_collation_notes"])
        merged_e1 = next(x for x in payload["entries"] if x["entry_id"] == "baiyunhu-yazhuang-1")
        self.assertEqual(["白云湖"], merged_e1["canonical_places"])
        self.assertEqual("ZQ-CL-EXAMPLE-001", merged_e1["collation_notes"][0]["id"])

        # Querying "白云湖" must recall BOTH "芽庄湖" and "白云湖镇" cards and include the P1 collation guardrail!
        pack_md, pack_stats = TOPIC_PACK.build_topic_pack_markdown(
            topic="白云湖",
            catalog=catalog,
            entries=payload["entries"],
            collation_items=cl_items,
        )
        self.assertEqual(2, pack_stats["cards_included"])
        self.assertEqual(1, pack_stats["collations_included"])
        self.assertIn("芽庄湖渔业往事", pack_md)
        self.assertIn("白云湖镇湿地生态", pack_md)
        self.assertIn("ZQ-CL-EXAMPLE-001", pack_md)


if __name__ == "__main__":
    unittest.main()
