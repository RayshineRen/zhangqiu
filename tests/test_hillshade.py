"""Offline unit tests for Phase A0 SRTM/AWS Terrain Tiles hillshade builder and public gates."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

HS_SPEC = importlib.util.spec_from_file_location("build_hillshade", SCRIPTS_DIR / "build_hillshade.py")
HS = importlib.util.module_from_spec(HS_SPEC)
assert HS_SPEC and HS_SPEC.loader
HS_SPEC.loader.exec_module(HS)

BP_SPEC = importlib.util.spec_from_file_location("build_public", SCRIPTS_DIR / "build_public.py")
BP = importlib.util.module_from_spec(BP_SPEC)
assert BP_SPEC and BP_SPEC.loader
BP_SPEC.loader.exec_module(BP)


class HillshadeBuilderTests(unittest.TestCase):
    def test_terrarium_decode_accuracy(self) -> None:
        # elevation = R*256 + G + B/256 - 32768
        # Sea level (0 m): 32768 = 128*256 + 0 + 0
        # 500.5 m: 33268.5 = 129*256 + 244 + 128/256
        # -10.25 m: 32757.75 = 127*256 + 245 + 192/256
        rgb = np.array(
            [[[128, 0, 0], [129, 244, 128], [127, 245, 192]]],
            dtype=np.uint8,
        )
        elev = HS.decode_terrarium_rgb(rgb)
        self.assertAlmostEqual(0.0, float(elev[0, 0]), places=6)
        self.assertAlmostEqual(500.5, float(elev[0, 1]), places=6)
        self.assertAlmostEqual(-10.25, float(elev[0, 2]), places=6)

    def test_horn_hillshade_flat_uniform_and_se_darker_than_nw(self) -> None:
        bbox = (117.30, 117.50, 36.50, 36.70)
        flat = np.full((64, 64), 100.0, dtype=np.float64)
        illum_flat = HS.compute_hillshade_horn(flat, bbox, azimuth=315.0, altitude=45.0, z_factor=1.5)
        self.assertAlmostEqual(float(illum_flat.min()), float(illum_flat.max()), places=6)
        self.assertAlmostEqual(float(np.sin(np.radians(45.0))), float(illum_flat[32, 32]), places=6)

        # Row index increases southward; col index increases eastward.
        rows, cols = np.mgrid[0:64, 0:64]
        # SE-facing slope: highest at NW (row=0, col=0), drops toward SE (row=63, col=63).
        dem_se = 1000.0 - 15.0 * rows - 15.0 * cols
        # NW-facing slope: lowest at NW (row=0, col=0), rises toward SE (row=63, col=63).
        dem_nw = 100.0 + 15.0 * rows + 15.0 * cols
        illum_se = HS.compute_hillshade_horn(dem_se, bbox, azimuth=315.0, altitude=45.0, z_factor=1.5)
        illum_nw = HS.compute_hillshade_horn(dem_nw, bbox, azimuth=315.0, altitude=45.0, z_factor=1.5)
        self.assertLess(float(illum_se[32, 32]), float(illum_nw[32, 32]))
        self.assertLess(float(illum_se[32, 32]), float(illum_flat[32, 32]))
        self.assertGreater(float(illum_nw[32, 32]), float(illum_flat[32, 32]))

    def test_resampled_corners_match_bbox(self) -> None:
        bbox = (117.20, 117.60, 36.40, 37.00)
        zoom = 10
        x0, x1, y0, y1 = HS.tile_range_for_bbox(bbox, zoom)
        mh = (y1 - y0 + 1) * 256
        mw = (x1 - x0 + 1) * 256
        mosaic = np.zeros((mh, mw), dtype=np.float64)
        dem, lons, lats = HS.resample_mercator_to_linear_lonlat(mosaic, x0, y0, zoom, bbox, width=120)
        self.assertEqual((HS.compute_output_height(120, bbox), 120), dem.shape)
        self.assertAlmostEqual(bbox[0], float(lons[0]), places=6)
        self.assertAlmostEqual(bbox[1], float(lons[-1]), places=6)
        self.assertAlmostEqual(bbox[3], float(lats[0]), places=6)
        self.assertAlmostEqual(bbox[2], float(lats[-1]), places=6)

    def test_offline_missing_tiles_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-hs-offline-") as td:
            root = Path(td)
            rc = HS.main(
                [
                    "--bbox", "117.40,117.45,36.60,36.65",
                    "--zoom", "12",
                    "--width", "128",
                    "--cache-dir", str(root / "empty_cache"),
                    "--output-webp", str(root / "hillshade.webp"),
                    "--output-json", str(root / "hillshade.json"),
                    "--offline",
                ]
            )
            self.assertNotEqual(0, rc)

    def test_public_site_includes_hillshade_assets(self) -> None:
        files = BP.collect_public_files(ROOT / "site")
        self.assertIn("layers/hillshade.webp", files)
        self.assertIn("layers/hillshade.json", files)
        self.assertLessEqual(len(files["layers/hillshade.webp"]), BP.MAX_PUBLIC_FILE_BYTES)
        self.assertEqual(b"RIFF", files["layers/hillshade.webp"][:4])
        self.assertEqual(b"WEBP", files["layers/hillshade.webp"][8:12])

    def test_public_build_rejects_oversized_webp_or_missing_attribution(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zq-hs-pub-") as td:
            site = Path(td) / "site"
            (site / "data").mkdir(parents=True)
            (site / "layers").mkdir(parents=True)
            (site / "index.html").write_text("<!doctype html>", encoding="utf-8")
            (site / "styles.css").write_text("body{}", encoding="utf-8")
            (site / "app.js").write_text("console.log(1);", encoding="utf-8")
            (site / "data" / "catalog.json").write_text(
                json.dumps({"schema_version": 1, "sources": []}), encoding="utf-8"
            )
            (site / "data" / "entries.json").write_text(
                json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8"
            )
            valid_webp = b"RIFF\x14\x00\x00\x00WEBPVP8 \x00\x00\x00\x00"
            valid_meta = {
                "schema_version": 1,
                "bounds": {"minLon": 117.13, "maxLon": 117.77, "minLat": 36.34, "maxLat": 37.22},
                "projection": "linear-lonlat-cos(REF_LAT)",
                "ref_lat_deg": 36.72,
                "width": 1600,
                "height": 2746,
                "source": "AWS Terrain Tiles (terrarium, z12)",
                "attribution": HS.DEFAULT_ATTRIBUTION,
                "params": {"azimuth": 315, "altitude": 45, "z_factor": 1.5},
            }

            # Missing attribution rejected
            bad_meta = dict(valid_meta, attribution="   ")
            (site / "layers" / "hillshade.json").write_text(json.dumps(bad_meta), encoding="utf-8")
            (site / "layers" / "hillshade.webp").write_bytes(valid_webp)
            with self.assertRaisesRegex(ValueError, "attribution"):
                BP.collect_public_files(site)

            # Oversized webp (> 512 KiB) rejected
            (site / "layers" / "hillshade.json").write_text(json.dumps(valid_meta), encoding="utf-8")
            (site / "layers" / "hillshade.webp").write_bytes(valid_webp + b"\x00" * (BP.MAX_PUBLIC_FILE_BYTES + 1))
            with self.assertRaisesRegex(ValueError, "size cap"):
                BP.collect_public_files(site)


if __name__ == "__main__":
    unittest.main()
