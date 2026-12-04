"""Unit tests for scripts/batch_gpu_ingest.py."""
from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "batch_gpu_ingest.py"
SPEC = importlib.util.spec_from_file_location("batch_gpu_ingest", SCRIPT_PATH)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MOD)


class BatchGpuIngestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-batch-ingest-")
        self.tmpdir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_parsed_book(
        self,
        slug: str,
        *,
        page_count: int = 10,
        parsed_pages: int = 10,
        image_count: int = 2,
        actual_images: int = 2,
        broken_md_link: bool = False,
    ) -> Path:
        book_dir = self.tmpdir / slug
        img_dir = book_dir / "images"
        img_dir.mkdir(parents=True)
        for idx in range(actual_images):
            (img_dir / f"fig_{idx}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        (book_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "page_count": page_count,
                    "parsed_pages": parsed_pages,
                    "image_count": image_count,
                    "broken_image_links": 0,
                }
            ),
            encoding="utf-8",
        )
        lines = ["<!-- page: 1 -->", "正文测试", "![](images/fig_0.jpg)"]
        if broken_md_link:
            lines.append("![](images/missing_fig.jpg)")
        (book_dir / "full.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return book_dir

    def test_audit_local_parsed_dir_pass_and_failure_modes(self) -> None:
        good_dir = self._make_parsed_book("01-good-book")
        good = MOD.audit_local_parsed_dir(good_dir)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["local_images"], 2)
        self.assertEqual(good["md_image_refs"], 1)
        self.assertEqual(good["broken_links"], [])

        mismatch_dir = self._make_parsed_book("02-mismatch", image_count=3, actual_images=2)
        mismatch = MOD.audit_local_parsed_dir(mismatch_dir)
        self.assertFalse(mismatch["ok"])
        self.assertTrue(any("image count mismatch" in msg for msg in mismatch["issues"]))

        broken_dir = self._make_parsed_book("03-broken", broken_md_link=True)
        broken = MOD.audit_local_parsed_dir(broken_dir)
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["broken_links"], ["images/missing_fig.jpg"])

    def test_resolve_target_books_filters_and_rejects_unknown(self) -> None:
        subset = MOD.resolve_target_books(["ZQ-S046", "ZQ-S053"])
        self.assertEqual([s["source_id"] for s in subset], ["ZQ-S046", "ZQ-S053"])
        with self.assertRaises(ValueError):
            MOD.resolve_target_books(["ZQ-S999"])

    def test_build_remote_dispatcher_script_is_valid_lf_python(self) -> None:
        src = MOD.build_remote_dispatcher_script(
            books=[("ZQ-S046", "46-zhangqiu-dangshi-ziliao-01"), ("ZQ-S053", "53-gucunluo-li-de-jinan")],
            gpus=[0, 1, 2, 3],
            remote_incoming="/remote/incoming",
            remote_output="/remote/output",
            parser_bin="/remote/run-pdf-tool.sh",
            tier="advanced",
            ocr_mode="ocr",
            poll_seconds=10,
        )
        self.assertNotIn("\r\n", src)
        tree = ast.parse(src)
        self.assertIsNotNone(tree)
        self.assertIn("ZQ-S046", src)
        self.assertIn("GPUS = [0, 1, 2, 3]", src)

    def test_cli_help_and_parse_remote_dry_run(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "parse-remote",
                "--source-ids",
                "ZQ-S046",
                "--gpus",
                "0,1",
                "--dry-run",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("46-zhangqiu-dangshi-ziliao-01", proc.stdout)
        self.assertIn("GPUS = [0, 1]", proc.stdout)


if __name__ == "__main__":
    unittest.main()
