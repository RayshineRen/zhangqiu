"""Local preview, release and data integrity regressions using synthetic content."""
from copy import deepcopy
import importlib.util
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_public
import entry_bundle
from curate_canonical_entries import _project_public_collation_notes, trace_inline_citations
from prepare_local_reader import reading_place, verify_reader_files


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.point = dict(place_id="zq-place-sample", name="示例村", verification_status="reviewed",
                          coordinates=[117.5, 36.7], precision="village_center", evidence="核验材料", crs="WGS84")
        self.rows = [dict(entry_id=f"record-{n}", status="published", verification_status="reviewed",
                          title="示例", body="地方资料" * 45, places=[self.point],
                          citations=[{"source_id": "S1", "physical_page": n}]) for n in range(1, 8)]
        self.payload = {"schema_version": 1, "entries": self.rows}

    def test_split_roundtrip_and_guarded_public_build(self):
        blobs = entry_bundle.pack_entries(self.payload, limit=1750)
        index = json.loads(blobs["entries.json"])
        self.assertGreater(len([x for x in blobs if x.startswith("entries-")]), 1)
        self.assertEqual(1, len([x for x in blobs if x.startswith("places-")]))
        self.assertLessEqual(max(map(len, blobs.values())), 1750)
        self.assertEqual(entry_bundle.expand_entries(index, blobs.__getitem__), self.payload)
        with TemporaryDirectory() as folder:
            site = Path(folder) / "site"
            data = site / "data"
            data.mkdir(parents=True)
            (site / "index.html").write_text("sample")
            (data / "catalog.json").write_text(json.dumps({"sources": [
                dict(source_id="S1", title="sample", public_fulltext=False, page_count=8)
            ]}))
            for name, raw in blobs.items():
                (data / name).write_bytes(raw)
            (data / "entries-stale.json").write_text("ignored")
            built = build_public.collect_public_files(site)
            self.assertNotIn("data/entries-stale.json", built)
            for name in blobs:
                self.assertIn(f"data/{name}", built)
            with self.subTest("no draft in split parts"):
                self.rows[0]["status"] = "draft"
                entry_bundle.write_entries(data / "entries.json", self.payload, split=True)
                with self.assertRaisesRegex(ValueError, "published"):
                    build_public.collect_public_files(site)

    def test_path_corruption_and_duplicates(self):
        blobs = entry_bundle.pack_entries(self.payload, split=True)
        original = json.loads(blobs["entries.json"])
        for bad in ("../local/reading/entries.json", "data\\items.json", "https://test.invalid/file.json"):
            index = deepcopy(original)
            index["parts"][0]["file"] = bad
            with self.assertRaisesRegex(ValueError, "filename"):
                entry_bundle.expand_entries(index, lambda _: self.fail("untrusted filename read"))
        index = deepcopy(original)
        index["parts"].append(index["parts"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            entry_bundle.expand_entries(index, blobs.__getitem__)
        with self.assertRaisesRegex(ValueError, "integrity"):
            entry_bundle.expand_entries(original, lambda name: blobs[name] + b" ")
        index = deepcopy(original)
        index["parts"] = [x for x in index["parts"] if not x["file"].startswith("places-")]
        with self.assertRaisesRegex(ValueError, "place reference"):
            entry_bundle.expand_entries(index, blobs.__getitem__)

    def test_singletons_and_conflicting_locations(self):
        self.assertEqual({"entries.json"}, set(entry_bundle.pack_entries(self.payload)))
        with self.assertRaisesRegex(ValueError, "limit"):
            entry_bundle.pack_entries(self.payload, limit=128)
        self.rows[1]["places"] = [dict(self.point, coordinates=[117.61, 36.71])]
        with self.assertRaisesRegex(ValueError, "conflicting"):
            entry_bundle.pack_entries(self.payload, split=True)

    def test_reader_verification_does_not_rewrite_missing_or_changed_exports(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            bundle = entry_bundle.pack_entries(self.payload, split=True)
            entry_bundle.write_entries(root / "entries.json", self.payload, split=True)
            verify_reader_files(root, bundle)
            part = root / next(key for key in bundle if key != "entries.json")
            part.write_bytes(b"altered")
            with self.assertRaisesRegex(ValueError, "stale"):
                verify_reader_files(root, bundle)
            self.assertEqual(b"altered", part.read_bytes())
            part.unlink()
            with self.assertRaisesRegex(ValueError, "missing"):
                verify_reader_files(root, bundle)
            self.assertFalse(part.exists())

    def test_provisional_places_preserve_review_status_and_note_disagreement(self):
        candidate = dict(self.point, coordinates=[117.4, 36.73])
        registry = {candidate["place_id"]: candidate}
        original = dict(self.point, verification_status="source_checked")
        resolved, old = reading_place(original, registry)
        self.assertGreater(old["distance_km"], 5)
        self.assertEqual([117.5, 36.7], original["coordinates"])
        self.assertEqual(candidate["coordinates"], resolved["coordinates"])
        self.assertEqual("source_checked", resolved["verification_status"])
        self.assertEqual((self.point, None), reading_place(self.point, registry))

    def test_context_and_unlinked_references_are_distinct(self):
        entry = dict(body="ZQ-S001 p.5、ZQ-S002 p.10、ZQ-S002 p.22、ZQ-S002 p.22",
                     citations=[{"source_id": "ZQ-S001", "physical_page": 5}], collation_ids=["sample"])
        items = {"sample": {"variants": [{"citations": [{"source_id": "ZQ-S002", "physical_pages": "1-20"}]}]}}
        context, missing = trace_inline_citations(entry, items)
        self.assertEqual([10], [c["physical_page"] for c in context])
        self.assertEqual(["sample"], context[0]["references"])
        self.assertEqual([22], [c["physical_page"] for c in missing])

    def test_local_reader_collation_projection_retains_ids_while_public_omits_them(self):
        item = {
            "id": "ZQ-CL-001",
            "item_type": "variant_conflict",
            "principle": "P1",
            "error_classification": "factual_or_date_error",
            "verification_status": "model_conclusion_unverified",
            "resolution_status": "pending_image_check",
            "topic": "城址面积口径",
        }
        local_note, = _project_public_collation_notes(["ZQ-CL-001"], {"ZQ-CL-001": item}, include_details=True, include_ids=True)
        public_note, = _project_public_collation_notes(["ZQ-CL-001"], {"ZQ-CL-001": item})
        self.assertEqual("ZQ-CL-001", local_note["id"])
        self.assertEqual("城址面积口径", local_note["topic"])
        self.assertNotIn("id", public_note)
        self.assertEqual("校勘提示", public_note["topic"])
        self.assertEqual("待核原书影像", public_note["warning"])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "WebP verification uses Pillow")
    def test_photo_attribution_and_binary_metadata(self):
        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", (3, 2)).save(out, format="WEBP")
        image = out.getvalue()
        photo = dict(asset_id="ZQ-IMG-0001", path="assets/photos/ZQ-IMG-0001.webp",
                     sha256=hashlib.sha256(image).hexdigest(), attribution="测试署名", license="CC0",
                     public_status="approved", width=3, height=2)
        self.assertFalse(build_public.validate_photo(photo, image))
        self.assertTrue(build_public.validate_photo(dict(photo, license="GFDL"), image))
        self.assertTrue(build_public.validate_photo(dict(photo, attribution=""), image))
        self.assertTrue(build_public.validate_photo(dict(photo, license="GFDL 1.2"), image))
        self.assertTrue(build_public.validate_photo(dict(photo, sha256="f" * 64), image))
        self.assertTrue(build_public.validate_photo(dict(photo, width=99), image))
        self.assertTrue(build_public.validate_photo(dict(photo, path=None), image))
        chunks = image[8:] + b"EXIF\x02\x00\x00\x00ab"
        raw = b"RIFF" + len(chunks).to_bytes(4, "little") + chunks
        errors = build_public.validate_photo(dict(photo, sha256=hashlib.sha256(raw).hexdigest()), raw)
        self.assertIn("private metadata", errors[0])
        broken = b"RIFF\x0e\x00\x00\x00WEBPVP8L\x02\x00\x00\x00ab"
        self.assertTrue(build_public.validate_photo(dict(photo, sha256=hashlib.sha256(broken).hexdigest()), broken))

    def test_write_atomic_rejects_linked_dir_and_allows_windows_short_path(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "real"
            target.mkdir()
            link = root / "linked"
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            else:
                link.symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "refusing linked output"):
                entry_bundle.write_atomic(link / "out.json", b"{}\n")
            entry_bundle.write_atomic(target / "out.json", b"{}\n")
            self.assertEqual(b"{}\n", (target / "out.json").read_bytes())

            if os.name == "nt":
                import ctypes
                named = root / "long directory name for short path"
                named.mkdir()
                buf = ctypes.create_unicode_buffer(1024)
                length = ctypes.windll.kernel32.GetShortPathNameW(str(named), buf, len(buf))
                if length:
                    short_dir = Path(buf.value)
                    self.assertFalse(entry_bundle.has_linked_path(short_dir / "out.json"))
                    entry_bundle.write_atomic(short_dir / "out.json", b"ok\n")
                    self.assertEqual(b"ok\n", (named / "out.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
