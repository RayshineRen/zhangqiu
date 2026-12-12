"""Private, citation-scoped single-page previews. All PDF fixtures are temporary."""
from __future__ import annotations

import hashlib
from http.client import HTTPConnection
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from local_page_images import LocalPageImages, MAX_SIDE, create_index, _part_path
from serve_local_rag import LocalRagEngine, create_server


class PathTests(unittest.TestCase):
    def test_only_direct_registered_pdf_child_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for raw in ("../scan.pdf", "sub/scan.pdf", "other.txt", r"D:\scan.pdf", ".", None):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    _part_path(root, raw)


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("PIL", "pypdfium2", "fitz")),
                     "PDF preview tests use the optional PDFium and Pillow packages, plus PyMuPDF")
class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site = self.root / "site"
        self.archive = self.root / "originals"
        self.parsed = self.root / "parsed"
        self.index_path = self.root / "data/private/pdf_sources.json"
        for folder in (self.archive, self.parsed / "book", self.index_path.parent, self.site / "data"):
            folder.mkdir(parents=True)
        self.pdf = self.make_pdf("示例.pdf", 3)
        self.src = dict(source_id="ZQ-S001", page_kind="pdf", source_sha256=self.pdf["sha256"],
                        page_count=3, title="示例卷", excluded_from_knowledge_pages=[3])
        self.catalog = dict(sources=[self.src])
        self.write_catalog()
        self.index = create_index(self.archive, self.catalog, self.parsed, {})
        self.index_path.write_text(json.dumps(self.index), encoding="utf8")

    def make_pdf(self, name, pages):
        import fitz
        path = self.archive / name
        with fitz.open() as doc:
            for n in range(pages):
                doc.new_page(width=300, height=400 + n * 10)
            doc.save(path)
        return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "pages": pages, "file": name}

    def write_catalog(self):
        meta = {**self.src, "source_size_bytes": (self.archive / self.pdf["file"]).stat().st_size}
        (self.parsed / "book" / "metadata.json").write_text(json.dumps(meta), encoding="utf8")
        (self.site / "data/catalog.local.json").write_text(json.dumps(self.catalog), encoding="utf8")
        card = dict(title="合成", status="draft", entry_id="sample", verification_status="source_checked",
                    citations=[dict(source_id="ZQ-S001", physical_page=1)])
        (self.site / "data/entries.local.json").write_text(json.dumps({"entries": [card]}), encoding="utf8")

    def test_digest_change_wrong_edition_excluded_page_and_logical_source(self):
        shelf = LocalPageImages(self.index_path)
        for page in [True, 0, 3, 4]:
            self.assertIsNone(shelf.render(self.src, page))
        self.assertIsNone(shelf.render(dict(self.src, page_kind="logical"), 1))
        self.assertIsNone(shelf.render(dict(self.src, source_sha256="a" * 64), 1))
        self.assertTrue(shelf.render(self.src, 1).jpeg.startswith(b"\xff\xd8"))
        with (self.archive / self.pdf["file"]).open("ab") as f:
            f.write(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            shelf.render(self.src, 1)

    def test_volume_map_offsets_and_rejections(self):
        a = self.make_pdf("a.pdf", 1)
        b = self.make_pdf("b.pdf", 2)
        parts = [a, b]
        spec = {"ZQ-S001": {"source_sha256": self.src["source_sha256"], "parts": parts}}
        index = create_index(self.archive, self.catalog, self.parsed, spec)
        self.index_path.write_text(json.dumps(index), encoding="utf8")
        shelf = LocalPageImages(self.index_path)
        for page, expected in ((1, (1, 1)), (2, (2, 1))):
            hit = shelf.render(self.src, page)
            self.assertEqual(expected, (hit.volume, hit.page))
        for invalid in ([a, a], [dict(a, pages=2), b], [dict(a, sha256="f" * 64), b]):
            spec["ZQ-S001"]["parts"] = invalid
            with self.assertRaises(ValueError):
                create_index(self.archive, self.catalog, self.parsed, spec)

    def test_broken_optional_index_disables_only_scans_and_hot_reloads(self):
        from contextlib import redirect_stderr
        engine = LocalRagEngine(site_dir=self.site)
        self.addCleanup(engine.close)
        self.assertEqual(1, engine.health()["pdf_sources"])
        record = self.index["sources"]["ZQ-S001"]
        for data in ["{", "[]", json.dumps(dict(self.index, root="relative")),
                     json.dumps(dict(self.index, sources={"ZQ-S001": {**record, "parts": [None]}}))]:
            self.index_path.write_text(data, encoding="utf8")
            with redirect_stderr(io.StringIO()) as messages:
                health = engine.health()
            self.assertIn("PDF previews disabled", messages.getvalue())
            self.assertNotIn("pdf_sources", health)
            self.assertEqual(1, health["loaded_entries"])
            self.assertIsNone(engine.page_image("ZQ-S001", 1))
        self.index_path.write_text(json.dumps(self.index), encoding="utf8")
        self.assertEqual(1, engine.health()["pdf_sources"])
        self.assertIsNotNone(engine.page_image("ZQ-S001", 1))

    def test_loopback_endpoint_returns_only_cited_images_not_originals(self):
        from PIL import Image
        engine = LocalRagEngine(site_dir=self.site)
        self.addCleanup(engine.close)
        server = create_server(engine=engine, site_dir=self.site, port=0, quiet=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(method, url, payload=None):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            try:
                connection.request(method, url, None if payload is None else json.dumps(payload),
                                   {"Content-Type": "application/json"})
                response = connection.getresponse()
                return response.status, response.headers, response.read()
            finally:
                connection.close()

        good = {"source_id": "ZQ-S001", "physical_page": 1}
        code, heads, image = request("POST", "/api/page", good)
        self.assertEqual(200, code)
        self.assertEqual("image/jpeg", heads["Content-Type"])
        self.assertEqual("no-store", heads["Cache-Control"])
        self.assertNotIn(b"%PDF", image)
        with Image.open(io.BytesIO(image)) as preview:
            self.assertLessEqual(max(preview.size), MAX_SIDE + 1)
            self.assertFalse(preview.getexif())
        self.assertEqual(405, request("GET", "/api/page")[0])
        self.assertEqual(404, request("POST", "/api/page", dict(good, physical_page=2))[0])
        self.assertEqual(404, request("POST", "/api/page", dict(good, physical_page=3))[0])
        self.assertEqual(400, request("POST", "/api/page", dict(good, path="x"))[0])
        self.assertEqual(404, request("GET", "/data/private/pdf_sources.json")[0])
        self.assertEqual(404, request("GET", "/originals/source.pdf")[0])


if __name__ == "__main__":
    unittest.main()
