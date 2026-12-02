"""Real CLI tests for completion gates, evidence mapping and retry behaviour."""
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import fitz

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ingest_pdf.py"
SPEC = importlib.util.spec_from_file_location("ingest_pdf_under_test", SCRIPT)
INGEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INGEST)


class IngestPDFTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="zq-ingest-test-")
        self.root = Path(self.temporary.name)
        self.pdf = self.root / "source.pdf"
        self.output = self.root / "output"

    def tearDown(self):
        self.temporary.cleanup()

    def native_pdf(self, extra=""):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((50, 80), "A local history source needs stable physical page citations. " + extra)
            document.new_page()
            document.save(self.pdf)

    def scanned_pdf(self, pages=1):
        with fitz.open() as source:
            page = source.new_page(width=300, height=400)
            page.insert_text((25, 80), "Local history source with scanned text", fontsize=14)
            scan = page.get_pixmap(dpi=300).tobytes("png")
        with fitz.open() as document:
            for _ in range(pages):
                page = document.new_page(width=300, height=400)
                page.insert_image(page.rect, stream=scan)
            document.save(self.pdf)

    def fake_ocr(self):
        script_body = """#!/usr/bin/env python3
import pathlib,sys
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if '--list-langs' in sys.argv:
    print('List of available languages (2):\\nchi_sim\\neng')
elif '--version' in sys.argv:
    print('test-tesseract 1.0')
elif pathlib.Path(__file__).with_name('fail.flag').exists():
    print('deliberate OCR failure',file=sys.stderr)
    sys.exit(7)
elif pathlib.Path(__file__).with_name('invalid-tsv.flag').exists():
    print('Ordinary text is not a valid TSV renderer response')
else:
    print('level\\tpage_num\\tblock_num\\tpar_num\\tline_num\\tword_num\\tleft\\ttop\\twidth\\theight\\tconf\\ttext')
    print('5\\t1\\t1\\t1\\t1\\t1\\t0\\t0\\t20\\t20\\t91.5\\t章丘')
    print('5\\t1\\t1\\t1\\t1\\t2\\t25\\t0\\t20\\t20\\t92\\t历史')
"""
        if os.name == "nt":
            py_script = self.root / "fake-tesseract.py"
            py_script.write_text(script_body, encoding="utf-8")
            wrapper = self.root / "fake-tesseract.cmd"
            wrapper.write_text(
                f'@echo off\r\nset PYTHONIOENCODING=utf-8\r\n"{sys.executable}" "%~dp0fake-tesseract.py" %*\r\n',
                encoding="utf-8",
            )
            return wrapper
        executable = self.root / "fake-tesseract"
        executable.write_text(script_body, encoding="utf-8")
        executable.chmod(0o755)
        return executable

    def run_ingest(self, *options):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.pdf), "--source-id", "TEST-001",
                               "--output", str(self.output), "--workers", "1", *map(str, options)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def manifest(self):
        return json.loads((self.output / "manifest.json").read_text("utf-8"))

    def pages(self):
        return [json.loads(line) for line in (self.output / "pages.jsonl").read_text("utf-8").splitlines()]

    def test_native_text_and_blank_page_complete_without_ocr(self):
        self.native_pdf()
        result = self.run_ingest("--tesseract", "missing-tesseract-test")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "done")
        self.assertEqual(manifest["verification_status"], "pending_review")
        self.assertEqual(manifest["page_count"], 2)
        for optional_policy in ("force_ocr_pages", "native_needs_review", "preserve_native_text"):
            self.assertNotIn(optional_policy, manifest["configuration"])
        pages = self.pages()
        self.assertEqual([page["physical_page"] for page in pages], [1, 2])
        self.assertTrue(all(page["printed_page"] is None for page in pages))
        self.assertEqual(pages[0]["method"], "native_text")
        self.assertEqual(pages[1]["status"], "blank")
        self.assertIn("PDF PAGE 0001", (self.output / "text.txt").read_text("utf-8"))

    def test_missing_ocr_never_marks_scanned_pages_done(self):
        self.scanned_pdf(pages=2)
        result = self.run_ingest("--tesseract", "missing-tesseract-test")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "needs_ocr")
        self.assertFalse(manifest["parsing_complete"])
        self.assertEqual(manifest["page_status_counts"]["needs_ocr"], 2)
        self.assertEqual(manifest["unique_image_count"], 1)
        self.assertEqual(manifest["image_occurrence_count"], 2)
        with zipfile.ZipFile(self.output / "images.zip") as archive:
            index = json.loads(archive.read("image_index.json"))
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(index["assets"]), 1)
            self.assertEqual(len(index["pages"]), 2)
            self.assertEqual(index["pages"][0]["images"][0]["role"], "page_scan")
            self.assertEqual(index["pages"][0]["images"][0]["asset_id"],
                             index["pages"][1]["images"][0]["asset_id"])

    def test_failed_ocr_retries_then_completed_pages_resume(self):
        self.scanned_pdf()
        executable = self.fake_ocr()
        failure = self.root / "fail.flag"
        failure.touch()
        first = self.run_ingest("--tesseract", executable)
        self.assertEqual(first.returncode, 2, first.stdout + first.stderr)
        self.assertEqual(self.manifest()["status"], "failed")
        self.assertIn("deliberate OCR failure", self.pages()[0]["error"])
        failure.unlink()
        second = self.run_ingest("--tesseract", executable)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(self.pages()[0]["text"], "章丘历史")
        self.assertEqual(self.manifest()["reused_page_count"], 0)
        self.assertAlmostEqual(self.pages()[0]["ocr_mean_confidence"], 91.75)
        # If resumed pages were incorrectly re-OCRed, this third run would fail.
        failure.touch()
        third = self.run_ingest("--tesseract", executable)
        self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
        self.assertEqual(self.manifest()["reused_page_count"], 1)

    def test_changed_source_cannot_overwrite_existing_evidence(self):
        self.native_pdf()
        first = self.run_ingest("--tesseract", "missing-tesseract-test")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        previous_manifest = (self.output / "manifest.json").read_bytes()
        self.pdf.unlink()
        self.native_pdf("Changed source content")
        second = self.run_ingest("--tesseract", "missing-tesseract-test")
        self.assertEqual(second.returncode, 1)
        self.assertIn("changed PDF", second.stdout)
        self.assertEqual((self.output / "manifest.json").read_bytes(), previous_manifest)

    def test_changed_ocr_configuration_does_not_reuse_old_text(self):
        self.scanned_pdf()
        executable = self.fake_ocr()
        first = self.run_ingest("--tesseract", executable, "--dpi", "180")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        (self.root / "fail.flag").touch()
        second = self.run_ingest("--tesseract", executable, "--dpi", "220")
        self.assertEqual(second.returncode, 2, second.stdout + second.stderr)
        self.assertEqual(self.manifest()["reused_page_count"], 0)
        self.assertEqual(self.manifest()["status"], "failed")

    def test_invalid_ocr_format_cannot_be_misclassified_as_empty_page(self):
        self.scanned_pdf()
        executable = self.fake_ocr()
        (self.root / "invalid-tsv.flag").touch()
        result = self.run_ingest("--tesseract", executable)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(self.manifest()["status"], "failed")
        self.assertIn("TSV structure", self.pages()[0]["error"])

    def test_force_ocr_replaces_existing_text_but_preserves_empty_page(self):
        self.native_pdf()
        result = self.run_ingest("--tesseract", self.fake_ocr(), "--force-ocr")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.pages()[0]["method"], "tesseract_ocr")
        self.assertEqual(self.pages()[0]["text"], "章丘历史")
        self.assertEqual(self.pages()[1]["status"], "blank")

    def test_selected_pages_ocr_retry_and_unverified_native_audit(self):
        originals = []
        with fitz.open() as document:
            for number in range(1, 4):
                page = document.new_page()
                original = f"Existing source page {number}: this original text layer remains available for audit."
                originals.append(original)
                page.insert_text((50, 80), original)
            document.save(self.pdf)
        executable = self.fake_ocr()
        failure = self.root / "fail.flag"
        failure.touch()
        options = ("--tesseract", executable, "--force-ocr-pages", "2-3",
                   "--native-needs-review", "--preserve-native-text")
        first = self.run_ingest(*options)
        self.assertEqual(first.returncode, 2, first.stdout + first.stderr)
        self.assertEqual(self.manifest()["status"], "failed")
        pages = self.pages()
        self.assertEqual(pages[0]["method"], "native_text")
        self.assertEqual(pages[0]["status"], "needs_review")
        self.assertIn("existing_text_layer_unverified", pages[0]["warnings"])
        self.assertEqual([page["status"] for page in pages[1:]], ["failed", "failed"])
        self.assertEqual([page["native_text"] for page in pages], originals)
        failure.unlink()
        second = self.run_ingest(*options)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(self.manifest()["configuration"]["force_ocr_pages"], [2, 3])
        self.assertEqual(self.manifest()["reused_page_count"], 1)
        pages = self.pages()
        self.assertEqual(pages[0]["text"], originals[0])
        self.assertEqual([page["text"] for page in pages[1:]], ["章丘历史", "章丘历史"])
        self.assertEqual([page["native_text"] for page in pages], originals)
        self.assertTrue(all(page["verification_status"] == "pending_review" for page in pages))

    def test_out_of_bounds_selected_page_fails_before_completion(self):
        self.native_pdf()
        result = self.run_ingest("--force-ocr-pages", "1,3")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("outside 1..2", result.stdout)
        self.assertFalse((self.output / "manifest.json").exists())

    def test_double_columns_preserve_every_line_and_separate_reading_order(self):
        def line(x0, y0, x1, text):
            return [[[x0, y0], [x1, y0], [x1, y0 + 15], [x0, y0 + 15]], text, .95]
        raw = [line(100, 20, 900, "跨栏标题")]
        for index in range(10):
            # One left-column line protrudes across the centre: it must not split the columns.
            raw += [line(100, 100 + index * 20, 510 if index == 5 else 450, f"左栏{index}"),
                    line(550, 100 + index * 20, 900, f"右栏{index}")]
        raw += [line(100, 400, 900, "跨栏附记")]
        text, confidence, lines, layout, warnings = INGEST.arrange_ocr_lines(raw, 80)
        self.assertEqual(layout["type"], "two_columns_heuristic")
        self.assertEqual(len(set(layout["reading_order"])), len(raw))
        self.assertEqual(len(layout["reading_order"]), len(raw))
        self.assertEqual(text.splitlines(), ["跨栏标题"] + [f"左栏{i}" for i in range(10)] +
                         [f"右栏{i}" for i in range(10)] + ["跨栏附记"])
        self.assertEqual([line["line_id"] for line in lines], list(range(len(raw))))
        self.assertIn("two_column_reading_order_needs_review", warnings)

    def test_directory_lock_blocks_concurrent_access(self):
        lock_file = self.output / ".ingest.lock"
        with INGEST.directory_lock(lock_file):
            with self.assertRaises(BlockingIOError):
                with INGEST.directory_lock(lock_file):
                    pass


if __name__ == "__main__":
    unittest.main()
