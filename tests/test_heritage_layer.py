"""Unit tests for Phase A1/A2/A5 local-only heritage sites layer builder and boundary checks."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

BHL_SPEC = importlib.util.spec_from_file_location("build_heritage_layer", SCRIPTS_DIR / "build_heritage_layer.py")
BHL = importlib.util.module_from_spec(BHL_SPEC)
assert BHL_SPEC and BHL_SPEC.loader
BHL_SPEC.loader.exec_module(BHL)

BP_SPEC = importlib.util.spec_from_file_location("build_public", SCRIPTS_DIR / "build_public.py")
BP = importlib.util.module_from_spec(BP_SPEC)
assert BP_SPEC and BP_SPEC.loader
BP_SPEC.loader.exec_module(BP)

FIXTURE = ROOT / "tests" / "fixtures" / "heritage_sample.json"


class HeritageLayerTests(unittest.TestCase):
    def test_schema_levels_precisions_and_bounds_on_fixture(self) -> None:
        fc, errors, diag = BHL.build_heritage_layer(
            input_json=FIXTURE,
            overrides_jsonl=None,
            gazetteer_jsonl=None,
            entries_json=None,
        )
        self.assertEqual([], errors)
        self.assertEqual("FeatureCollection", fc["type"])
        self.assertEqual(7, len(fc["features"]))
        self.assertEqual(5, diag["with_coordinates"])
        self.assertEqual(2, diag["without_coordinates"])
        west, east, south, north = BHL.ZHANGQIU_WGS84_BOUNDS

        ids = [f["properties"]["heritage_id"] for f in fc["features"]]
        self.assertEqual(["zq-wb-001", "zq-wb-002", "zq-wb-003", "zq-wb-004", "zq-wb-005", "zq-wb-006", "zq-wb-x1"], ids)

        for feat in fc["features"]:
            p = feat["properties"]
            self.assertIn(p["level"], BHL.ALLOWED_LEVELS)
            if p["place_id"] is not None:
                self.assertIsNone(BHL.NUMERIC_C_ID_RE.match(p["place_id"]))
            if feat["geometry"] is not None:
                lon, lat = feat["geometry"]["coordinates"]
                self.assertTrue(west <= lon <= east and south <= lat <= north)
                self.assertIn(p["coord_precision"], BHL.ALLOWED_PRECISIONS)
                self.assertTrue(p["coord_evidence"])
            else:
                self.assertIsNone(p["coord_precision"])

    def test_era_range_parsing(self) -> None:
        self.assertEqual((-6500, -1900), BHL.parse_era_range("后李、龙山"))
        self.assertEqual((-770, -221), BHL.parse_era_range("春秋、战国"))
        self.assertEqual((1945, 1953), BHL.parse_era_range("1945至1953年"))
        self.assertEqual((1368, 1911), BHL.parse_era_range("明清"))
        self.assertEqual((None, None), BHL.parse_era_range("时代不详"))

    def test_overrides_applied_and_evidence_required(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-hb-ov-") as td:
            ov = Path(td) / "overrides.jsonl"
            ov.write_text(
                json.dumps(
                    {
                        "heritage_id": "zq-wb-005",
                        "name": "测试县委旧址",
                        "coordinates": [117.464361, 36.630786],
                        "crs": "WGS84",
                        "precision": "exact_site",
                        "evidence": "osm:node/6793109361 | 测试核验",
                        "checked_on": "2026-12-09",
                    },
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            fc, errors, diag = BHL.build_heritage_layer(
                input_json=FIXTURE,
                overrides_jsonl=ov,
                gazetteer_jsonl=None,
                entries_json=None,
            )
            self.assertEqual([], errors)
            self.assertEqual(1, diag["overrides_applied"])
            f5 = next(f for f in fc["features"] if f["properties"]["heritage_id"] == "zq-wb-005")
            self.assertEqual("exact_site", f5["properties"]["coord_precision"])
            self.assertEqual([117.464361, 36.630786], f5["geometry"]["coordinates"])

            # Reject override missing non-empty evidence
            bad_ov = Path(td) / "bad_overrides.jsonl"
            bad_ov.write_text(
                json.dumps(
                    {
                        "heritage_id": "zq-wb-005",
                        "name": "测试县委旧址",
                        "coordinates": [117.464361, 36.630786],
                        "crs": "WGS84",
                        "precision": "exact_site",
                        "evidence": "   ",
                    },
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            _, bad_errors, _ = BHL.build_heritage_layer(
                input_json=FIXTURE,
                overrides_jsonl=bad_ov,
                gazetteer_jsonl=None,
                entries_json=None,
            )
            self.assertTrue(any("evidence" in e for e in bad_errors), bad_errors)

    def test_overlap_groups_and_linking(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-hb-link-") as td:
            entries_path = Path(td) / "entries.local.json"
            entries_path.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "entry_id": "e-match",
                                "title": "测试古村祠堂纪事",
                                "summary": "记官庄朱家峪测试古村祠堂。",
                                "places": [{"place_id": "zq-place-zhujiayu", "name": "朱家峪"}],
                            },
                            {
                                "entry_id": "e-same-place-no-mention",
                                "title": "朱家峪村落一般概况",
                                "summary": "未提及祠堂二字。",
                                "places": [{"place_id": "zq-place-zhujiayu", "name": "朱家峪"}],
                            },
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            fc, errors, diag = BHL.build_heritage_layer(
                input_json=FIXTURE,
                overrides_jsonl=None,
                gazetteer_jsonl=None,
                entries_json=entries_path,
            )
            self.assertEqual([], errors)
            self.assertEqual(1, len(diag["overlap_groups"]))
            self.assertEqual(2, diag["overlap_groups"][0]["count"])
            f3 = next(f for f in fc["features"] if f["properties"]["heritage_id"] == "zq-wb-003")
            self.assertEqual(["e-match"], f3["properties"]["linked_entry_ids"])
            self.assertEqual(1, f3["properties"]["linked_entry_count"])

    def test_public_build_never_includes_heritage_sites(self) -> None:
        files = BP.collect_public_files(ROOT / "site")
        self.assertFalse(any("heritage_sites" in k or "heritage" in k for k in files.keys()))

    def test_check_cli_rejects_out_of_bounds_coordinates(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-hb-oob-") as td:
            bad = json.loads(FIXTURE.read_text(encoding="utf-8"))
            bad["records"][0]["lon_wgs84"] = 110.0
            bad_path = Path(td) / "bad_wenbao.json"
            bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            rc = BHL.main(["--input", str(bad_path), "--overrides", str(Path(td) / "none.jsonl"), "--check"])
            self.assertNotEqual(0, rc)

    def test_district_polygon_guard_rejects_neighbor_county_and_allows_edge_tolerance(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-hb-dist-") as td:
            # Point in neighboring Jiyang inside WGS84 bbox but >2 km outside townships polygon (12.85 km)
            outside = json.loads(FIXTURE.read_text(encoding="utf-8"))
            outside["records"][0]["lon_wgs84"] = 117.16
            outside["records"][0]["lat_wgs84"] = 37.16
            outside_path = Path(td) / "outside_district.json"
            outside_path.write_text(json.dumps(outside, ensure_ascii=False), encoding="utf-8")
            rc = BHL.main(["--input", str(outside_path), "--overrides", str(Path(td) / "none.jsonl"), "--check"])
            self.assertNotEqual(0, rc)

            # Point ~1 km outside simplified townships boundary must pass within 2 km tolerance
            near_edge = json.loads(FIXTURE.read_text(encoding="utf-8"))
            near_edge["records"][0]["lon_wgs84"] = 117.220
            near_edge["records"][0]["lat_wgs84"] = 36.885
            near_path = Path(td) / "near_edge.json"
            near_path.write_text(json.dumps(near_edge, ensure_ascii=False), encoding="utf-8")
            rc_near = BHL.main(["--input", str(near_path), "--overrides", str(Path(td) / "none.jsonl"), "--check"])
            self.assertEqual(0, rc_near)


if __name__ == "__main__":
    unittest.main()
