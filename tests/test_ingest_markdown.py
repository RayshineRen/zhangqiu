"""Unit tests for direct Markdown linebreak normalization and parsed-dir packaging."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import batch_gpu_ingest  # noqa: E402
import ingest_markdown  # noqa: E402
import merge_entry_shards  # noqa: E402


class IngestMarkdownTests(unittest.TestCase):
    def test_unwrap_fixed_width_cjk_and_preserve_paragraphs(self) -> None:
        raw = (
            "# 示例志书\r\n"
            "\r\n"
            "## 泉水\r\n"
            "\r\n"
            "圣井又名圣泉,在明水城西南10公里处的危山北坡。清道光《济南府志》有载。\r\n"
            "昔日有高僧在这里建寺,名叫“圣泉寺”。泉水味甘,烹茶为炊甚佳。这里景色美丽,\r\n"
            "泉池常年不涸。\r\n"
            "四贤泉在危山之巅,王母宫碑东侧。为井形泉池。池口圆形,直径0.4米,深2.\r\n"
            "9米。\r\n"
        )
        norm, stats = ingest_markdown.normalize_markdown_text(raw)
        self.assertNotIn("\r", norm)
        self.assertGreaterEqual(stats["joined_hard_wraps"], 3)
        self.assertIn("清道光《济南府志》有载。昔日有高僧在这里建寺", norm)
        self.assertIn("泉池常年不涸。\n\n四贤泉在危山之巅", norm)
        self.assertIn("深2.9米。", norm)

    def test_preserve_unclosed_brackets_split_years_and_leading_punct(self) -> None:
        raw = (
            "## 批复\n"
            "济南市章丘区人民政府\n"
            "关于《济南市章丘区官庄街道办事处石匣村传\n"
            "统村落保护发展规划》的批复\n"
            "区住建局：\n"
            "1950年12月参加军事干部学校，1951年1月学习，同年7月～196\n"
            "6年9月在公安部任职(今属一、二、\n"
            "三、六、七村)居住\n"
            "。1993、1994年被评为先进。\n"
        )
        norm, _ = ingest_markdown.normalize_markdown_text(raw)
        self.assertIn("关于《济南市章丘区官庄街道办事处石匣村传统村落保护发展规划》的批复", norm)
        self.assertIn("同年7月～1966年9月在公安部任职(今属一、二、三、六、七村)居住。1993、1994年被评为先进。", norm)
        # Official header & addressee remain separated
        self.assertIn("济南市章丘区人民政府\n\n关于《", norm)
        self.assertIn("区住建局：\n\n1950年12月", norm)

    def test_mediawiki_headings_zwsp_and_disambiguation_lines(self) -> None:
        raw = (
            "# 维基百科参考：垛庄镇\r\n"
            "== 行政区划 ==\r\n"
            "垛庄镇可以指：\r\n"
            "垛庄镇 (济南市)，中华人民共和国山东省济南市章丘区下辖的镇\r\n"
            "垛庄镇 (蒙阴县)，中华人民共和国山东省临沂市蒙阴县下辖的镇\r\n"
            "官庄村、\u200b朱家峪村、\u200b石匣村。\r\n"
        )
        norm, stats = ingest_markdown.normalize_markdown_text(raw)
        self.assertEqual(stats["mediawiki_headings_converted"], 1)
        self.assertEqual(stats["zwsp_removed"], 2)
        self.assertIn("## 行政区划", norm)
        self.assertNotIn("\u200b", norm)
        self.assertIn("垛庄镇 (济南市)，中华人民共和国山东省济南市章丘区下辖的镇\n\n垛庄镇 (蒙阴县)", norm)

    def test_preserve_markdown_tables_lists_and_code_fences(self) -> None:
        raw = (
            "## 统计表\n"
            "| 村名 | 批次 |\n"
            "| --- | --- |\n"
            "| 朱家峪 | 第一批 |\n"
            "| 石匣村 | 第五批 |\n"
            "\n"
            "- 条目一\n"
            "- 条目二\n"
            "\n"
            "```text\n"
            "raw line 1\n"
            "raw line 2\n"
            "```\n"
        )
        norm, stats = ingest_markdown.normalize_markdown_text(raw)
        self.assertEqual(stats["table_lines_preserved"], 4)
        self.assertIn("| 村名 | 批次 |\n| --- | --- |\n| 朱家峪 | 第一批 |\n| 石匣村 | 第五批 |", norm)
        self.assertIn("- 条目一\n- 条目二", norm)
        self.assertIn("```text\nraw line 1\nraw line 2\n```", norm)

    def test_package_markdown_volume_passes_audit_and_page_loader(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-md-pkg-") as tmp:
            tmp_path = Path(tmp)
            f1 = tmp_path / "a.md"
            f2 = tmp_path / "b.md"
            f1.write_text("# 篇一\r\n\r\n== 概述 ==\r\n章丘百脉泉水系介绍。\r\n", encoding="utf-8")
            f2.write_text("# 篇二\r\n\r\n== 区划 ==\r\n官庄村、\u200b石匣村。\r\n", encoding="utf-8")
            out_dir = tmp_path / "99-test-md"
            meta = ingest_markdown.package_markdown_volume(
                source_id="ZQ-S099",
                book_slug="99-test-md",
                input_files=[f1, f2],
                output_dir=out_dir,
                one_file_per_page=True,
            )
            self.assertEqual(meta["page_count"], 2)
            self.assertEqual(meta["parsed_pages"], 2)
            self.assertEqual(meta["engine"], "markdown-direct-v1")
            self.assertEqual(meta["broken_image_links"], 0)
            audit = batch_gpu_ingest.audit_local_parsed_dir(out_dir)
            self.assertTrue(audit["ok"], audit)
            pages = merge_entry_shards.load_full_md_pages(out_dir / "full.md")
            self.assertEqual(sorted(pages.keys()), [1, 2])
            self.assertIn("章丘百脉泉水系介绍", pages[1])
            self.assertIn("官庄村、石匣村", pages[2])
            toc = json.loads((out_dir / "toc.json").read_text(encoding="utf-8"))
            self.assertEqual(len(toc), 2)


if __name__ == "__main__":
    unittest.main()
