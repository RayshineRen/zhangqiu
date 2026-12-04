import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location('validate_public', ROOT / 'scripts/validate_public.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

build_spec = importlib.util.spec_from_file_location('build_public', ROOT / 'scripts/build_public.py')
build_mod = importlib.util.module_from_spec(build_spec)
build_spec.loader.exec_module(build_mod)


class PublicEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {'sources': [{'source_id': 'S1', 'title': 'Source', 'page_count': 10, 'public_fulltext': False, 'excluded_from_knowledge_pages': [10]}]}
        self.entry = {'entry_id': 'e1', 'status': 'published', 'verification_status': 'reviewed', 'citations': [{'source_id': 'S1', 'physical_page': 2}]}

    def test_valid_evidence(self):
        self.assertEqual([], module.validate(self.catalog, {'entries': [self.entry]}))

    def test_reject_unreviewed_public_entry(self):
        self.entry['verification_status'] = 'pending_review'
        self.assertTrue(module.validate(self.catalog, {'entries': [self.entry]}))

    def test_reject_missing_or_metadata_page(self):
        for page in (0, 11, 10):
            self.entry['citations'][0]['physical_page'] = page
            self.assertTrue(module.validate(self.catalog, {'entries': [self.entry]}))

    def test_reject_private_source_metadata(self):
        self.catalog['sources'][0]['drive_file_id'] = 'private'
        self.assertTrue(module.validate(self.catalog, {'entries': []}))

    def test_reject_invalid_place_precision_bounds_or_unreviewed(self):
        base_place = {
            'place_id': 'zq-place-mingshui',
            'name': '明水',
            'coordinates': [117.523, 36.716],
            'crs': 'WGS84',
            'precision': 'township_center',
            'evidence': '地方志方位参考',
            'verification_status': 'reviewed',
        }
        ok_entry = dict(self.entry, places=[base_place])
        self.assertEqual([], module.validate(self.catalog, {'entries': [ok_entry]}))

        for mutate in (
            {'precision': 'site_center'},
            {'coordinates': [110.0, 36.7]},
            {'verification_status': 'source_checked'},
        ):
            bad_place = dict(base_place, **mutate)
            bad_entry = dict(self.entry, places=[bad_place])
            with self.subTest(mutate=mutate):
                self.assertTrue(module.validate(self.catalog, {'entries': [bad_entry]}))

    def test_validate_eras_with_seats_detects_missing_or_non_overlapping_seat(self):
        eras = {
            'eras': [{
                'era_id': 'qin-han',
                'label': '秦汉',
                'short_label': '秦汉',
                'start_year': -221,
                'end_year': 220,
                'active_seat_place_ids': ['zq-place-dongpingling'],
                'seat_label': '东平陵',
                'headline': 'h',
                'summary': 's',
            }]
        }
        good_seats = {
            'type': 'FeatureCollection',
            'features': [{
                'type': 'Feature',
                'geometry': {'type': 'Point', 'coordinates': [117.362, 36.742]},
                'properties': {'place_id': 'zq-place-dongpingling', 'feature_kind': 'seat', 'start_year': -202, 'end_year': 310},
            }],
        }
        self.assertEqual([], module.validate_eras_with_seats(eras, good_seats))

        non_overlap_seats = json.loads(json.dumps(good_seats))
        non_overlap_seats['features'][0]['properties']['start_year'] = 1958
        non_overlap_seats['features'][0]['properties']['end_year'] = 2026
        self.assertTrue(module.validate_eras_with_seats(eras, non_overlap_seats))

        missing_seats = {'type': 'FeatureCollection', 'features': []}
        self.assertTrue(module.validate_eras_with_seats(eras, missing_seats))


class BuildPublicAllowlistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='zq-build-public-')
        self.root = Path(self.tmp.name)
        self.site = self.root / 'site'
        (self.site / 'data').mkdir(parents=True)
        (self.site / 'index.html').write_text('<!doctype html>', encoding='utf-8')
        (self.site / 'styles.css').write_text('body{}', encoding='utf-8')
        (self.site / 'app.js').write_text('console.log(1);', encoding='utf-8')
        (self.site / 'map.js').write_text('console.log("map");', encoding='utf-8')
        (self.site / 'data' / 'catalog.local.json').write_text('{"private":true}', encoding='utf-8')
        (self.site / 'data' / 'entries.local.json').write_text('{"private":true}', encoding='utf-8')
        (self.site / 'data' / 'catalog.json').write_text(
            json.dumps({'schema_version': 1, 'sources': [{'source_id': 'S1', 'title': 'Source', 'page_count': 10, 'public_fulltext': False}]}),
            encoding='utf-8',
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_copies_modular_js_geojson_and_approved_assets_only(self):
        (self.site / 'layers').mkdir()
        (self.site / 'layers' / 'boundary.geojson').write_text(
            json.dumps({'type': 'FeatureCollection', 'features': []}),
            encoding='utf-8',
        )
        (self.site / 'assets').mkdir()
        (self.site / 'assets' / 'approved.svg').write_text('<svg/>', encoding='utf-8')
        (self.site / 'assets' / 'unreferenced.png').write_bytes(b'secret')
        (self.site / 'data' / 'entries.json').write_text(
            json.dumps({
                'schema_version': 1,
                'entries': [{
                    'entry_id': 'pub-1',
                    'status': 'published',
                    'verification_status': 'reviewed',
                    'citations': [{'source_id': 'S1', 'physical_page': 2}],
                    'assets': [{'path': 'assets/approved.svg', 'public_status': 'approved'}],
                }],
            }),
            encoding='utf-8',
        )
        out = self.root / 'dist'
        res = build_mod.build_public_site(self.site, out)
        built = set(res['public_files'].keys())
        self.assertIn('map.js', built)
        self.assertIn('layers/boundary.geojson', built)
        self.assertIn('assets/approved.svg', built)
        self.assertNotIn('assets/unreferenced.png', built)
        self.assertNotIn('data/catalog.local.json', built)
        self.assertNotIn('data/entries.local.json', built)

    def test_local_layers_and_modules_stay_out_of_build(self):
        (self.site / "data/entries.json").write_text('{"entries":[]}', encoding="utf8")
        for rel in ("layers/overlay.LoCaL.geojson", "js/preview.local.js", "css/theme.LOCAL.css"):
            path = self.site / rel
            path.parent.mkdir(exist_ok=True)
            path.write_text("local fixture", encoding="utf8")
        result = build_mod.build_public_site(self.site, self.root / "dist")
        self.assertFalse(result["private_files_included"])
        self.assertFalse(any(".local." in n.lower() for n in result["public_files"]))

    def test_rejects_draft_and_nested_private_data_before_writing(self):
        data = self.site / "data/entries.json"
        output = self.root / "dist"
        for obj in ({"entries": [{"entry_id": "test", "status": "draft"}]},
                    {"entries": [], "meta": {"nested": [{"source_url": "fixture"}]}},
                    {"entries": [], "meta": "1" + "A" * 28}):
            with self.subTest(obj=obj):
                data.write_text(json.dumps(obj), encoding="utf8")
                with self.assertRaises(ValueError):
                    build_mod.build_public_site(self.site, output)
                self.assertFalse(output.exists())
        data.write_text('{"entries":[]}', encoding="utf8")
        for name, text in (("map.js", 'const record = {refresh_token: "fixture"}'),
                           ("styles.css", "/* " + "1" + "B" * 28 + " */")):
            path = self.site / name
            original = path.read_bytes()
            path.write_text(text, encoding="utf8")
            with self.subTest(name=name), self.assertRaises(ValueError):
                build_mod.build_public_site(self.site, output)
            self.assertFalse(output.exists())
            path.write_bytes(original)

    def test_rejects_linked_module_directory_before_copy(self):
        (self.site / "data/entries.json").write_text('{"entries":[]}', encoding="utf8")
        target = self.root / "fixture"
        target.mkdir()
        (target / "sample.js").write_text("/* fixture */", encoding="utf8")
        link = self.site / "js"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError):
            build_mod.build_public_site(self.site, self.root / "dist")
        self.assertFalse((self.root / "dist").exists())

    def test_approved_assets_must_remain_under_public_assets(self):
        for rel in ("assets/../file.svg", "assets/map.local.svg", "assets/C:note.svg",
                    "assets/review/full.md", "assets/fixture.entries.jsonl", "assets/corpus_collation_checklist.md"):
            entry = {"entry_id": "pub", "status": "published", "verification_status": "reviewed",
                     "citations": [{"source_id": "S1", "physical_page": 1}],
                     "assets": [{"path": rel, "public_status": "approved"}]}
            (self.site / "data/entries.json").write_text(json.dumps({"entries": [entry]}), encoding="utf8")
            with self.subTest(rel=rel), self.assertRaisesRegex(ValueError, "asset path"):
                build_mod.build_public_site(self.site, self.root / "dist")

    def test_rejects_geojson_with_private_key(self):
        (self.site / 'layers').mkdir()
        (self.site / 'layers' / 'bad.geojson').write_text(
            json.dumps({'type': 'FeatureCollection', 'features': [], 'drive_file_id': 'x'}),
            encoding='utf-8',
        )
        (self.site / 'data' / 'entries.json').write_text(json.dumps({'schema_version': 1, 'entries': []}), encoding='utf-8')
        with self.assertRaises(ValueError):
            build_mod.build_public_site(self.site, self.root / 'dist_bad')

    def test_copies_valid_eras_json_and_rejects_year_zero(self):
        valid_eras = {
            'schema_version': 1,
            'eras': [
                {
                    'era_id': 'qin-han',
                    'label': '秦汉时期',
                    'short_label': '秦汉',
                    'start_year': -221,
                    'end_year': 220,
                    'active_seat_place_ids': ['zq-place-dongpingling'],
                    'seat_label': '东平陵',
                    'headline': '东平陵济南郡国',
                    'summary': '秦汉时期东平陵沿革。',
                }
            ],
        }
        (self.site / 'data' / 'eras.json').write_text(json.dumps(valid_eras, ensure_ascii=False), encoding='utf-8')
        (self.site / 'data' / 'entries.json').write_text(json.dumps({'schema_version': 1, 'entries': []}), encoding='utf-8')
        res = build_mod.build_public_site(self.site, self.root / 'dist_eras_ok')
        self.assertIn('data/eras.json', res['public_files'])

        bad_eras = json.loads(json.dumps(valid_eras))
        bad_eras['eras'][0]['start_year'] = 0
        (self.site / 'data' / 'eras.json').write_text(json.dumps(bad_eras, ensure_ascii=False), encoding='utf-8')
        self.assertTrue(module.validate_eras(bad_eras))
        with self.assertRaises(ValueError):
            build_mod.build_public_site(self.site, self.root / 'dist_eras_bad')

    def test_rejects_photo_private_keys_asset_sha_mismatch_and_oversized_files(self):
        (self.site / 'assets').mkdir()
        svg = self.site / 'assets' / 'ok.svg'
        svg.write_text('<svg/>', encoding='utf-8')
        # Photo private key in entries.json
        (self.site / 'data' / 'entries.json').write_text(
            json.dumps({'entries': [], 'exif_gps_wgs84': [117.5, 36.7]}),
            encoding='utf-8',
        )
        with self.assertRaises(ValueError):
            build_mod.build_public_site(self.site, self.root / 'dist_exif')

        # Asset SHA-256 mismatch
        bad_sha_entry = {
            'entry_id': 'pub-sha',
            'status': 'published',
            'verification_status': 'reviewed',
            'citations': [{'source_id': 'S1', 'physical_page': 2}],
            'assets': [{'path': 'assets/ok.svg', 'public_status': 'approved', 'sha256': '0' * 64}],
        }
        (self.site / 'data' / 'entries.json').write_text(json.dumps({'entries': [bad_sha_entry]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'sha256 mismatch'):
            build_mod.build_public_site(self.site, self.root / 'dist_sha')

        # Oversized public file (> 512 KiB)
        (self.site / 'data' / 'entries.json').write_text('{"entries":[]}', encoding='utf-8')
        big = self.site / 'huge.js'
        big.write_bytes(b' ' * (build_mod.MAX_PUBLIC_FILE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'size cap'):
            build_mod.build_public_site(self.site, self.root / 'dist_big')


if __name__ == '__main__':
    unittest.main()
