"""Unit tests for expanded place aliases, WGS84 places registry, eras.json, and GeoJSON layers."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_public import build_public_site  # noqa: E402
from entry_bundle import pack_entries, pack_parts  # noqa: E402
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

    def test_places_registry_passes_district_polygon_audit(self):
        violations = places_registry.audit_places_against_district(places_registry.PLACES_REGISTRY)
        self.assertEqual([], violations, f"Unexpected out-of-district places: {violations}")

    def test_registry_export_cannot_overwrite_local_gazetteer(self):
        with tempfile.TemporaryDirectory() as td:
            existing = Path(td) / "existing.jsonl"
            existing.write_text("saved", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                places_registry.export_gazetteer_jsonl(existing)
            self.assertEqual("saved", existing.read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ValueError, "cannot replace"):
                places_registry.export_gazetteer_jsonl(places_registry.DEFAULT_GAZETTEER)
            with self.assertRaisesRegex(ValueError, "numeric"):
                places_registry.resolve_place("测试村", gazetteer_overrides=[
                    {"name": "测试村", "place_id": "zq-place-011"}
                ])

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

    def test_gazetteer_requires_known_crs_evidence_and_unambiguous_names(self):
        base = {"place_id": "test-village", "name": "示例村", "aliases": ["合成别名"],
                "coordinates": [117.5, 36.7], "crs": "WGS84", "precision": "village_center", "evidence": "合成"}
        for edit in ({"crs": None}, {"crs": "GCJ02"}, {"coordinates": [36.7, 117.5]},
                     {"coordinates": [True, 36.7]}, {"evidence": ""}, {"place_id": "zq-place-mingshui"}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                places_registry.resolve_place("示例村", gazetteer_overrides=[{**base, **edit}])
        with self.assertRaises(ValueError):
            places_registry.resolve_place("合成别名", gazetteer_overrides=[base, {**base, "name": "另一村", "place_id": "other"}])
        unknown = places_registry.resolve_place("示例村", gazetteer_overrides=[{**base, "coordinates": None}])
        self.assertIsNone(unknown["coordinates"])
        for name in ("章丘县城", "西鹅庄"):
            self.assertIsNone(places_registry.resolve_place(name))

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
        self.assertEqual(18, len({f["properties"]["place_id"] for f in town_feats}))
        self.assertEqual(18, len(town_feats))
        for feat in town_feats:
            props = feat["properties"]
            self.assertEqual("Polygon", feat["geometry"]["type"])
            ring = feat["geometry"]["coordinates"][0]
            self.assertGreaterEqual(len(ring), 4)
            self.assertEqual(ring[0], ring[-1])
            self.assertEqual("township", props["category"])
            self.assertIn(props["place_id"], places_registry.PLACES_BY_ID)
            self.assertEqual(places_registry.PLACES_BY_ID[props["place_id"]]["coordinates"], props["center"])
            self.assertTrue(props["geometry_note"])

        # 2. Ancient seats: seat Points + migration LineStrings
        seat_feats = loaded["ancient_seats.geojson"]["features"]
        seats = [f for f in seat_feats if f["properties"].get("feature_kind") == "seat"]
        migs = [f for f in seat_feats if f["properties"].get("feature_kind") == "migration"]
        self.assertGreaterEqual(len(seats), 9)
        self.assertGreaterEqual(len(migs), 4)
        seat_ids = {f["properties"]["place_id"] for f in seats}
        eras = json.loads((ROOT / "site/data/eras.json").read_text(encoding="utf-8"))["eras"]
        self.assertTrue(all(set(era["active_seat_place_ids"]) <= seat_ids for era in eras))
        for s in seats:
            self.assertEqual(places_registry.PLACES_BY_ID[s["properties"]["place_id"]]["coordinates"], s["geometry"]["coordinates"])
            self.assertLessEqual(s["properties"]["start_year"], s["properties"]["end_year"])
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

    def test_parenthetical_and_historical_place_normalization(self):
        self.assertEqual("旧军", entity_aliases.normalize_place_name("旧军（清平军故治）"))
        self.assertEqual("芽庄湖", entity_aliases.normalize_place_name("芽庄湖（浒山泊）"))
        self.assertEqual("城子崖", entity_aliases.normalize_place_name("城子崖（龙山/岳石/周城址）"))
        self.assertEqual("东鹅庄", entity_aliases.normalize_place_name("绿原村"))
        self.assertEqual("东鹅庄", entity_aliases.normalize_place_name("绿源村"))
        self.assertEqual("兴国寺", entity_aliases.normalize_place_name("叶亭山"))
        self.assertEqual("兴国寺", entity_aliases.normalize_place_name("叶亭山兴国寺"))
        self.assertIsNone(places_registry.resolve_place("章丘县城"))
        self.assertIsNone(places_registry.resolve_place("西鹅庄"))

    def test_historical_geography_topology_and_point_in_polygon(self):
        by_id = places_registry.PLACES_BY_ID
        # 1. Qi Great Wall passes strictly ordered West -> East per ZQ-S042 / ZQ-S003.
        wall_order = [
            "zq-place-sijieshou",
            "zq-place-qixingtai",
            "zq-place-changchengling",
            "zq-place-jizhuading",
            "zq-place-tianmenguan",
            "zq-place-beimenguan",
            "zq-place-jinyangguan",
            "zq-place-huangshiguan",
            "zq-place-qingshiguan",
        ]
        lons = [by_id[pid]["coordinates"][0] for pid in wall_order]
        self.assertEqual(lons, sorted(lons), f"Qi Great Wall west->east longitudes out of order: {list(zip(wall_order, lons))}")
        self.assertEqual(len(set(lons)), len(lons))

        # 2. Key directional and township invariants from ZQ-S001 / ZQ-S002 / ZQ-S015.
        self.assertGreater(by_id["zq-place-nvlangshan"]["coordinates"][1], by_id["zq-place-xiuhui"]["coordinates"][1])
        self.assertGreater(by_id["zq-place-yazhuanghu"]["coordinates"][0], by_id["zq-place-diaozhen"]["coordinates"][0])
        self.assertLess(by_id["zq-place-boping"]["coordinates"][0], by_id["zq-place-puji"]["coordinates"][0])
        self.assertGreater(by_id["zq-place-boping"]["coordinates"][1], by_id["zq-place-puji"]["coordinates"][1])
        self.assertLess(by_id["zq-place-xiaojingshan"]["coordinates"][1], by_id["zq-place-diaozhen"]["coordinates"][1])
        self.assertGreater(by_id["zq-place-dongpingling"]["coordinates"][0], by_id["zq-place-chengziya"]["coordinates"][0])
        self.assertGreater(by_id["zq-place-dongpingling"]["coordinates"][1], by_id["zq-place-chengziya"]["coordinates"][1])
        self.assertEqual("曹范街道", by_id["zq-place-tingshan"]["township"])
        self.assertEqual("明水街道", by_id["zq-place-tugucheng"]["township"])
        self.assertEqual("刁镇街道", by_id["zq-place-yazhuanghu"]["township"])
        self.assertEqual("双山街道", by_id["zq-place-xusheng"]["township"])
        self.assertEqual("曹范街道", by_id["zq-place-yujiabu"]["township"])
        self.assertEqual("双山街道", by_id["zq-place-maan"]["township"])
        self.assertEqual("绣惠街道", by_id["zq-place-yangqiu"]["township"])
        self.assertEqual("刁镇街道", by_id["zq-place-gaotang"]["township"])
        self.assertEqual("文祖街道", by_id["zq-place-jinyangguan"]["township"])
        self.assertEqual("官庄街道", by_id["zq-place-huangshiguan"]["township"])
        self.assertEqual("垛庄镇", by_id["zq-place-beimenguan"]["township"])

        # 3. Point-in-polygon check for all in-district places (excluding external Qingshiguan pass reference).
        town_geo = json.loads((ROOT / "site/layers/zhangqiu_townships.geojson").read_text(encoding="utf-8"))
        polys = {f["properties"]["name"]: f["geometry"]["coordinates"][0] for f in town_geo["features"]}

        def _pip(x: float, y: float, ring: list[list[float]]) -> bool:
            inside = False
            j = len(ring) - 1
            for i in range(len(ring)):
                xi, yi = ring[i]
                xj, yj = ring[j]
                if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
                    inside = not inside
                j = i
            return inside

        for pid, rec in by_id.items():
            if pid == "zq-place-qingshiguan":
                continue
            lon, lat = rec["coordinates"]
            ring = polys.get(rec["township"])
            self.assertIsNotNone(ring, f"Unknown township {rec['township']} for {pid}")
            self.assertTrue(_pip(lon, lat, ring), f"{pid} ({rec['name']}) not inside declared polygon {rec['township']}")

        # 4. Bidirectional eras.json <-> ancient_seats.geojson consistency.
        eras = json.loads((ROOT / "site/data/eras.json").read_text(encoding="utf-8"))["eras"]
        seats_geo = json.loads((ROOT / "site/layers/ancient_seats.geojson").read_text(encoding="utf-8"))
        seats_by_id = {
            f["properties"]["place_id"]: f["properties"]
            for f in seats_geo["features"]
            if f["properties"].get("feature_kind") == "seat"
        }
        for era in eras:
            for pid in era["active_seat_place_ids"]:
                self.assertIn(pid, seats_by_id)
                sp = seats_by_id[pid]
                self.assertLessEqual(sp["start_year"], era["end_year"], f"{era['era_id']} vs {pid} non-overlapping")
                self.assertGreaterEqual(sp["end_year"], era["start_year"], f"{era['era_id']} vs {pid} non-overlapping")
                self.assertIn(era["era_id"], sp["era_ids"])


def _chromium():
    for name in ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome"):
        if binary := shutil.which(name):
            return binary
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for app in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            path = Path(os.environ.get(base, "")) / app
            if path.is_file():
                return str(path)
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return str(mac) if mac.is_file() else None


def _isolated_browser_args_and_env(profile_root: Path):
    """Isolate headless browser state per subtest without triggering Chrome 157 --user-data-dir hangs on Linux."""
    home_dir = profile_root / "home"
    config_dir = profile_root / "config"
    cache_dir = profile_root / "cache"
    data_dir = profile_root / "data"
    state_dir = profile_root / "state"
    for folder in (home_dir, config_dir, cache_dir, data_dir, state_dir):
        folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("CHROME_CONFIG_HOME", None)
    env.pop("CHROME_USER_DATA_DIR", None)
    env["HOME"] = str(home_dir)
    env["XDG_CONFIG_HOME"] = str(config_dir)
    env["XDG_CACHE_HOME"] = str(cache_dir)
    env["XDG_DATA_HOME"] = str(data_dir)
    env["XDG_STATE_HOME"] = str(state_dir)
    extra_args = ["--password-store=basic", "--no-default-browser-check"]
    if not sys.platform.startswith("linux"):
        extra_args.append(f"--user-data-dir={profile_root / 'udd'}")
    return extra_args, env


class BrowserBoundaryTests(unittest.TestCase):
    def test_public_loopback_and_offline_ui(self):
        browser = _chromium()
        if not browser:
            self.skipTest("Chrome/Chromium/Edge is required for the browser regression")
        with tempfile.TemporaryDirectory(prefix="zq-browser-") as td:
            root = Path(td)
            site = root / "site"
            build_public_site(ROOT / "site", site)
            catalog = {"sources": [{"source_id": "S1", "title": "合成书", "page_count": 9,
                                    "excluded_from_knowledge_pages": [9]}]}
            pin = {"place_id": "sample-pin", "name": "示例古村", "coordinates": [117.4, 36.7],
                   "crs": "WGS84", "verification_status": "source_checked"}
            entry = {"entry_id": "draft", "status": "draft", "verification_status": "source_checked",
                     "title": "示例古村 <em data-marker>测试</em>", "summary": "示例古村与林甲",
                     "start_year": -1, "end_year": 1, "place_names": ["示例古村"],
                     "places": [pin], "citations": [{"source_id": "S1", "physical_page": 1}]}
            reviewed = {**entry, "entry_id": "reviewed", "summary": "示例古村与林乙", "status": "published", "verification_status": "reviewed",
                        "places": [{**pin, "verification_status": "reviewed", "coordinates": [117.6, 36.8]}]}
            excluded = {**entry, "entry_id": "excluded", "citations": [{"source_id": "S1", "physical_page": 9}]}
            (site / "data/entries.local.json").write_text(json.dumps({"entries": [entry, reviewed, excluded]}), encoding="utf8")
            reading = site / "local" / "reading"
            reading.mkdir(parents=True)
            essay = {**entry, "entry_id": "test-essay", "verification_status": "pending_review",
                     "title": "示例专题", "summary": "从村名开始（ZQ-S001 p.3）",
                     "body": "### 示例章节\n<em data-marker>示例</em> （ZQ-S001 p.4）" +
                             ("\n" + "用于验证长文续读。" * 10) * 12,
                     "citations": [dict(source_id="ZQ-S001", physical_page=p) for p in (4, 3)]}
            catalog["sources"].append(dict(source_id="ZQ-S001", title="合成汇编", page_count=4, page_kind="logical"))
            (site / "data/catalog.local.json").write_text(json.dumps(catalog), encoding="utf8")
            sample = dict(id="ZQ-CL-901", topic="示例校勘", principle="P2",
                          verification_status="model_conclusion_unverified",
                          variants=[dict(label="旧说", summary="<em data-marker>合成异文</em>",
                                         record_layer="compiled_history_or_oral",
                                         citations=[dict(source_id="ZQ-S001", physical_pages="2-4", indexed_pages=[2, 4])])])
            checklist, notes = pack_parts("notes", [sample])
            essay["local_review"] = {"checklist": checklist}
            parts = {**pack_entries({"schema_version": 1, "entries": [essay]}, split=True), **notes}
            for name, blob in parts.items():
                (reading / name).write_bytes(blob)
            heritage_fixture = {
                "type": "FeatureCollection",
                "schema_version": 1,
                "features": [{
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [117.45, 36.75]},
                    "properties": {
                        "heritage_id": "zq-wb-901",
                        "name": "示例文保古迹",
                        "level": "省级",
                        "type": "古遗址",
                        "era_label": "汉",
                        "era_start": -202,
                        "era_end": 220,
                        "address": "章丘区测试地址",
                        "status": "现存",
                        "coord_precision": "exact_site",
                        "coord_evidence": "synthetic:browser-test",
                        "place_id": "sample-pin",
                        "linked_entry_ids": ["reviewed"],
                        "linked_entry_count": 1,
                    },
                }],
            }
            (site / "data/heritage_sites.local.json").write_text(json.dumps(heritage_fixture, ensure_ascii=False), encoding="utf8")
            (site / "local/historic_maps").mkdir(parents=True, exist_ok=True)
            # Minimal valid 1x1 WebP data for offline browser overlay test
            (site / "local/historic_maps/sample-1833.webp").write_bytes(
                b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x10\x00\x00\x9d\x01*\x01\x00\x01\x00\x00\x00\x00\x00"
            )
            historic_fixture = {
                "schema_version": 1,
                "maps": [{
                    "map_id": "sample-1833",
                    "title": "合成道光舆图（1833）",
                    "source_id": "ZQ-S098",
                    "pdf_page": 18,
                    "era_year": 1833,
                    "image": "local/historic_maps/sample-1833.webp",
                    "width": 1000,
                    "height": 800,
                    "affine": [0.0003, 0.0, 0.0, -0.0003, 117.30, 36.90],
                    "rmse_km": 4.2,
                    "gcp_count": 8,
                    "license_note": "明清刻本，底本公版；扫描件来源机构权利未明，仅限本地预览",
                }],
            }
            (site / "data/historic_maps.local.json").write_text(json.dumps(historic_fixture, ensure_ascii=False), encoding="utf8")
            eras = json.loads((site / "data/eras.json").read_text(encoding="utf8"))
            eras["eras"][0]["start_year"] = "<em data-marker>wrong type</em>"
            (site / "data/eras.json").write_text(json.dumps(eras), encoding="utf8")
            page = site / "index.html"
            page.write_text(page.read_text(encoding="utf8").replace("</body>", '<script src="check.js" defer></script></body>'), encoding="utf8")
            (site / "check.js").write_text(self.BROWSER_CHECK, encoding="utf8")
            requests = []

            class Handler(SimpleHTTPRequestHandler):
                def reply(self, payload, status=200):
                    body = json.dumps(payload).encode()
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def do_GET(self):
                    requests.append(self.path)
                    if live and self.path == "/api/health":
                        time.sleep(0.15)
                        self.reply({"service": "zhangqiu-local-rag", "ok": True, "loopback_only": True})
                    else:
                        super().do_GET()

                def do_POST(self):
                    requests.append(self.path)
                    if live and self.path == "/api/ask":
                        if int(self.headers["Content-Length"]) > 8192:
                            self.reply({"ok": False, "error": "合成请求过长"}, 413)
                        else:
                            self.reply({"ok": True, "answer_text": "合成服务已收到问题"})
                    else:
                        self.send_error(404)

                def log_message(self, *args):
                    pass

            server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=site))
            worker = threading.Thread(target=server.serve_forever)
            live = False
            worker.start()
            try:
                for i, (host, query, private) in enumerate((("bridge.test", "?local=1", False),
                                                           ("127.0.0.1", "", False),
                                                           ("127.0.0.1", "?local=1", True),
                                                           ("127.0.0.1", "?local=1&backend=1", True))):
                    with self.subTest(host=host, query=query):
                        live = "backend=1" in query
                        if i == 1:
                            (site / "data/catalog.json").write_text(json.dumps(catalog), encoding="utf8")
                            (site / "data/entries.json").write_text(json.dumps({"entries": [entry]}), encoding="utf8")
                        requests.clear()
                        iso_args, browser_env = _isolated_browser_args_and_env(root / ("profile" + str(i)))
                        args = [browser, "--headless", "--disable-gpu", "--no-first-run", "--no-proxy-server",
                                "--disable-background-networking", "--host-resolver-rules=MAP bridge.test 127.0.0.1",
                                "--window-size=410,820", "--virtual-time-budget=12000", *iso_args, "--dump-dom"]
                        if sys.platform.startswith("linux"):
                            args.extend(["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"])
                        url = f"http://{host}:{server.server_port}/{query}#map"
                        proc = subprocess.run([*args, url], capture_output=True, encoding="utf8", errors="replace",
                                              env=browser_env, timeout=40)
                        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
                        result = re.search(r'data-bridge-check="([^"]+)"', proc.stdout)
                        self.assertEqual("ok", result.group(1) if result else "browser check did not finish")
                        sensitive = {p for p in requests if ".local." in p or p.startswith("/api/") or p.startswith("/local/")}
                        expected = {
                            "/data/catalog.local.json",
                            "/data/entries.local.json",
                            "/local/reading/entries.json",
                            "/local/atlas/zhangqiu_townships.geojson",
                            "/local/atlas/water_and_springs.geojson",
                            "/local/atlas/qi_great_wall.geojson",
                            "/local/atlas/ancient_seats.geojson",
                            "/data/heritage_sites.local.json",
                            "/data/historic_maps.local.json",
                            "/local/historic_maps/sample-1833.webp",
                            "/api/health",
                        } if private else set()
                        if private:
                            expected.update("/local/reading/" + name for name in parts)
                        if live:
                            expected.add("/api/ask")
                        self.assertEqual(expected, sensitive)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()

    BROWSER_CHECK = """
(async () => {
  const check = (ok, message) => { if (!ok) throw Error(message); };
  const el = id => document.getElementById(id);
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
  const app = window.ZhangqiuApp, map = window.ZhangqiuSpacetimeMap, rag = window.ZhangqiuRagAssistant;
  try {
    if (location.search.includes("backend=1")) {
      rag.open({question:"示例古村"});
      for (let i = 0; i < 300 && !el("rag-results").textContent.includes("合成服务已收到问题"); i++) await pause(10);
      check(el("rag-dialog").open, "finishing initial data load interrupted the question");
      check(el("rag-results").textContent.includes("合成服务已收到问题"), "pending health probe lost first question");
      await rag.ask("长".repeat(3000));
      check(el("rag-results").textContent.includes("合成请求过长"), "body error disguised as offline search");
      await rag.ask("示例古村");
      check(el("rag-results").textContent.includes("合成服务已收到问题"), "valid question after body error");
      document.documentElement.dataset.bridgeCheck = "ok";
      return;
    }
    for (let i = 0; i < 300 && !(app.state.dataLoaded && el("map-status-line").textContent.includes("4/4")); i++) await pause(10);
    check(app.state.dataLoaded && app.state.eras[0].start_year === -6500, "era validation");
    check(!document.querySelector("em[data-marker]"), "markup reached DOM");
    check(app.state.essays.length === (app.localMode ? 1 : 0), "private reading edition crossed boundary");
    check(app.state.notes.size === (app.localMode ? 1 : 0), "private notes crossed boundary");
    if (app.localMode) {
      window.ZhangqiuChecks.showNote("ZQ-CL-901");
      check(el("note-dialog").open && !document.querySelector("em[data-marker]"), "escaped note preview");
      check(document.querySelectorAll("[data-note-page]").length === 2, "expanded unauthorized pages");
      document.querySelector("[data-note-page]").click();
      check(el("evidence-dialog").open && el("evidence-body").textContent.includes("汇编逻辑第 2 页") &&
            !el("open-page-image"), "note opened the wrong edition");
      el("evidence-dialog").close();
      check(el("note-dialog").open, "lost note while returning from citation");
      el("note-dialog").close();
    }
    check(!app.state.records.has("excluded"), "excluded record is readable");
    check(el("stat-entries").textContent === (app.localMode ? "1" : "0"), "verified stories");
    check(el("place-count").textContent === (app.localMode ? "1" : "0"), "verified places");
    check(el("map-era-stats").textContent.includes(app.localMode ? "已核验 1" : "已核验文献地点 0"), "map statistics");
    const slider = el("map-year-scrubber");
    slider.value = "299"; slider.dispatchEvent(new Event("input", {bubbles:true}));
    check(el("map-year-readout").textContent.includes("公元 220 年"), "last year of segmented era");
    slider.value = "300"; slider.dispatchEvent(new Event("input", {bubbles:true}));
    check(el("map-year-readout").textContent.includes("公元 221 年"), "first year of next era");
    map.setYear(-1);
    map.setYear(0.25);
    check(el("map-year-readout").textContent.includes("公元前 1 年"), "fraction reached timeline");
    map.setYear(1950);
    check(!document.querySelector('.seat-marker[data-feature-key="seat:zq-place-mingshui"]').classList.contains("is-active"), "premature seat");
    map.setEra("all");
    for (let i = 0; i < 120 && !document.querySelector("#layer-hillshade image"); i++) await pause(10);
    const hsBtn = document.querySelector('#map-layer-bar [data-layer="hillshade"]');
    check(Boolean(document.querySelector("#layer-hillshade image")) && hsBtn && !hsBtn.hidden, "hillshade basemap missing");
    check(!el("map-attribution").hidden && el("map-attribution").textContent.includes("SRTM"), "hillshade attribution missing");
    hsBtn.click();
    check(el("layer-hillshade").style.display === "none", "hillshade toggle off failed");
    hsBtn.click();
    check(el("layer-hillshade").style.display !== "none", "hillshade toggle on failed");
    const passX = name => Number(document.querySelector(`#layer-greatwall .wall-pass[data-tip-title="${name}"]`)?.dataset.x);
    check(passX("四界首") < passX("鸡爪顶") && passX("鸡爪顶") < passX("天门关") &&
          passX("天门关") < passX("北门关") && passX("北门关") < passX("锦阳关") &&
          passX("锦阳关") < passX("黄石关"), "Qi Great Wall west-to-east pass order");
    check(getComputedStyle(document.querySelector(".site-header .preview-label")).display !== "none", "mobile preview label hidden");
    const town = document.querySelector('.township-poly[data-feature-key="township:zq-place-mingshui"]');
    const svg = el("spacetime-svg"), vp = el("map-viewport");
    const capture = Element.prototype.setPointerCapture;
    let captured;
    Element.prototype.setPointerCapture = function() { captured = this; };
    const pointer = (target, type, id, x, y) => target.dispatchEvent(new PointerEvent(type,
      { pointerId:id, pointerType:"touch", clientX:x, clientY:y, bubbles:true }));
    pointer(town, "pointerdown", 1, 120, 200);
    check(captured === town, "feature lost pointer capture");
    pointer(svg, "pointerdown", 2, 180, 200);
    pointer(svg, "pointermove", 2, 210, 200);
    const pinched = vp.getAttribute("transform");
    check(pinched.includes("scale(1.5000)"), "pinch zoom");
    pointer(svg, "pointerup", 2, 210, 200);
    pointer(svg, "pointermove", 1, 131, 210);
    check(vp.getAttribute("transform") !== pinched, "remaining finger did not pan");
    pointer(svg, "pointercancel", 1, 131, 210);
    Element.prototype.setPointerCapture = capture;
    el("map-zoom-reset").click();
    town.dispatchEvent(new KeyboardEvent("keydown", {key:"Enter", bubbles:true}));
    check(map.getSelectedPlace()?.category === "township", "keyboard township inspection");
    el("place-inspector-back").click();
    el("map-zoom-in").click();
    el("map-zoom-reset").click();
    if (!app.localMode) {
      const hBtnPub = document.querySelector('#map-layer-bar [data-layer="heritage"]');
      check(hBtnPub && hBtnPub.hidden, "heritage button exposed in public mode");
      const histBtnPub = document.querySelector('#map-layer-bar [data-layer="historic"]');
      check(histBtnPub && histBtnPub.hidden, "historic map button exposed in public mode");
    }
    if (app.localMode) {
      for (let i = 0; i < 120 && document.querySelector('#map-layer-bar [data-layer="heritage"]')?.hidden; i++) await pause(10);
      const hBtn = document.querySelector('#map-layer-bar [data-layer="heritage"]');
      check(hBtn && !hBtn.hidden, "heritage button missing in local mode");
      for (let i = 0; i < 120 && document.querySelector('#map-layer-bar [data-layer="historic"]')?.hidden; i++) await pause(10);
      const histBtn = document.querySelector('#map-layer-bar [data-layer="historic"]');
      check(histBtn && !histBtn.hidden, "historic map button missing in local mode");
      histBtn.click();
      const histImg = document.querySelector('#layer-historic image');
      check(Boolean(histImg) && (histImg.getAttribute("transform") || "").startsWith("matrix("), "historic overlay image missing affine matrix");
      check(!el("historic-map-bar").hidden && el("historic-map-meta").textContent.includes("示意性对位"), "historic bar disclaimer missing");
      el("historic-map-jump-era").click();
      check(el("map-year-readout").textContent.includes("1833"), "historic era jump failed");
      el("map-reset-era").click();
      histBtn.click();
      hBtn.click();
      const hMark = document.querySelector('#layer-heritage .heritage-marker[data-feature-key="heritage:zq-wb-901"]');
      check(Boolean(hMark), "heritage marker did not render");
      pointer(hMark, "pointerdown", 8, 160, 220);
      pointer(hMark, "pointerup", 8, 160, 220);
      hMark.dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: 160, clientY: 220 }));
      check(!el("place-inspector").hidden && el("place-inspector-body").textContent.includes("定位精度"), "heritage inspector missing precision");
      el("place-inspector-back").click();
      hBtn.click();
      const sampleLbl = document.querySelector('.pin-marker[data-feature-key="sample-pin"] .pin-name-label');
      check(Boolean(sampleLbl), "sample pin label missing");
      pointer(sampleLbl, "pointerdown", 7, 150, 220);
      pointer(sampleLbl, "pointerup", 7, 150, 220);
      sampleLbl.dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: 150, clientY: 220 }));
      check(!el("place-inspector").hidden && map.getSelectedPlace()?.place_id === "sample-pin", "direct SVG pin click failed");
      el("place-inspector-back").click();
      map.selectFeature("sample-pin");
      check(map.getSelectedPlace()?.coordinates[0] === 117.6, "draft geometry promoted");
      check(app.visibleStoryEntries().length === 2, "excluded page counted");
      const painted = [];
      const draw = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, ...args) { painted.push(String(text)); return draw.call(this,text,...args); };
      const draft = app.visibleStoryEntries()[0];
      const shared = window.ZhangqiuShareCard;
      shared.openForPlace(map.getSelectedPlace(), [draft], "测试");
      check(painted.some(s => s.includes("本地整理草稿")), "missing draft watermark");
      let copied;
      app.copyText = text => { copied = text; };
      el("share-copy-text-btn").click();
      check(copied.includes("本地整理草稿"), "missing text draft notice");
      el("close-share-dialog").click();
      shared.openForStory({...draft, title:"长标题".repeat(80), entry_id:"a/b".repeat(200)});
      check(painted.some(s => s.endsWith("……")), "long canvas lines");
      let filename;
      document.addEventListener("click", event => {
        if (event.target.download) { event.preventDefault(); filename=event.target.download; }
      }, true);
      el("share-download-btn").click();
      check(/^zhangqiu-[ab]{1,96}[.]png$/.test(filename), "download name");
      CanvasRenderingContext2D.prototype.fillText = draw;
      el("close-share-dialog").click();
    }
    rag.open({autoSubmit:false});
    await rag.ask("火星卫星轨道", {placeName:"示例古村"});
    check(el("rag-results").textContent.includes("严格拒答"), "question independent of place filter");
    if (app.localMode) {
      await rag.ask("林甲和林乙见过面吗");
      check(el("rag-results").textContent.includes("严格拒答"), "stitched unrelated cards into a relationship");
      await rag.ask("分别介绍林甲和林乙");
      check(el("rag-results").textContent.includes("命中知识卡"), "explicit separate accounts were lost");
      await rag.ask("示例古村");
      check(el("rag-results").textContent.includes("命中知识卡"), "static fallback failed");
      check(!document.querySelector("em[data-marker]"), "evidence became markup");
    }
    el("close-rag-dialog").click();
    el("open-lookup").click();
    el("lookup-input").value = "示例古村";
    el("lookup-input").dispatchEvent(new Event("input"));
    check(Boolean(el("lookup-list").children.length) === app.localMode, "lookup revealed a hidden draft");
    check(!document.querySelector("em[data-marker]"), "unescaped lookup suggestions");
    el("lookup-dialog").close();
    if (app.localMode) {
      app.showStory("test-essay");
      check(location.hash === "#read?id=test-essay" && !el("view-read").hidden, "reader deep link");
      const cite = document.querySelector(".rd-summary .rd-cite-btn");
      check(cite?.textContent === "[1]" && cite.title.includes("汇编逻辑第 3 页"), "logical citations or note order");
      check(!document.querySelector("em[data-marker]"), "reader markup injection");
      document.querySelector(".rd-btn[aria-pressed]").click();
      const offset = () => document.querySelectorAll(".rd-prose p")[5].getBoundingClientRect().top
        - document.querySelector(".rd-toolbar").offsetHeight;
      window.scrollBy({top:offset()-12,behavior:"instant"});
      await pause(60);
      location.hash = "shelf";
      await pause(40);
      check(el("saved-list").textContent.includes("示例专题"), "bookmark navigation");
      check(el("recent-list").textContent.includes("接着读"), "lost reading position");
      el("saved-list").querySelector("[data-read]").click();
      await pause(60);
      check(Math.abs(offset() - 12) < 4, "bookmark did not return to paragraph");
      location.hash = "shelf";
      await pause(60);
      el("clear-recent").click();
      check(el("recent-section").hidden && el("saved-list").textContent.includes("示例专题"), "cleared saved book with progress");
    }
    const ruler = window.ZhangqiuRuler;
    const synthetic = [
      {place_id: "a", coordinates: [117, 36.7], terms: ["甲地", "旧城"]},
      {place_id: "b", coordinates: [117, 36.8], terms: ["乙地"]},
      {place_id: "c", coordinates: [117.5, 36.8], terms: ["丙地", "旧城"]}
    ];
    const hit = ruler.question("从甲地到乙地有多远？", synthetic);
    check(hit?.km > 11.11 && hit.km < 11.13, "distance units");
    for (const q of ["旧城到乙地多远", "甲地到乙地开车多少公里", "甲地和乙地的来历", "甲地到甲地有多远"]) {
      check(!ruler.question(q, synthetic), "unreliable distance for " + q);
    }
    location.hash = "map?place=seat:zq-place-chengziya&to=seat:zq-place-dongpingling";
    await pause(40);
    check(!el("distance-caption").hidden && document.querySelectorAll(".comparison-point").length === 2,
          "lost two-point distance on deep link");
    document.querySelector("#measure-picker [data-swap]").click();
    check(map.getSelectedPlace()?.place_id === "zq-place-dongpingling", "distance endpoints did not swap");
    document.querySelector("#measure-picker [data-clear]").click();
    check(el("distance-caption").hidden && !location.hash.includes("to="), "stale distance");
    location.hash = "map?walk=seats&step=2";
    await pause(40);
    check(map.getSelectedPlace()?.place_id === "zq-place-dongpingling", "tour step link");
    check(el("layer-journey").querySelectorAll(".walk-marker").length === 5, "tour coordinates");
    el("walk-next").click();
    check(location.hash.includes("step=3") && map.getSelectedPlace()?.place_id === "zq-place-xiuhui", "tour next");
    if (app.localMode) {
      location.hash = "map?place=heritage%3Azq-wb-901&year=1833&overlay=sample-1833&split=38&opacity=45";
      await pause(40);
      check(map.getSelectedPlace()?.name === "示例文保古迹", "heritage link");
      check(!el("historic-divider").hidden && el("historic-split").value === "38" &&
            el("historic-map-opacity").value === "45", "lost comparison link");
    }
    location.hash = "sources";
    await pause(30);
    check(getComputedStyle(el("source-grid")).gridTemplateColumns.trim().split(/\\s+/).length === 1, "mobile sources not single column");
    location.hash = "map";
    await pause(30);
    map.setEra("contemporary");
    el("map-play-btn").click();
    check(el("map-play-btn").getAttribute("aria-pressed") === "true", "last-era playback");
    rag.open({autoSubmit:false});
    check(el("rag-dialog").open, "rag dialog did not open");
    location.hash = "stories";
    await pause(30);
    check(!el("rag-dialog").open, "dialog stayed open on view switch");
    check(document.querySelector("#view-stories .story-controls").hidden === !app.localMode, "empty stories controls visibility");
    check(el("map-play-btn").getAttribute("aria-pressed") === "false", "route timer cleanup");
    const stopped = el("map-era-title").textContent;
    await pause(2500);
    check(el("map-era-title").textContent === stopped && location.hash === "#stories", "timer advanced hidden map");
    document.documentElement.dataset.bridgeCheck = "ok";
  } catch (error) { document.documentElement.dataset.bridgeCheck = error.message; }
})();
"""


if __name__ == "__main__":
    unittest.main()
