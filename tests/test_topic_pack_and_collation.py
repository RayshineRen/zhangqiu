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
        self.assertEqual("白云湖", ALIASES.normalize_place_name("白云湖镇"))
        self.assertEqual("芽庄湖", ALIASES.normalize_place_name("芽庄湖"))
        self.assertEqual("芽庄湖", ALIASES.normalize_place_name("浒山泊"))
        self.assertNotEqual(ALIASES.normalize_place_name("芽庄湖"), ALIASES.normalize_place_name("白云湖"))
        self.assertEqual("龙山", ALIASES.normalize_place_name("历城县龙山镇"))

        canon, extra = ALIASES.canonicalize_places(["明水镇", "明水", "浒山泊", "白云湖镇"])
        self.assertEqual(["明水", "芽庄湖", "白云湖"], canon)
        self.assertIn("白云湖街道", extra)
        self.assertIn("芽庄", extra)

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
        # Adapt synthetic sample item 0 to ZQ-S001 page 90 & 芽庄湖 for attachment + topic pack testing
        cl_items[0]["volumes_involved"] = ["ZQ-S001"]
        cl_items[0]["entities"] = ["芽庄湖", "浒山泊"]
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
            "entry_id": "yazhuanghu-hushanpo-1",
            "title": "浒山泊水系与古堤记述",
            "summary": "记载古浒山泊（今芽庄湖）沿岸村落与水产。",
            "body": "合成测试正文：依据示例志书物理第90页整理浒山泊历史记载。",
            "type": "泉水风物",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "source_checked",
            "time_label": "清代",
            "start_year": 1750,
            "end_year": 1850,
            "time_precision": "range",
            "place_names": ["浒山泊"],
            "places": [],
            "citations": [{"source_id": "ZQ-S001", "physical_page": 90, "printed_page": None}],
            "uncertainties": ["水面范围待考。"],
        }
        e2 = {
            "entry_id": "yazhuanghu-modern-2",
            "title": "芽庄湖滞洪区与苇编产业",
            "summary": "记载刁镇芽庄湖现代水利与苇编。",
            "body": "合成测试正文：依据示例地名志物理第35页整理芽庄湖沿革。",
            "type": "村镇由来",
            "record_type": "historical_record",
            "status": "draft",
            "verification_status": "source_checked",
            "time_label": "当代",
            "start_year": 1995,
            "end_year": 2000,
            "time_precision": "range",
            "place_names": ["芽庄湖"],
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
        merged_e1 = next(x for x in payload["entries"] if x["entry_id"] == "yazhuanghu-hushanpo-1")
        self.assertEqual(["芽庄湖"], merged_e1["canonical_places"])
        self.assertEqual("ZQ-CL-EXAMPLE-001", merged_e1["collation_notes"][0]["id"])

        # Querying "芽庄湖" must recall BOTH "浒山泊" and "芽庄湖" cards and include the P1 collation guardrail!
        pack_md, pack_stats = TOPIC_PACK.build_topic_pack_markdown(
            topic="芽庄湖",
            catalog=catalog,
            entries=payload["entries"],
            collation_items=cl_items,
        )
        self.assertEqual(2, pack_stats["cards_included"])
        self.assertEqual(1, pack_stats["collations_included"])
        self.assertIn("浒山泊水系与古堤记述", pack_md)
        self.assertIn("芽庄湖滞洪区与苇编产业", pack_md)
        self.assertIn("ZQ-CL-EXAMPLE-001", pack_md)

    def test_collation_discovery_and_high_signal_filtering(self) -> None:
        col_dir = self.tmpdir / "data" / "private" / "collation"
        col_dir.mkdir(parents=True)
        mirror_dir = self.tmpdir / "data" / "private" / "drive_mirror" / "research"
        mirror_dir.mkdir(parents=True)
        (mirror_dir / "corpus_collation_checklist.jsonl").write_text("", encoding="utf-8")
        (col_dir / "corpus_collation_checklist.merged_34books.jsonl").write_text("", encoding="utf-8")
        (col_dir / "corpus_collation_checklist.merged_52books.jsonl").write_text("", encoding="utf-8")
        # Without canonical file, dynamically picks highest N (52 > 34)
        self.assertEqual(
            col_dir / "corpus_collation_checklist.merged_52books.jsonl",
            MERGE.discover_default_collation_jsonl(self.tmpdir),
        )
        # Canonical unversioned file takes top precedence
        canonical = col_dir / "corpus_collation_checklist.jsonl"
        canonical.write_text("", encoding="utf-8")
        self.assertEqual(canonical, MERGE.discover_default_collation_jsonl(self.tmpdir))

        # Verify noisy macro cross_book_link, index_or_seed_audit, and pagination meta-rules are filtered out
        sample_cl = ROOT / "tests" / "fixtures" / "collation_checklist_sample.jsonl"
        base_items = [
            json.loads(line)
            for line in sample_cl.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # Item 0: variant_conflict (kept)
        # Make a pagination meta-rule (filtered)
        meta_rule = dict(base_items[0])
        meta_rule["id"] = "ZQ-CL-EXAMPLE-099"
        meta_rule["topic"] = "各卷 PDF 物理页码与印刷页码偏移规则"
        # Make a spatial cross_book_link (filtered) vs provenance cross_book_link (kept)
        spatial_link = dict(base_items[2])
        spatial_link["id"] = "ZQ-CL-EXAMPLE-098"
        spatial_link["item_type"] = "cross_book_link"
        spatial_link["dimension"] = "spatial_and_thematic_links"
        prov_link = dict(base_items[2])
        prov_link["id"] = "ZQ-CL-EXAMPLE-097"
        prov_link["item_type"] = "cross_book_link"
        prov_link["dimension"] = "provenance_and_intertextuality"
        # Make an index_or_seed_audit (filtered)
        audit_item = dict(base_items[1])
        audit_item["id"] = "ZQ-CL-EXAMPLE-096"
        audit_item["item_type"] = "index_or_seed_audit"

        cl_file = self.tmpdir / "filtered.jsonl"
        cl_file.write_text(
            "\n".join(
                json.dumps(x, ensure_ascii=False)
                for x in (base_items[0], meta_rule, spatial_link, prov_link, audit_item)
            )
            + "\n",
            encoding="utf-8",
        )
        idx = MERGE.build_collation_index(cl_file)
        kept_ids = {it["id"] for it in idx["items"]}
        self.assertEqual({"ZQ-CL-EXAMPLE-001", "ZQ-CL-EXAMPLE-097"}, kept_ids)

    def test_topic_pack_strips_broken_excerpt_images_and_embeds_resolved_figures(self) -> None:
        parsed_root = self.tmpdir / "parsed"
        book_dir = parsed_root / "02-zhangqiu-xianzhi-1992"
        img_dir = book_dir / "images"
        img_dir.mkdir(parents=True)
        (img_dir / "unrelated.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        (img_dir / "yazhuang_fig.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        filler = "这是一段用于测试超过四百二十字符截断边界的占位史料正文。" * 25
        (book_dir / "full.md").write_text(
            "<!-- page: 90 -->\n"
            "![](images/unrelated.jpg)\n"
            "<details>\n<summary>natural_image</summary>\nnoise\n</details>\n"
            "图1 外地石窟对比图\n\n"
            f"{filler}\n\n"
            "![](images/yazhuang_fig.jpg)\n"
            "<details>\n<summary>natural_image</summary>\nnoise2\n</details>\n"
            "图2 芽庄湖（浒山泊）古堤遗址图\n",
            encoding="utf-8",
        )
        out_dir = self.tmpdir / "topic_packs"
        out_dir.mkdir()
        catalog = {
            "schema_version": 1,
            "sources": [
                {"source_id": "ZQ-S001", "title": "示例县志", "page_count": 200, "public_fulltext": False},
            ],
        }
        entries = [
            {
                "entry_id": "yazhuanghu-test-1",
                "title": "芽庄湖古堤遗址记载",
                "summary": "记载芽庄湖古堤。",
                "type": "泉水风物",
                "record_type": "historical_record",
                "time_label": "清代",
                "start_year": 1800,
                "end_year": 1850,
                "place_names": ["芽庄湖"],
                "canonical_places": ["芽庄湖"],
                "citations": [{"source_id": "ZQ-S001", "physical_page": 90}],
                "uncertainties": ["待考"],
            }
        ]
        pack_md, pack_stats = TOPIC_PACK.build_topic_pack_markdown(
            topic="芽庄湖",
            catalog=catalog,
            entries=entries,
            collation_items=[],
            parsed_root=parsed_root,
            include_excerpts=True,
            output_dir=out_dir,
        )
        self.assertEqual(1, pack_stats["figures_included"])
        self.assertEqual(1, pack_stats["excerpts_included"])
        self.assertNotIn("](images/", pack_md)
        self.assertNotIn("<details>", pack_md)
        self.assertNotIn("unrelated.jpg", pack_md)
        expected_rel = "../parsed/02-zhangqiu-xianzhi-1992/images/yazhuang_fig.jpg"
        self.assertIn(f"({expected_rel})", pack_md)
        self.assertTrue((out_dir / expected_rel).resolve().is_file())


if __name__ == "__main__":
    unittest.main()
