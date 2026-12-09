from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_public  # noqa: E402
import georef_historic_map as GEO  # noqa: E402


class GeorefHistoricMapTests(unittest.TestCase):
    def test_synthetic_gcps_recover_exact_affine_north_up(self) -> None:
        # True affine (svg_column_order): lon = a*x + c*y + e, lat = b*x + d*y + f
        true_aff = [0.00025, 0.00001, -0.00002, -0.00030, 117.20, 37.05]
        pixels = [
            [100, 100],
            [1500, 120],
            [200, 950],
            [1450, 980],
            [820, 510],
            [600, 320],
            [1100, 740],
        ]
        gcps = []
        for idx, (px, py) in enumerate(pixels):
            lon, lat = GEO.apply_affine(true_aff, px, py)
            gcps.append({"pixel": [px, py], "place_id": f"zq-place-p{idx}", "lon": lon, "lat": lat, "note": f"p{idx}"})

        fit = GEO.fit_affine_lsq(gcps)
        self.assertLess(fit["rmse_km"], 1e-6)
        self.assertEqual(fit["gcp_count"], 7)
        self.assertEqual(fit["outliers"], [])
        for got, exp in zip(fit["affine"], true_aff):
            self.assertAlmostEqual(got, exp, places=8)

    def test_synthetic_gcps_recover_rotated_south_up_affine(self) -> None:
        # South-up, East-left map (180-degree rotation: a < 0, d > 0)
        true_aff = [-0.00020, 0.000015, 0.00001, 0.00022, 117.75, 36.42]
        pixels = [
            [200, 200],
            [1900, 250],
            [300, 2100],
            [1850, 2000],
            [1000, 1150],
            [750, 650],
        ]
        gcps = []
        for idx, (px, py) in enumerate(pixels):
            lon, lat = GEO.apply_affine(true_aff, px, py)
            gcps.append({"pixel": [px, py], "place_id": f"zq-place-s{idx}", "lon": lon, "lat": lat})

        fit = GEO.fit_affine_lsq(gcps)
        self.assertLess(fit["rmse_km"], 1e-6)
        for got, exp in zip(fit["affine"], true_aff):
            self.assertAlmostEqual(got, exp, places=8)

    def test_pixel_scale_adjusts_affine_for_resized_webp(self) -> None:
        true_aff = [0.0002, 0.0, 0.0, -0.0002, 117.30, 36.95]
        pixels = [[0, 0], [2000, 0], [0, 2000], [2000, 2000], [1000, 1000], [500, 1500]]
        gcps = [
            {"pixel": [x, y], "place_id": f"p{i}", "lon": GEO.apply_affine(true_aff, x, y)[0], "lat": GEO.apply_affine(true_aff, x, y)[1]}
            for i, (x, y) in enumerate(pixels)
        ]
        fit_half = GEO.fit_affine_lsq(gcps, pixel_scale_x=0.5, pixel_scale_y=0.5)
        self.assertLess(fit_half["rmse_km"], 1e-6)
        self.assertAlmostEqual(fit_half["affine"][0], true_aff[0] * 2.0, places=8)
        self.assertAlmostEqual(fit_half["affine"][3], true_aff[3] * 2.0, places=8)
        self.assertAlmostEqual(fit_half["affine"][4], true_aff[4], places=8)

    def test_outlier_detection_flags_extreme_gcp(self) -> None:
        true_aff = [0.00025, 0.0, 0.0, -0.00025, 117.25, 37.00]
        # 14 exact points + 1 severely mis-clicked outlier
        pixels = [
            [100, 100], [400, 100], [800, 100], [1200, 100], [1500, 100],
            [100, 500], [800, 500], [1500, 500],
            [100, 900], [400, 900], [800, 900], [1200, 900], [1500, 900],
            [600, 300],
        ]
        gcps = [
            {"pixel": [x, y], "place_id": f"p{i}", "lon": GEO.apply_affine(true_aff, x, y)[0], "lat": GEO.apply_affine(true_aff, x, y)[1]}
            for i, (x, y) in enumerate(pixels)
        ]
        # Add 15th point shifted by ~0.5 deg (~55 km)
        bx, by = 1000, 600
        blon, blat = GEO.apply_affine(true_aff, bx, by)
        gcps.append({"pixel": [bx, by], "place_id": "bad-gcp", "lon": blon + 0.5, "lat": blat - 0.5})
        fit = GEO.fit_affine_lsq(gcps)
        self.assertGreaterEqual(len(fit["outliers"]), 1)
        self.assertEqual(fit["outliers"][0]["place_id"], "bad-gcp")

    def test_manifest_schema_validation(self) -> None:
        valid = {
            "schema_version": 1,
            "maps": [
                {
                    "map_id": "daoguang-1833-jiangyu",
                    "title": "道光《章邱县志》今治疆域图（1833）",
                    "source_id": "ZQ-S098",
                    "pdf_page": 18,
                    "era_year": 1833,
                    "image": "local/historic_maps/daoguang-1833-jiangyu.webp",
                    "affine": [0.0002, 0.0, 0.0, -0.0002, 117.2, 37.0],
                    "rmse_km": 4.8,
                    "gcp_count": 10,
                    "license_note": GEO.DEFAULT_LICENSE_NOTE,
                }
            ],
        }
        self.assertEqual(GEO.validate_manifest(valid), [])

        bad = json.loads(json.dumps(valid))
        bad["maps"][0]["image"] = "layers/leaked.webp"
        bad["maps"][0]["gcp_count"] = 4
        bad["maps"][0]["era_year"] = 0
        errs = GEO.validate_manifest(bad)
        self.assertTrue(any("local/historic_maps/" in e for e in errs))
        self.assertTrue(any("gcp_count" in e for e in errs))
        self.assertTrue(any("era_year" in e for e in errs))

    def test_collect_public_files_excludes_historic_maps_and_site_local(self) -> None:
        public_files = build_public.collect_public_files(ROOT / "site")
        for rel in public_files:
            self.assertNotIn("historic_maps", rel)
            self.assertFalse(rel.startswith("local/"), f"site/local leaked into public build: {rel}")
            self.assertNotIn(".local.", rel)


if __name__ == "__main__":
    unittest.main()
