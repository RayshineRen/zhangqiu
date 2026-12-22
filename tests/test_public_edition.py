"""A public release cannot borrow local layers or a previously built preview."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_public
import build_local_atlas
import entry_bundle


class PublicEditionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site = self.root / "site"
        self.data = self.site / "data"
        self.data.mkdir(parents=True)
        (self.site / "index.html").write_text("sample")
        (self.data / "catalog.local.json").write_text("PRIVATE")
        self.catalog = {"sources": [{"source_id": "S1", "title": "Source", "page_count": 12,
                                     "public_fulltext": False, "excluded_from_knowledge_pages": [11]}]}
        self.article = dict(entry_id="article", title="Sample", status="published", verification_status="reviewed",
                            citations=[dict(source_id="S1", physical_page=1)], tags=["heritage:zq-wb-901"])
        self.write("catalog", self.catalog)
        entry_bundle.write_entries(self.data / "entries.json", {"entries": [self.article]}, split=True)

    def write(self, name, payload):
        (self.data / (name + ".json")).write_text(json.dumps(payload), encoding="utf-8")

    def test_reproducible_build_and_rejection_of_stale_and_tampered_archives(self):
        a, b = self.root / "a.tar.gz", self.root / "b.tar.gz"
        receipt = build_public.build_public_site(self.site, self.root / "a", archive=a, require_entries=True)
        build_public.build_public_site(self.site, self.root / "b", archive=b)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(receipt["sha256"], build_public.verify_archive(self.site, b, require_entries=True)["sha256"])
        with tarfile.open(a) as bundle:
            self.assertEqual(sorted(receipt["public_files"]), bundle.getnames())
            self.assertNotIn("data/catalog.local.json", bundle.getnames())
            self.assertTrue(all(member.isfile() for member in bundle))
        with self.assertRaises(ValueError):
            build_public.build_public_site(self.site, self.root / "c", archive=b)
        with self.assertRaises(ValueError):
            build_public.build_public_site(self.site, self.root / "c", archive=self.site / "unsafe.tar.gz")
        self.assertFalse((self.root / "c").exists())
        b.write_bytes(b.read_bytes() + b"extra")
        with self.assertRaisesRegex(ValueError, "differs"):
            build_public.verify_archive(self.site, b)
        (self.site / "index.html").write_text("revision")
        with self.assertRaisesRegex(ValueError, "differs"):
            build_public.verify_archive(self.site, a)
        self.write("entries", {"entries": []})
        with self.assertRaisesRegex(ValueError, "Nothing to release"):
            build_public.build_public_site(self.site, self.root / "c", require_entries=True)
        self.assertFalse((self.root / "c").exists())

    def test_deterministic_template_bytes_after_windows_checkout(self):
        script = self.site / "app.js"
        script.write_bytes(b"const msg = 'ok';\n")
        catalog = self.data / "catalog.json"
        catalog.write_bytes(catalog.read_bytes() + b"\n")
        archive = self.root / "sample.tar.gz"
        build_public.build_public_site(self.site, self.root / "one", archive=archive)
        script.write_bytes(b"\xef\xbb\xbfconst msg = 'ok';\r\n")
        catalog.write_bytes(catalog.read_bytes().replace(b"\n", b"\r\n"))
        self.assertTrue(build_public.verify_archive(self.site, archive)["verified"])
        script.write_bytes(b"const msg = 'different';\r\n")
        with self.assertRaisesRegex(ValueError, "differs"):
            build_public.verify_archive(self.site, archive)

    def test_separate_edition_only_supplies_referenced_data_and_cannot_replace_code(self):
        edition = self.root / "private" / "export"
        data = edition / "data"
        data.mkdir(parents=True)
        (edition / "index.html").write_text("unapproved code")
        (data / "catalog.json").write_text(json.dumps(self.catalog))
        (data / "stray.json").write_text("PRIVATE")
        entry_bundle.write_entries(data / "entries.json", {"entries": [self.article]}, split=True)
        self.write("entries", {"entries": []})
        self.write("catalog", {"sources": []})
        archive = self.root / "separate.tar.gz"
        report = build_public.build_public_site(self.site, self.root / "out", edition=edition,
                                                archive=archive, require_entries=True)
        self.assertEqual("sample", (self.root / "out/index.html").read_text())
        self.assertNotIn("data/stray.json", report["public_files"])
        self.assertEqual([], json.loads((self.data / "entries.json").read_text())["entries"])
        self.assertTrue(build_public.verify_archive(self.site, archive, edition=edition)["verified"])
        with self.assertRaises(ValueError):
            build_public.verify_archive(self.site, archive)
        with self.assertRaises(ValueError):
            build_public.build_public_site(self.site, edition / "output", edition=edition)

    def test_collation_notes_keep_hints_and_reject_internal_ids(self):
        clean_note = {"principle": "P1", "topic": "校勘提示", "warning": "待核原书影像"}
        entry_bundle.write_entries(
            self.data / "entries.json",
            {"entries": [dict(self.article, collation_notes=[clean_note])]},
            split=True,
        )
        self.assertIn("data/entries.json", build_public.collect_public_files(self.site))

        for bad_note in (
            {"id": "ZQ-CL-001", "principle": "P1", "topic": "校勘提示", "warning": ""},
            {"principle": "P2", "topic": "参见 ZQ-CL-042 口径", "warning": ""},
            {"principle": "P1", "topic": "校勘提示", "warning": "关联 ZQ-CL-EXAMPLE-001"},
        ):
            with self.subTest(bad_note=bad_note):
                entry_bundle.write_entries(
                    self.data / "entries.json",
                    {"entries": [dict(self.article, collation_notes=[bad_note])]},
                    split=True,
                )
                with self.assertRaisesRegex(ValueError, "ZQ-CL-|internal 'id'"):
                    build_public.collect_public_files(self.site)

        with self.subTest(single_file=True):
            self.write(
                "entries",
                {"entries": [dict(self.article, collation_notes=[{"principle": "P2", "topic": "ZQ-CL-009", "warning": ""}])]},
            )
            with self.assertRaisesRegex(ValueError, "ZQ-CL-"):
                build_public.collect_public_files(self.site)

    def test_nested_ids_and_private_photo_paths_cannot_be_renamed_into_a_release(self):
        for field, payload in (("from_place_id", "zq-place-021"), ("to_place_id", "zq-place-019"),
                               ("active_seat_place_ids", ["zq-place-011"]), ("indexed_pages", [2])):
            with self.subTest(field=field):
                self.write("catalog", dict(self.catalog, extra=[{field: payload}]))
                with self.assertRaises(ValueError):
                    build_public.collect_public_files(self.site)
        self.write("catalog", self.catalog)
        (self.site / "assets").mkdir()
        for file in ("other.webp", "retained.heic", "pdf_sources.json", "backup.tar.gz"):
            (self.site / "assets" / file).write_bytes(b"sample")
            asset = dict(public_status="approved", path="assets/" + file)
            self.write("entries", {"entries": [dict(self.article, assets=[asset])]})
            with self.assertRaises(ValueError):
                build_public.collect_public_files(self.site)

    def test_heritage_is_opt_in_attributed_and_bidirectionally_linked(self):
        props = dict(heritage_id="zq-wb-901", name="Example", linked_entry_ids=["article"],
                     linked_entry_count=1, verification_status="reviewed")
        geo = {"type": "Point", "coordinates": [117.5, 36.7]}
        layer = {"public_status": "approved", "type": "FeatureCollection",
                 "attribution": "© OpenStreetMap contributors (ODbL 1.0)",
                 "features": [dict(type="Feature", properties=props, geometry=geo)]}
        self.write("heritage_sites", layer)
        self.assertNotIn("data/heritage_sites.json", build_public.collect_public_files(self.site))
        self.write("catalog", dict(self.catalog, public_layers=["heritage"]))
        self.assertIn("data/heritage_sites.json", build_public.collect_public_files(self.site))
        for changes in ({"attribution": ""}, {"public_status": "pending"}, {"features": []}):
            self.write("heritage_sites", {**layer, **changes})
            with self.assertRaises(ValueError):
                build_public.collect_public_files(self.site)
        for edits in ({"linked_entry_ids": ["private-draft"]}, {"linked_entry_count": 2},
                      {"verification_status": "pending_review"}, {"place_id": "zq-place-123"}):
            self.write("heritage_sites", dict(layer, features=[dict(layer["features"][0], properties={**props, **edits})]))
            with self.assertRaises(ValueError):
                build_public.collect_public_files(self.site)
        geo["coordinates"][0] = 130
        self.write("heritage_sites", layer)
        with self.assertRaises(ValueError):
            build_public.collect_public_files(self.site)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "WebP verification uses Pillow")
    def test_historic_map_approval_and_provenance(self):
        from PIL import Image
        rel = "layers/historic_maps/example.webp"
        (self.site / rel).parent.mkdir(parents=True)
        out = io.BytesIO()
        Image.new("RGB", (2, 2)).save(out, format="WEBP")
        image = out.getvalue()
        (self.site / rel).write_bytes(image)
        item = dict(map_id="example", title="test", source_id="S1", pdf_page="1-2", era_year=1833,
                    width=2, height=2, image=rel, affine=[.002, 0, 0, -.002, 117.4, 36.7],
                    gcp_count=10, rmse_km=0.5, attribution="Sample", public_status="approved",
                    verification_status="reviewed", license_note="Example", sha256=hashlib.sha256(image).hexdigest())
        self.write("historic_maps", {"maps": [item]})
        self.assertNotIn(rel, build_public.collect_public_files(self.site))
        self.write("catalog", dict(self.catalog, public_layers=["historic"]))
        self.assertEqual(image, build_public.collect_public_files(self.site)[rel])
        for changes in ({"image": "local/historic_maps/example.webp"}, {"map_id": "../foo"}, {"pdf_page": "9-12"},
                        {"pdf_page": 13}, {"height": 200}, {"sha256": "0" * 64}, {"source_id": "Unknown"}, {"attribution": ""},
                        {"public_status": "pending"}, {"verification_status": "pending_review"}):
            with self.subTest(changes=changes):
                self.write("historic_maps", {"maps": [{**item, **changes}]})
                with self.assertRaises(ValueError):
                    build_public.collect_public_files(self.site)


class LocalAtlasTests(unittest.TestCase):
    def test_township_check_respects_holes_and_does_not_change_or_infer_an_assignment(self):
        outer = [[117.3, 36.6], [117.5, 36.6], [117.5, 36.8], [117.3, 36.8], [117.3, 36.6]]
        hole = [[117.35, 36.65], [117.45, 36.65], [117.45, 36.75], [117.35, 36.75], [117.35, 36.65]]
        areas = [dict(properties=dict(name="甲村"), geometry=dict(type="MultiPolygon", coordinates=[[outer, hole]]))]
        point = dict(township="甲村", coordinates=[117.4, 36.7])
        checks = build_local_atlas.check_locations(areas, {"place": point})
        self.assertEqual([], checks["place"]["located"])
        self.assertEqual("甲村", point["township"])
        point["coordinates"] = [117.32, 36.7]
        self.assertFalse(build_local_atlas.check_locations(areas, {"place": point}))

    def test_malformed_coordinates_do_not_reach_the_map(self):
        check = build_local_atlas.checked_geometry
        check(dict(type="Point", coordinates=[117.4, 36.7]), "sample")
        for shape, xy in (("LineString", [[117.4, 36.7]]), ("Polygon", [[[117.4, 36.7]] * 3]),
                          ("Point", [36.7, 117.4]), ("Point", [float("nan"), 37]), ("Point", [True, False]),
                          ("Point", [117.5]), ("Point", [117.5, 37.3]), ("Unknown", [])):
            with self.assertRaises(ValueError):
                check(dict(type=shape, coordinates=xy), "sample")

    def test_reference_ids_are_not_inherited_and_unknown_geometry_is_rejected(self):
        props = dict(name="示例泉", place_id="zq-place-100", crs="WGS84", water_type="spring")
        feature = {"properties": props, "geometry": {"type": "Point", "coordinates": [117.4, 36.7]}}
        layer = build_local_atlas.adapt_layer("water", [feature], {})
        self.assertTrue(layer[0]["properties"]["place_id"].startswith("shape-"))
        self.assertEqual("spring", layer[0]["properties"]["feature_kind"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            build_local_atlas.adapt_layer("water", [feature, feature], {})
        props["crs"] = "invalid"
        with self.assertRaisesRegex(ValueError, "WGS84"):
            build_local_atlas.adapt_layer("water", [feature], {})


if __name__ == "__main__":
    unittest.main()
