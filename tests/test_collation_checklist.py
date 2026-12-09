"""Unit tests for the corpus collation checklist schema and consistency validator."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "validate_collation_checklist.py"
SCHEMA_PATH = ROOT / "schemas" / "corpus_collation_checklist.schema.json"
SAMPLE_FIXTURE = ROOT / "tests" / "fixtures" / "collation_checklist_sample.jsonl"

SPEC = importlib.util.spec_from_file_location("validate_collation_checklist", SCRIPT_PATH)
VALIDATOR = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(VALIDATOR)


def _render_minimal_markdown(items: list[dict]) -> str:
    stats = VALIDATOR.compute_summary_stats(items)
    summary_comment = "<!-- CHECKLIST_SUMMARY_JSON: " + json.dumps(stats, ensure_ascii=False, sort_keys=True) + " -->"
    total_row = (
        f"| **总计 (`total_items`)** | **{stats['model_attribution'].get('both', 0)}** | "
        f"**{stats['model_attribution'].get('codex_only', 0)}** | "
        f"**{stats['model_attribution'].get('agy_only', 0)}** | "
        f"**{stats['total_items']}** | "
        f"**{stats['codex_total']}** | "
        f"**{stats['agy_total']}** |"
    )
    table_rows = "\n".join(f"| `{it['id']}` | `{it['principle']}` |" for it in items)
    detail_rows = "\n\n".join(f"#### `{it['id']}` {it['topic']}" for it in items)
    return "\n\n".join(
        [
            "# 校勘清单测试渲染",
            summary_comment,
            "Provenance: model_conclusion_unverified; Principles: P1, P2, P3.",
            total_row,
            "| ID | 原则 |\n| --- | --- |\n" + table_rows,
            detail_rows,
        ]
    )


class CollationChecklistValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-collation-test-")
        self.tmpdir = Path(self.tmp.name)
        self.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.sample_items = [
            json.loads(line)
            for line in SAMPLE_FIXTURE.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_public_sample_fixture_passes_strict_public_and_unverified_checks(self) -> None:
        items, errors = VALIDATOR.validate_checklist_files(
            SAMPLE_FIXTURE,
            require_unverified=True,
            forbid_private_ids=True,
        )
        self.assertEqual([], errors)
        self.assertEqual(3, len(items))

    def test_cli_execution_on_sample_fixture(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                str(SAMPLE_FIXTURE),
                "--require-unverified",
                "--forbid-private-ids",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("Validated 3 checklist items", proc.stdout)

    def test_reject_duplicate_ids(self) -> None:
        dup_path = self.tmpdir / "dup.jsonl"
        rows = [self.sample_items[0], copy.deepcopy(self.sample_items[0])]
        dup_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        _, errors = VALIDATOR.validate_checklist_files(dup_path)
        self.assertTrue(any("duplicate checklist item id" in e for e in errors), errors)

    def test_reject_p1_without_visible_mark_or_wrong_disposition(self) -> None:
        bad = copy.deepcopy(self.sample_items[0])
        bad["visible_mark_spec"] = None
        bad["disposition"] = "preserve_variants_with_citations"
        errors = VALIDATOR.validate_record(bad, self.schema, line_no=1)
        self.assertTrue(any("visible_mark_spec" in e for e in errors), errors)
        self.assertTrue(any("disposition" in e for e in errors), errors)

    def test_reject_complementary_link_on_variant_conflict(self) -> None:
        bad = copy.deepcopy(self.sample_items[1])
        bad["error_classification"] = "complementary_link"
        errors = VALIDATOR.validate_record(bad, self.schema, line_no=1)
        self.assertTrue(any("complementary_link" in e for e in errors), errors)

    def test_reject_mismatched_model_attribution(self) -> None:
        bad = copy.deepcopy(self.sample_items[1])
        bad["model_attribution"] = "both"
        errors = VALIDATOR.validate_record(bad, self.schema, line_no=1)
        self.assertTrue(any("model_attribution" in e for e in errors), errors)

    def test_reject_verified_status_when_require_unverified_enabled(self) -> None:
        bad = copy.deepcopy(self.sample_items[1])
        bad["verification_status"] = "image_verified"
        errors = VALIDATOR.validate_record(bad, self.schema, line_no=1, require_unverified=True)
        self.assertTrue(any("model_conclusion_unverified" in e for e in errors), errors)

    def test_reject_private_drive_id_in_public_mode(self) -> None:
        bad = copy.deepcopy(self.sample_items[1])
        bad["source_reports"][0]["drive_file_id"] = "1abcDEFghiJKLmnoPQRstuVWXyz012345"
        errors = VALIDATOR.validate_record(bad, self.schema, line_no=1, forbid_private_ids=True)
        self.assertTrue(any("drive_file_id" in e for e in errors), errors)

    def test_reject_wrong_canonical_book_slug(self) -> None:
        bad = copy.deepcopy(self.sample_items[1])
        bad["volumes_involved"] = ["ZQ-S001", "ZQ-EXAMPLE-03"]
        bad["variants"][0]["citations"][0]["source_id"] = "ZQ-S001"
        bad["variants"][0]["citations"][0]["book_slug"] = "wrong-slug"
        errors = VALIDATOR.validate_record(bad, self.schema, line_no=1)
        self.assertTrue(any("canonical slug" in e for e in errors), errors)

    def test_s020_to_s034_canonical_book_slugs_valid_and_invalid(self) -> None:
        expected = {
            "ZQ-S020": "20-zhangqiu-wenshi-01",
            "ZQ-S021": "21-zhangqiu-wenshi-02",
            "ZQ-S022": "22-zhangqiu-wenshi-03",
            "ZQ-S023": "23-zhangqiu-wenshi-04",
            "ZQ-S024": "24-zhangqiu-wenshi-05-tiejiang",
            "ZQ-S025": "25-zhangqiu-wenshi-06-meikuang",
            "ZQ-S026": "26-zhangqiu-wenshi-07-likaixian",
            "ZQ-S027": "27-zhangqiu-wenshi-08",
            "ZQ-S028": "28-zhangqiu-wenshi-09",
            "ZQ-S029": "29-zhangqiu-wenshi-10-xinshi",
            "ZQ-S030": "30-zhangqiu-wenshi-12-minsu",
            "ZQ-S031": "31-zhangqiu-wenshi-13-laozihao",
            "ZQ-S032": "32-zhangqiu-dangshi-dashiji-1949-1992",
            "ZQ-S033": "33-zhangqiu-weishengzhi",
            "ZQ-S034": "34-xiaer-wenming-xiangzihao",
            "ZQ-S035": "35-chengziya-1934",
            "ZQ-S036": "36-shengdi-zhiguang-chengziya",
            "ZQ-S037": "37-lichu-dongfang-jiaojia",
            "ZQ-S038": "38-jiqing-gaosu-zhangqiu-kaogu",
            "ZQ-S039": "39-haidai-kaogu-05",
            "ZQ-S040": "40-haidai-kaogu-07",
            "ZQ-S041": "41-jinan-kaogu-tuji",
            "ZQ-S042": "42-fengyu-qichangcheng",
            "ZQ-S043": "43-qichangcheng-manhua",
            "ZQ-S044": "44-xiyou-bihua-dashengsi-2019",
            "ZQ-S045": "45-dashengsi-jiulong-guanmu-2021",
            "ZQ-S046": "46-zhangqiu-dangshi-ziliao-01",
            "ZQ-S047": "47-zhangqiu-dangshi-ziliao-02",
            "ZQ-S048": "48-zhangqiu-dangshi-ziliao-04",
            "ZQ-S049": "49-zhangqiu-geming-douzhengshi-1927-1949",
            "ZQ-S050": "50-zhangqiu-zuzhishi-1928-1987",
            "ZQ-S051": "51-zhangqiu-zonghe-guotu-guihua",
            "ZQ-S052": "52-zhangqiu-shiqing-1986-1995",
            "ZQ-S053": "53-gucunluo-li-de-jinan",
            "ZQ-S054": "54-weishan-hanmu-k1-shouji",
            "ZQ-S055": "55-weishan-taoyong-caihui-yanliao",
            "ZQ-S056": "56-luozhuang-hanmu-peizangkeng-qingli",
            "ZQ-S057": "57-dongpingling-handai-tongqi",
            "ZQ-S058": "58-dongpingling-zhuzaoqu-2009-jianbao",
            "ZQ-S059": "59-dongpingling-zhuzaoqu-2012-jianbao",
            "ZQ-S060": "60-dongpingling-yetiequ-2012-keji-kaogu",
            "ZQ-S061": "61-zhangqiu-shizhi-1986-2005",
            "ZQ-S062": "62-zhangqiu-nianjian-2017",
            "ZQ-S063": "63-zhangqiu-dashiji-2006-2013",
            "ZQ-S064": "64-zhangqiu-xingzheng-quhua-2025",
            "ZQ-S065": "65-zhangqiu-tongji-gongbao",
            "ZQ-S066": "66-zhangqiu-zhengfu-gongzuo-baogao",
            "ZQ-S067": "67-xianggongzhuang-zhi-1998",
            "ZQ-S068": "68-jinan-quanshuizhi-zhangqiu",
            "ZQ-S069": "69-shandong-shuili-huanghe-zhi-zhangqiu",
            "ZQ-S070": "70-huanghe-gaoguanzhai-tanqu-hujiaan",
            "ZQ-S071": "71-duozhuang-nanshan-chuantong-cunluo",
            "ZQ-S072": "72-shuangshan-sanjianxi-daxuecheng",
            "ZQ-S073": "73-shixia-cun-guihua-pifu-2025",
            "ZQ-S074": "74-shizikou-cun-guihua-pifu-2025",
            "ZQ-S075": "75-hujiaan-guanqu-zhuanxiangzhai-2020",
            "ZQ-S076": "76-sanjianxi-mingcun-guihua-2025",
            "ZQ-S077": "77-sandefan-spatial-genes-2025",
            "ZQ-S078": "78-shizikou-street-renewal-2023",
            "ZQ-S079": "79-shixia-mountainous-village-2023",
            "ZQ-S080": "80-zhujiayu-zhu-fengyin-2026",
            "ZQ-S081": "81-zhujiayu-xinmeiti-yingxiao-2025",
            "ZQ-S082": "82-luzhong-mountain-villages-2024",
            "ZQ-S083": "83-jinan-tanqu-emotional-mgmt-2023",
            "ZQ-S084": "84-huanghe-floodplain-restoration-2023",
            "ZQ-S085": "85-huanghe-floodplain-iop-2018",
            "ZQ-S086": "86-jinan-heritage-site-selection-2024",
            "ZQ-S087": "87-wikipedia-zhangqiu-townships-ref",
            "ZQ-S088": "88-xiuhui-zhenzhi",
            "ZQ-S089": "89-xiaojingshan-diaocha-1994",
            "ZQ-S090": "90-xihe-fajue-1997-kaogu-2000",
            "ZQ-S091": "91-dongfang-kaogu-01",
            "ZQ-S092": "92-dongfang-kaogu-10",
            "ZQ-S093": "93-shandong-zhangqiu-meitian-dizhi",
            "ZQ-S094": "94-guangxu-zhangqiu-xiangtuzhi-1907",
            "ZQ-S095": "95-wanli-zhangqiu-xianzhi-1596",
            "ZQ-S096": "96-kangxi-zhangqiu-xianzhi-1691",
            "ZQ-S097": "97-qianlong-zhangqiu-xianzhi-1756",
            "ZQ-S098": "98-daoguang-zhangqiu-xianzhi-1833",
            "ZQ-S099": "99-pnas-2025-houli-adzuki-bean",
            "ZQ-S100": "100-natcommun-2025-shandong-geneflow",
            "ZQ-S101": "101-plos-one-2015-houli-rice-climate",
            "ZQ-S102": "102-plos-one-2019-isotope-subsistence",
            "ZQ-S103": "103-ucl-2024-loess-millets-boar",
            "ZQ-S104": "104-haidai-wheat-maan-2019",
            "ZQ-S105": "105-shandong-skulls-maan-2019",
            "ZQ-S106": "106-kangxi-jinan-fuzhi-1692-v1",
            "ZQ-S107": "107-dongyaozhuang-yuan-mural-2012",
            "ZQ-S108": "108-luozhuang-hanmu-nopss-2021",
            "ZQ-S109": "109-likaixian-quanji-shang",
            "ZQ-S110": "110-likaixian-quanji-xia",
        }
        for sid, slug in expected.items():
            self.assertEqual(slug, VALIDATOR.CANONICAL_BOOK_SLUGS.get(sid))
            good = copy.deepcopy(self.sample_items[1])
            good["volumes_involved"] = [sid, "ZQ-EXAMPLE-03"]
            good["variants"][0]["citations"][0]["source_id"] = sid
            good["variants"][0]["citations"][0]["book_slug"] = slug
            self.assertEqual([], VALIDATOR.validate_record(good, self.schema, line_no=1), sid)

            bad = copy.deepcopy(good)
            bad["variants"][0]["citations"][0]["book_slug"] = f"{slug}-wrong"
            errors = VALIDATOR.validate_record(bad, self.schema, line_no=1)
            self.assertTrue(any("canonical slug" in e for e in errors), (sid, errors))

    def test_markdown_companion_validation_catches_count_and_id_drift(self) -> None:
        jsonl_path = self.tmpdir / "ok.jsonl"
        md_path = self.tmpdir / "ok.md"
        jsonl_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in self.sample_items) + "\n",
            encoding="utf-8",
        )
        md_path.write_text(_render_minimal_markdown(self.sample_items), encoding="utf-8")
        _, errors = VALIDATOR.validate_checklist_files(jsonl_path, markdown_path=md_path)
        self.assertEqual([], errors)

        drifted_md = _render_minimal_markdown(self.sample_items[:-1])
        md_path.write_text(drifted_md, encoding="utf-8")
        _, drift_errors = VALIDATOR.validate_checklist_files(jsonl_path, markdown_path=md_path)
        self.assertTrue(any("summary JSON mismatch" in e for e in drift_errors), drift_errors)
        self.assertTrue(any("overview table IDs mismatch" in e for e in drift_errors), drift_errors)

    def test_forbid_private_ids_allows_canonical_1x_book_slugs(self) -> None:
        rec = copy.deepcopy(self.sample_items[1])
        rec["volumes_involved"] = ["ZQ-S010", "ZQ-EXAMPLE-03"]
        rec["variants"][0]["citations"][0]["source_id"] = "ZQ-S010"
        rec["variants"][0]["citations"][0]["book_slug"] = "10-zhangqiu-wenshi-jicui-xia"
        self.assertEqual(
            [],
            VALIDATOR.validate_record(rec, self.schema, line_no=1, forbid_private_ids=True),
        )

    def test_future_proof_4digit_id_new_models_human_and_namespace_tags(self) -> None:
        rec = copy.deepcopy(self.sample_items[1])
        rec["id"] = "ZQ-CL-1001"
        rec["resolution_status"] = "revisit_on_new_ingest"
        rec["revisit_tags"] = ["pdf_page_image_check", "batch:s044_s050", "topic:qichangcheng", "vol:zq-s044"]
        rec["source_reports"][0]["agent"] = "agy"
        rec["source_reports"][0]["model"] = "gemini-4-carbon-high"
        rec["model_attribution"] = "agy_only"
        jsonl_path = self.tmpdir / "future.jsonl"
        md_path = self.tmpdir / "future.md"
        jsonl_path.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
        md_path.write_text(_render_minimal_markdown([rec]), encoding="utf-8")
        _, errors = VALIDATOR.validate_checklist_files(jsonl_path, markdown_path=md_path)
        self.assertEqual([], errors)

        # human_only and multi_source
        human_only = copy.deepcopy(rec)
        human_only["id"] = "ZQ-CL-1002"
        human_only["model_attribution"] = "human_only"
        human_only["source_reports"] = [
            {
                "agent": "human",
                "model": "human-editor",
                "report_name": "20261202-human-review.md",
                "report_item_ids": ["H1"],
                "evidence_basis": "parsed_full_md_and_digests",
                "priority_hint": "P1",
                "claim_note": "人工核对纸本原书扫描页后补充复核结论。",
            }
        ]
        self.assertEqual([], VALIDATOR.validate_record(human_only, self.schema, line_no=1))

        multi = copy.deepcopy(rec)
        multi["id"] = "ZQ-CL-1003"
        multi["model_attribution"] = "multi_source"
        multi["source_reports"].append(human_only["source_reports"][0])
        jsonl_multi = self.tmpdir / "multi.jsonl"
        jsonl_multi.write_text(json.dumps(multi, ensure_ascii=False) + "\n", encoding="utf-8")
        _, multi_errors = VALIDATOR.validate_checklist_files(jsonl_multi)
        self.assertEqual([], multi_errors)

        # Reject mismatched model prefix or invalid revisit tag
        bad_model = copy.deepcopy(rec)
        bad_model["source_reports"][0]["model"] = "gpt-6.2-astra"
        bad_errs = VALIDATOR.validate_record(bad_model, self.schema, line_no=1)
        self.assertTrue(any("must start with" in e for e in bad_errs), bad_errs)

        bad_tag = copy.deepcopy(rec)
        bad_tag["revisit_tags"] = ["unregistered_random_tag"]
        tag_errs = VALIDATOR.validate_record(bad_tag, self.schema, line_no=1)
        self.assertTrue(any("fails pattern" in e for e in tag_errs), tag_errs)


if __name__ == "__main__":
    unittest.main()
