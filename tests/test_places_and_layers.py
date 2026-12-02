"""Unit tests for expanded place aliases, WGS84 places registry, eras.json, and GeoJSON layers."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import entity_aliases  # noqa: E402
import places_registry  # noqa: E402
from validate_collation_checklist import DRIVE_ID_RE  # noqa: E402
import validate_public  # noqa: E402

PLACE_ID_RE = re.compile(r"^zq-place-[a-z0-9][a-z0-9-]{1,50}$")
REQUIRED_EXPANDED_LANDMARKS = (
    "长白山", "锦阳关", "胡山", "危山", "洛庄", "埠西", "宁家埠遗址", "于家埠",
    "马安", "北毕", "东姚庄", "三涧溪", "七星台", "石门", "鸡爪顶", "三王峪",
    "大寨", "石匣", "高唐", "朝阳", "亭山", "博平", "东麻湾", "西麻湾",
    "墨泉", "梅花泉", "漱玉泉", "眼明泉", "净明泉", "龙泉寺",
    "小清河", "巨野河", "绣源河", "黄河", "阳丘",
)
MODERN_18_TOWNSHIPS = (
    "明水", "双山", "枣园", "龙山", "埠村", "圣井", "普集", "绣惠", "相公庄",
    "文祖", "官庄", "高官寨", "白云湖", "宁家埠", "曹范", "刁镇", "黄河镇", "垛庄",
)
HISTORIC_5_TOWNS = ("旧军", "辛寨", "水寨", "闫家峪", "旭升")
ANCIENT_SEATS = ("东平陵", "城子崖", "高唐", "朝阳", "亭山", "女郎山", "绣惠", "明水", "双山")


def _iter_coords(geom):
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if gtype == "Point":
        yield coords
    elif gtype == "LineString":
        for pt in coords:
            yield pt
    elif gtype == "Polygon":
        for ring in coords:
            for pt in ring:
                yield pt
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                for pt in ring:
                    yield pt


class PlacesAndLayersTests(unittest.TestCase):
    def test_entity_aliases_expanded_and_collision_free(self):
        aliases = entity_aliases.CANONICAL_PLACE_ALIASES
        for req in (*MODERN_18_TOWNSHIPS, *HISTORIC_5_TOWNS, "章丘", "张乙郎庄", "大圣寺", *REQUIRED_EXPANDED_LANDMARKS):
            self.assertIn(req, aliases, f"Missing expected canonical place key: {req}")

        seen_variant = {}
        for head, variants in aliases.items():
            for v in variants:
                if v in seen_variant:
                    self.assertEqual(seen_variant[v], head, f"Alias collision for {v!r}: {seen_variant[v]} vs {head}")
                seen_variant[v] = head

    def test_places_registry_count_schema_bounds_and_unpinned_macro(self):
        reg = places_registry.PLACES_REGISTRY
        self.assertGreaterEqual(len(reg), 85)
        self.assertEqual(len(reg), len(places_registry.PLACES_BY_ID))

        for name in (*MODERN_18_TOWNSHIPS, *HISTORIC_5_TOWNS, *ANCIENT_SEATS):
            self.assertIn(name, reg, f"Required place missing from PLACES_REGISTRY: {name}")

        # Macro "章丘" must never be pinned to fake coordinates
        self.assertNotIn("章丘", reg)
        self.assertEqual([], places_registry.resolve_entry_places(["章丘", "章丘县", "章丘市", "章丘区"]))

        min_lon, max_lon, min_lat, max_lat = places_registry.ZHANGQIU_WGS84_BOUNDS
        for name, rec in reg.items():
            self.assertRegex(rec["place_id"], PLACE_ID_RE)
            self.assertFalse(DRIVE_ID_RE.search(rec["place_id"]))
            self.assertEqual(name, rec["name"])
            self.assertIsInstance(rec["aliases"], list)
            self.assertTrue(rec["aliases"])
            self.assertEqual("WGS84", rec["crs"])
            self.assertIn(rec["precision"], places_registry.ALLOWED_PRECISIONS)
            self.assertEqual("source_checked", rec["verification_status"])
            self.assertTrue(rec["evidence"])
            self.assertTrue(rec["location_note"])
            lon, lat = rec["coordinates"]
            self.assertTrue(min_lon <= lon <= max_lon, f"{name} lon out of bounds: {lon}")
            self.assertTrue(min_lat <= lat <= max_lat, f"{name} lat out of bounds: {lat}")

    def test_resolve_entry_places_and_gazetteer_override_roundtrip(self):
        resolved = places_registry.resolve_entry_places(
            ["老县城", "绣惠镇", "章丘", "洛庄汉王陵", "西巴漏河"],
            ["绣惠", "章丘", "洛庄", "绣源河"],
        )
        pids = [p["place_id"] for p in resolved]
        self.assertEqual(["zq-place-xiuhui", "zq-place-luozhuang", "zq-place-xiuyuanhe"], pids)

        with tempfile.TemporaryDirectory(prefix="zq-gaz-") as td:
            gaz_path = Path(td) / "places_gazetteer.jsonl"
            exported = places_registry.export_gazetteer_jsonl(gaz_path)
            self.assertEqual(len(places_registry.PLACES_REGISTRY), exported)
            loaded = places_registry.load_gazetteer_jsonl(gaz_path)
            self.assertIn("明水", loaded)

            custom_path = Path(td) / "override.jsonl"
            custom_rec = {
                "place_id": "zq-place-custom-test",
                "name": "测试古村",
                "aliases": ["测试古村", "古村别称"],
                "category": "historic_village",
                "township": "明水街道",
                "coordinates": [117.5000, 36.7000],
                "crs": "WGS84",
                "precision": "village_center",
                "evidence": "单元测试合成依据",
                "location_note": "合成测试点位",
                "verification_status": "source_checked",
            }
            custom_path.write_text(json.dumps(custom_rec, ensure_ascii=False) + "\n", encoding="utf-8")
            overrides = places_registry.load_gazetteer_jsonl(custom_path)
            got = places_registry.resolve_entry_places(["古村别称"], gazetteer_overrides=overrides)
            self.assertEqual(1, len(got))
            self.assertEqual("zq-place-custom-test", got[0]["place_id"])

    def test_eras_json_chronology_and_seat_references(self):
        eras_path = ROOT / "site" / "data" / "eras.json"
        self.assertTrue(eras_path.is_file())
        payload = json.loads(eras_path.read_text(encoding="utf-8"))
        self.assertEqual([], validate_public.validate_eras(payload))
        eras = payload["eras"]
        self.assertEqual(10, len(eras))

        prev_end = None
        for era in eras:
            self.assertNotEqual(0, era["start_year"])
            self.assertNotEqual(0, era["end_year"])
            self.assertLessEqual(era["start_year"], era["end_year"])
            if prev_end is not None:
                self.assertGreater(era["start_year"], prev_end)
            prev_end = era["end_year"]
            for pid in era["active_seat_place_ids"]:
                self.assertIn(pid, places_registry.PLACES_BY_ID, f"Unknown era seat place_id: {pid}")

    def test_geojson_layers_valid_compact_and_in_bounds(self):
        layers_dir = ROOT / "site" / "layers"
        expected_files = (
            "zhangqiu_townships.geojson",
            "ancient_seats.geojson",
            "water_and_springs.geojson",
            "qi_great_wall.geojson",
        )
        min_lon, max_lon, min_lat, max_lat = places_registry.ZHANGQIU_WGS84_BOUNDS

        loaded = {}
        for name in expected_files:
            path = layers_dir / name
            self.assertTrue(path.is_file(), f"Missing GeoJSON layer: {name}")
            self.assertLess(path.stat().st_size, 60 * 1024, f"{name} exceeds 60 KiB")
            raw = path.read_text(encoding="utf-8")
            self.assertFalse(DRIVE_ID_RE.search(raw), f"Suspected Drive ID token in {name}")
            geo = json.loads(raw)
            self.assertEqual("FeatureCollection", geo.get("type"))
            self.assertTrue(geo.get("features"))
            for feat in geo["features"]:
                self.assertEqual("Feature", feat.get("type"))
                for lon, lat in _iter_coords(feat["geometry"]):
                    self.assertTrue(min_lon <= lon <= max_lon, f"{name}: lon {lon} out of bounds")
                    self.assertTrue(min_lat <= lat <= max_lat, f"{name}: lat {lat} out of bounds")
            loaded[name] = geo

        # 1. Townships: 18 closed polygons
        town_feats = loaded["zhangqiu_townships.geojson"]["features"]
        self.assertEqual(18, len(town_feats))
        for feat in town_feats:
            props = feat["properties"]
            self.assertEqual("Polygon", feat["geometry"]["type"])
            ring = feat["geometry"]["coordinates"][0]
            self.assertGreaterEqual(len(ring), 4)
            self.assertEqual(ring[0], ring[-1])
            self.assertEqual("township", props["category"])
            self.assertIn(props["place_id"], places_registry.PLACES_BY_ID)
            self.assertEqual(2, len(props["center"]))
            self.assertTrue(props["geometry_note"])

        # 2. Ancient seats: seat Points + migration LineStrings
        seat_feats = loaded["ancient_seats.geojson"]["features"]
        seats = [f for f in seat_feats if f["properties"].get("feature_kind") == "seat"]
        migs = [f for f in seat_feats if f["properties"].get("feature_kind") == "migration"]
        self.assertGreaterEqual(len(seats), 9)
        self.assertGreaterEqual(len(migs), 4)
        for s in seats:
            self.assertEqual("Point", s["geometry"]["type"])
            self.assertIn(s["properties"]["place_id"], places_registry.PLACES_BY_ID)
            self.assertNotEqual(0, s["properties"]["start_year"])
            self.assertNotEqual(0, s["properties"]["end_year"])
        for m in migs:
            self.assertEqual("LineString", m["geometry"]["type"])
            self.assertIn(m["properties"]["from_place_id"], places_registry.PLACES_BY_ID)
            self.assertIn(m["properties"]["to_place_id"], places_registry.PLACES_BY_ID)
            self.assertNotEqual(0, m["properties"]["transition_year"])

        # 3. Water & springs
        water_kinds = {f["properties"].get("feature_kind") for f in loaded["water_and_springs.geojson"]["features"]}
        self.assertEqual({"river", "lake", "spring"}, water_kinds)

        # 4. Qi Great Wall
        wall_kinds = {f["properties"].get("feature_kind") for f in loaded["qi_great_wall.geojson"]["features"]}
        self.assertEqual({"wall", "pass"}, wall_kinds)


if __name__ == "__main__":
    unittest.main()
