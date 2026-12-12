"""Unit and end-to-end tests for the AI Zhangqiu first-hand photo archive pipeline."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import random
import sys
import tempfile
import threading
import unittest
import urllib.request
import zipfile

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_public  # noqa: E402
import check_repo_boundary  # noqa: E402
import curate_canonical_entries  # noqa: E402
import manage_photos  # noqa: E402
import merge_entry_shards  # noqa: E402
import serve_local_rag  # noqa: E402
import validate_public  # noqa: E402


def _make_textured_image(width: int, height: int, seed: int) -> Image.Image:
    rng = random.Random(seed)
    img = Image.new("RGB", (width, height))
    # Build deterministic textured stripes/blocks so WebP compression has realistic entropy
    pixels = []
    for y in range(height):
        base_r = (y * 3 + seed * 17) % 256
        for x in range(width):
            r = (base_r + (x // 4) + rng.randint(0, 12)) % 256
            g = ((x * 2 + seed * 31) % 256 + rng.randint(0, 12)) % 256
            b = ((x + y + seed * 53) % 256 + rng.randint(0, 12)) % 256
            pixels.append((r, g, b))
    img.putdata(pixels)
    return img


def _save_jpeg_with_exif(
    path: Path,
    *,
    width: int = 800,
    height: int = 600,
    seed: int = 1,
    datetime_original: str | None = None,
    orientation: int | None = None,
    gps_lon_lat: tuple[float, float] | None = None,
    make: str | None = None,
    model: str | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = _make_textured_image(width, height, seed)
    exif = img.getexif()
    if make:
        exif[manage_photos.EXIF_TAG_MAKE] = make
    if model:
        exif[manage_photos.EXIF_TAG_MODEL] = model
    if orientation is not None:
        exif[manage_photos.EXIF_TAG_ORIENTATION] = orientation
    if datetime_original:
        exif[manage_photos.EXIF_TAG_DATETIME] = datetime_original
        exif.get_ifd(manage_photos.EXIF_IFD_TAG)[manage_photos.EXIF_TAG_DATETIME_ORIGINAL] = datetime_original
    if gps_lon_lat is not None:
        lon, lat = gps_lon_lat
        def _to_dms(val: float) -> tuple[IFDRational, IFDRational, IFDRational]:
            a = abs(val)
            d = int(a)
            m = int((a - d) * 60)
            s = int(round(((a - d) * 60 - m) * 60 * 100))
            return (IFDRational(d, 1), IFDRational(m, 1), IFDRational(s, 100))

        gps_ifd = exif.get_ifd(manage_photos.GPS_IFD_TAG)
        gps_ifd[manage_photos.GPS_TAG_LAT_REF] = "N" if lat >= 0 else "S"
        gps_ifd[manage_photos.GPS_TAG_LAT] = _to_dms(lat)
        gps_ifd[manage_photos.GPS_TAG_LON_REF] = "E" if lon >= 0 else "W"
        gps_ifd[manage_photos.GPS_TAG_LON] = _to_dms(lon)

    img.save(path, format="JPEG", quality=92, exif=exif.tobytes())


class PhotoPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-photos-test-")
        self.root = Path(self.tmp.name)
        self.source_dir = self.root / "source_photos"
        self.photos_dir = self.root / "data" / "private" / "photos"
        self.site_dir = self.root / "site"
        (self.site_dir / "data").mkdir(parents=True)
        (self.site_dir / "index.html").write_text("<!doctype html>", encoding="utf-8")
        (self.site_dir / "styles.css").write_text("body{}", encoding="utf-8")
        (self.site_dir / "app.js").write_text("console.log(1);", encoding="utf-8")

        self.entries_local_path = self.site_dir / "data" / "entries.local.json"
        self.sample_entries = {
            "schema_version": 1,
            "entries": [
                {
                    "entry_id": "mingshui-baimaiquan-overview",
                    "title": "明水百脉泉与小泉城格局",
                    "summary": "百脉泉群位于明水，1958年后明水成为章丘县治所。",
                    "type": "自然地理",
                    "record_type": "historical_record",
                    "status": "draft",
                    "verification_status": "source_checked",
                    "time_label": "1958—1994年",
                    "start_year": 1958,
                    "end_year": 1994,
                    "time_precision": "range",
                    "place_names": ["明水", "百脉泉"],
                    "canonical_places": ["明水", "百脉泉"],
                    "places": [
                        {
                            "place_id": "zq-place-mingshui",
                            "name": "明水",
                            "coordinates": [117.523, 36.716],
                            "crs": "WGS84",
                            "precision": "township_center",
                            "evidence": "test",
                        }
                    ],
                    "citations": [{"source_id": "ZQ-S001", "physical_page": 10}],
                    "uncertainties": ["test draft"],
                },
                {
                    "entry_id": "xiuhui-old-city-gate",
                    "title": "绣惠老县城城门与城池沿革",
                    "summary": "绣惠自宋至1958年为章丘老县城驻地。",
                    "type": "古迹城池",
                    "record_type": "historical_record",
                    "status": "draft",
                    "verification_status": "source_checked",
                    "time_label": "明清至1958年",
                    "start_year": 1368,
                    "end_year": 1958,
                    "time_precision": "range",
                    "place_names": ["绣惠", "章丘老城"],
                    "canonical_places": ["绣惠"],
                    "places": [
                        {
                            "place_id": "zq-place-xiuhui",
                            "name": "绣惠",
                            "coordinates": [117.468, 36.797],
                            "crs": "WGS84",
                            "precision": "township_center",
                            "evidence": "test",
                        }
                    ],
                    "citations": [{"source_id": "ZQ-S001", "physical_page": 20}],
                    "uncertainties": ["test draft"],
                },
            ],
        }
        self.entries_local_path.write_text(
            json.dumps(self.sample_entries, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_scan_dedup_exif_gps_takeout_pairing_and_idempotency(self) -> None:
        # 1. Photo with EXIF DateTime + Orientation=6 + GPS near Mingshui
        p1 = self.source_dir / "IMG_1994_mingshui.jpg"
        _save_jpeg_with_exif(
            p1,
            width=900,
            height=600,
            seed=11,
            datetime_original="1994:05:18 10:20:30",
            orientation=6,
            gps_lon_lat=(117.5232, 36.7161),
            make="Canon",
            model="Canon EOS 500",
        )
        # Exact byte duplicate under a different name
        p1_dup = self.source_dir / "zzz_copy_of_mingshui.jpg"
        p1_dup.write_bytes(p1.read_bytes())

        # 2. Paper old photo front/back pair + Google Photos Takeout sidecar on front
        p_front = self.source_dir / "xiuhui_gate_front.jpg"
        p_back = self.source_dir / "xiuhui_gate_back.jpg"
        _save_jpeg_with_exif(p_front, width=640, height=480, seed=22)
        _save_jpeg_with_exif(p_back, width=640, height=480, seed=33)
        sidecar = self.source_dir / "xiuhui_gate_front.jpg.supplemental-metadata.json"
        sidecar.write_text(
            json.dumps(
                {
                    "title": "xiuhui_gate_front.jpg",
                    "description": "绣惠老城南门老照片翻拍",
                    "photoTakenTime": {"timestamp": "788918400"},  # 1995-01-01 UTC
                    "geoDataExif": {"latitude": 36.8121, "longitude": 117.4841},
                    "people": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 3. CJK front/back pair without separator + Takeout people privacy flag
        p_cjk_f = self.source_dir / "家庭合影正.jpg"
        p_cjk_b = self.source_dir / "家庭合影背.jpg"
        _save_jpeg_with_exif(p_cjk_f, width=500, height=400, seed=44)
        _save_jpeg_with_exif(p_cjk_b, width=500, height=400, seed=55)
        (self.source_dir / "家庭合影正.jpg.json").write_text(
            json.dumps({"people": [{"name": "FamilyMember"}]}),
            encoding="utf-8",
        )

        # 4. Unsupported camera RAW file should be reported cleanly, not crash
        (self.source_dir / "raw_shot.dng").write_bytes(b"fake-dng")

        res1 = manage_photos.scan_photos(
            source_spec=str(self.source_dir),
            photos_dir=self.photos_dir,
            entries_path=self.entries_local_path,
        )
        self.assertEqual("google_photos_takeout", res1["source_origin"])
        self.assertEqual(5, res1["newly_added"])
        self.assertEqual(5, res1["total_records"])
        self.assertEqual(1, res1["exact_duplicates_skipped"])
        self.assertEqual(["raw_shot.dng"], res1["unsupported_raw_files"])
        self.assertEqual(2, res1["front_back_pairs_detected"])

        manifest_path = self.photos_dir / "photo_manifest.jsonl"
        records = manage_photos.load_manifest(manifest_path)
        by_name = {r["original_filename"]: r for r in records}

        # Check EXIF GPS + orientation + dedup tracking
        rec_ms = by_name["IMG_1994_mingshui.jpg"]
        self.assertEqual(1994, rec_ms["captured_year"])
        self.assertEqual("exif", rec_ms["time_basis"])
        self.assertEqual(6, rec_ms["exif_orientation"])
        self.assertEqual("zq-place-mingshui", rec_ms["place_id"])
        self.assertIn("zzz_copy_of_mingshui.jpg", rec_ms["duplicate_rel_paths"])
        self.assertEqual(manage_photos.DEFAULT_LICENSE, rec_ms["license"])
        self.assertIn("rayshine", rec_ms["attribution"])
        self.assertIn("mingshui-baimaiquan-overview", rec_ms["candidate_entry_ids"])

        # Check front/back pairing & Takeout sidecar
        rec_xf = by_name["xiuhui_gate_front.jpg"]
        rec_xb = by_name["xiuhui_gate_back.jpg"]
        self.assertEqual("front", rec_xf["side"])
        self.assertEqual("back", rec_xb["side"])
        self.assertEqual(rec_xb["asset_id"], rec_xf["paired_asset_id"])
        self.assertEqual(rec_xf["asset_id"], rec_xb["paired_asset_id"])
        self.assertEqual("not_cleared", rec_xb["public_status_suggestion"])
        self.assertEqual("takeout_metadata", rec_xf["time_basis"])
        self.assertEqual(1995, rec_xf["captured_year"])
        self.assertEqual("zq-place-xiuhui", rec_xf["place_id"])

        # Check CJK pair & privacy portrait detection
        rec_fam_f = by_name["家庭合影正.jpg"]
        rec_fam_b = by_name["家庭合影背.jpg"]
        self.assertTrue(rec_fam_f["has_identifiable_portraits"])
        self.assertEqual(rec_fam_b["asset_id"], rec_fam_f["paired_asset_id"])

        # Re-scanning is 100% idempotent
        res2 = manage_photos.scan_photos(
            source_spec=str(self.source_dir),
            photos_dir=self.photos_dir,
            entries_path=self.entries_local_path,
        )
        self.assertEqual(0, res2["newly_added"])
        self.assertEqual(5, res2["total_records"])

    def test_takeout_zip_scan_and_dating_anchors(self) -> None:
        zip_path = self.root / "takeout-zhangqiu.zip"
        img_path = self.root / "temp_street.jpg"
        _save_jpeg_with_exif(img_path, width=480, height=360, seed=77)
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.write(img_path, "Takeout/Google Photos/1990_章丘县百脉泉/street.jpg")
            zf.writestr(
                "Takeout/Google Photos/1990_章丘县百脉泉/street.jpg.supplemental-metadata.json",
                json.dumps({"description": "章丘县明水汇泉路老照片"}, ensure_ascii=False),
            )
        summary = manage_photos.scan_photos(
            source_spec=str(zip_path),
            photos_dir=self.photos_dir,
            entries_path=self.entries_local_path,
        )
        self.assertEqual("google_photos_takeout", summary["source_origin"])
        self.assertEqual(1, summary["newly_added"])

        # Zhangqiu administrative era anchors
        self.assertTrue(any("1992年8月撤县设市前" in c for c in manage_photos.infer_zhangqiu_dating_clues("章丘县供销社")["clues"]))
        self.assertTrue(any("1992年8月—2016年9月" in c for c in manage_photos.infer_zhangqiu_dating_clues("章丘市百货大楼")["clues"]))
        self.assertTrue(any("2016年9月撤市设区后" in c for c in manage_photos.infer_zhangqiu_dating_clues("济南市章丘区明水街道")["clues"]))
        self.assertTrue(any("1958—1984年" in c for c in manage_photos.infer_zhangqiu_dating_clues("绣惠人民公社大队")["clues"]))
        self.assertTrue(any("2023年9月" in c for c in manage_photos.infer_zhangqiu_dating_clues("明水古城景区")["clues"]))

    def test_end_to_end_review_export_webp_shard_merge_curate_and_build_public(self) -> None:
        # Prepare two photos: one high-res landscape with EXIF GPS & Orientation=6 (to approve),
        # one private family photo (to keep not_cleared).
        p_ok = self.source_dir / "huiquan_road_1994.jpg"
        p_priv = self.source_dir / "family_portrait.jpg"
        _save_jpeg_with_exif(
            p_ok,
            width=1800,
            height=1200,
            seed=101,
            datetime_original="1994:08:15 09:30:00",
            orientation=6,
            gps_lon_lat=(117.5230, 36.7160),
            make="Nikon",
            model="FM2",
        )
        _save_jpeg_with_exif(p_priv, width=800, height=600, seed=202)

        manage_photos.scan_photos(
            source_spec=str(self.source_dir),
            photos_dir=self.photos_dir,
            entries_path=self.entries_local_path,
        )
        manifest_path = self.photos_dir / "photo_manifest.jsonl"
        records = manage_photos.load_manifest(manifest_path)
        id_ok = next(r["asset_id"] for r in records if r["original_filename"] == "huiquan_road_1994.jpg")
        id_priv = next(r["asset_id"] for r in records if r["original_filename"] == "family_portrait.jpg")

        # Stage 2: prepare batch & apply subagent visual findings
        pack = manage_photos.prepare_review_batch(
            manifest_path=manifest_path,
            batch_name="batch-001",
            batch_size=10,
        )
        self.assertEqual(2, pack["count"])
        self.assertTrue(Path(pack["contact_sheet"]).is_file())
        self.assertEqual(1, len(pack["subagent_chunks"]))

        manage_photos.apply_visual_findings_and_cross_check(
            manifest_path=manifest_path,
            findings=[
                {
                    "asset_id": id_ok,
                    "title": "1994年明水汇泉路街景",
                    "caption": "明水汇泉路早期临街商铺与林荫道实景。",
                    "visible_text_ocr": ["章丘市汇泉路"],
                    "proposed_place_terms": ["明水", "汇泉路"],
                    "has_identifiable_portraits": False,
                },
                {
                    "asset_id": id_priv,
                    "title": "私人留影",
                    "has_identifiable_portraits": True,
                },
            ],
            entries_path=self.entries_local_path,
        )

        # Stage 3: render concise Markdown review table
        review_md_path = self.photos_dir / "review_batches" / "batch-001.md"
        md_text = manage_photos.render_review_markdown(
            manifest_path=manifest_path,
            asset_ids=pack["asset_ids"],
            output_path=review_md_path,
            batch_name="batch-001",
            contact_sheet_path=pack["contact_sheet"],
        )
        self.assertIn("#1", md_text)
        self.assertIn("CC BY 4.0", md_text)
        self.assertIn("rayshine", md_text)
        self.assertIn("可公开候选 (`approved`)", md_text)
        self.assertIn("私有留档 (`not_cleared`)", md_text)

        # Stage 3->4: apply user's one-line approval
        manage_photos.apply_review_decisions(
            manifest_path=manifest_path,
            decisions=[
                {
                    "asset_id": id_ok,
                    "public_status": "approved",
                    "title": "1994年明水汇泉路街景",
                    "captured_year": 1994,
                    "place_name": "明水",
                    "linked_entry_ids": ["mingshui-baimaiquan-overview"],
                },
                {
                    "asset_id": id_priv,
                    "public_status": "not_cleared",
                    "notes": "涉及家人不公开",
                },
            ],
        )

        # Stage 4a: export WebP strictly for approved photos
        web_dir = self.site_dir / "assets" / "photos"
        exp = manage_photos.export_approved_web_assets(
            manifest_path=manifest_path,
            output_dir=web_dir,
        )
        self.assertEqual(1, exp["exported_count"])
        self.assertEqual(1, exp["skipped_unapproved"])

        ok_webp = web_dir / f"{id_ok}.webp"
        priv_webp = web_dir / f"{id_priv}.webp"
        self.assertTrue(ok_webp.is_file())
        self.assertFalse(priv_webp.exists())
        self.assertLessEqual(ok_webp.stat().st_size, 250 * 1024)

        # Verify orientation=6 was transposed (height > width) and EXIF/GPS completely stripped
        with Image.open(ok_webp) as out_img:
            self.assertGreater(out_img.height, out_img.width)
            self.assertEqual(0, len(out_img.getexif()))
            self.assertNotIn("exif", out_img.info)
            self.assertNotIn("xmp", out_img.info)

        # Audit clean state
        audit_errs, audit_stats = manage_photos.audit_photo_archive(
            manifest_path=manifest_path,
            site_dir=self.site_dir,
        )
        self.assertEqual([], audit_errs)
        self.assertEqual(1, audit_stats["exported_web_assets"])

        # Stray unapproved image in site/assets/photos must be caught by audit
        stray = web_dir / "stray_private.webp"
        stray.write_bytes(b"RIFFxxxxWEBP")
        stray_errs, _ = manage_photos.audit_photo_archive(
            manifest_path=manifest_path,
            site_dir=self.site_dir,
        )
        self.assertTrue(any("unapproved or unmanifested image" in e for e in stray_errs))
        stray.unlink()

        # Stage 4b: Tier-1 shard merge automatically injects approved asset (and never private keys)
        catalog = {
            "schema_version": 1,
            "sources": [
                {
                    "source_id": "ZQ-S001",
                    "title": "章丘县志（1992）",
                    "page_count": 736,
                    "public_fulltext": False,
                }
            ],
        }
        shards_dir = self.root / "shards"
        shards_dir.mkdir()
        shard_entry = dict(self.sample_entries["entries"][0])
        (shards_dir / "ZQ-S001.entries.jsonl").write_text(
            json.dumps(shard_entry, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        merged_payload, merge_errs, merge_stats = merge_entry_shards.merge_shards(
            catalog=catalog,
            shards_dir=shards_dir,
            photo_manifest_path=manifest_path,
            site_dir=self.site_dir,
        )
        self.assertEqual([], merge_errs)
        self.assertEqual(1, merge_stats["entries_with_assets"])
        self.assertEqual(1, merge_stats["approved_assets_attached"])
        attached_assets = merged_payload["entries"][0]["assets"]
        self.assertEqual(1, len(attached_assets))
        self.assertEqual(id_ok, attached_assets[0]["asset_id"])
        self.assertEqual(f"assets/photos/{id_ok}.webp", attached_assets[0]["path"])
        self.assertEqual("approved", attached_assets[0]["public_status"])
        self.assertEqual("CC BY 4.0", attached_assets[0]["license"])
        self.assertIn("rayshine", attached_assets[0]["attribution"])
        for forbidden in ("original_filename", "exif_gps_wgs84", "local_original_path", "source_rel_path"):
            self.assertNotIn(forbidden, attached_assets[0])

        # Tier-2 scaffold inherits approved assets & compiles into public site + dist/public
        tier2 = curate_canonical_entries.scaffold_canonical_entry(
            "明水",
            entries=merged_payload["entries"],
            entry_id="canonical-mingshui",
        )
        self.assertEqual(1, len(tier2["assets"]))
        self.assertEqual(id_ok, tier2["assets"][0]["asset_id"])

        # Promote Tier-2 entry to published + reviewed and build public bundle
        tier2.update(title="合成地点", summary="合成图片使用示例", body="示例地点的图片与书证。", uncertainties=[],
                     status="published", verification_status="reviewed")
        for place in tier2.get("places") or []:
            if place.get("coordinates") is not None:
                place["verification_status"] = "reviewed"
        curated_jsonl = self.root / "curated" / "canonical_entries.jsonl"
        curated_jsonl.parent.mkdir(parents=True)
        curated_jsonl.write_text(json.dumps(tier2, ensure_ascii=False) + "\n", encoding="utf-8")

        sync_res = manage_photos.sync_approved_assets_to_curated(
            manifest_path=manifest_path,
            curated_jsonl=curated_jsonl,
            site_dir=self.site_dir,
        )
        self.assertEqual(1, sync_res["assets_attached"])

        pub_payload, compile_errs, compile_stats = curate_canonical_entries.compile_public_entries(
            curated_jsonl=curated_jsonl,
            public_catalog=catalog,
            evidence=merged_payload["entries"],
        )
        self.assertEqual([], compile_errs)
        self.assertEqual(1, compile_stats["published_compiled"])

        (self.site_dir / "data" / "catalog.json").write_text(
            json.dumps(catalog, ensure_ascii=False), encoding="utf-8"
        )
        (self.site_dir / "data" / "entries.json").write_text(
            json.dumps(pub_payload, ensure_ascii=False), encoding="utf-8"
        )
        self.assertEqual([], validate_public.validate(catalog, pub_payload))

        dist_out = self.root / "dist_public"
        build_res = build_public.build_public_site(self.site_dir, dist_out)
        self.assertIn(f"assets/photos/{id_ok}.webp", build_res["public_files"])
        self.assertTrue((dist_out / "assets" / "photos" / f"{id_ok}.webp").is_file())

        # A build may reference an approved photo. The working photo folder remains outside Git.
        photo_errors = check_repo_boundary.scan_files(self.root, [f"site/assets/photos/{id_ok}.webp"])
        self.assertTrue(any("forbidden private directory" in e for e in photo_errors))
        raw_heic = self.root / "site" / "assets" / "leak.heic"
        raw_heic.write_bytes(b"raw")
        raw_errs = check_repo_boundary.scan_files(self.root, ["site/assets/leak.heic"])
        self.assertTrue(any("forbidden private/binary file suffix" in e for e in raw_errs))
        raw_heic.unlink()

        # Revoking approval automatically prunes exported WebP on next export-web
        manage_photos.apply_review_decisions(
            manifest_path=manifest_path,
            decisions=[{"asset_id": id_ok, "public_status": "not_cleared"}],
        )
        exp2 = manage_photos.export_approved_web_assets(
            manifest_path=manifest_path,
            output_dir=web_dir,
            prune_revoked=True,
        )
        self.assertEqual(0, exp2["exported_count"])
        self.assertEqual([f"{id_ok}.webp"], exp2["pruned_revoked"])
        self.assertFalse(ok_webp.exists())

    def test_corpus_clues_batch_index_status_sync_dry_run_and_http_webp_serving(self) -> None:
        # Synthetic parsed volume matching BOOK_CATALOG_SPECS slug
        parsed_root = self.root / "parsed"
        book_dir = parsed_root / "02-zhangqiu-xianzhi-1992"
        book_dir.mkdir(parents=True)
        (book_dir / "full.md").write_text(
            "<!-- page: 12 -->\n1988年拓宽明水汇泉路，成为章丘县城核心商业干道。\n",
            encoding="utf-8",
        )

        p1 = self.source_dir / "huiquan_sign.jpg"
        _save_jpeg_with_exif(p1, width=720, height=540, seed=303)
        manage_photos.scan_photos(
            source_spec=str(self.source_dir),
            photos_dir=self.photos_dir,
            entries_path=self.entries_local_path,
        )
        manifest_path = self.photos_dir / "photo_manifest.jsonl"
        pack = manage_photos.prepare_review_batch(
            manifest_path=manifest_path,
            batch_name="batch-001",
            batch_size=10,
        )
        aid = pack["asset_ids"][0]

        # Cross-check against local parsed corpus
        manage_photos.apply_visual_findings_and_cross_check(
            manifest_path=manifest_path,
            findings=[
                {
                    "asset_id": aid,
                    "title": "汇泉路街景",
                    "visible_text_ocr": ["汇泉路", "章丘县"],
                    "proposed_place_terms": ["明水", "汇泉路"],
                    "has_identifiable_portraits": False,
                }
            ],
            entries_path=self.entries_local_path,
            parsed_root=parsed_root,
        )
        md = manage_photos.render_review_markdown(
            manifest_path=manifest_path,
            asset_ids=pack["asset_ids"],
            batch_name="batch-001",
        )
        self.assertIn("ZQ-S001 p.12", md)
        self.assertIn("文献互证", md)

        # Apply review using "#1" batch_index shorthand
        manage_photos.apply_review_decisions(
            manifest_path=manifest_path,
            batch_asset_ids=pack["asset_ids"],
            decisions=[
                {
                    "batch_index": "#1",
                    "public_status": "approved",
                    "captured_year": 1990,
                    "place_name": "明水",
                    "linked_entry_ids": ["mingshui-baimaiquan-overview"],
                }
            ],
        )

        # Export WebP and verify status dashboard + sync-drive dry-run
        web_dir = self.site_dir / "assets" / "photos"
        manage_photos.export_approved_web_assets(
            manifest_path=manifest_path,
            output_dir=web_dir,
        )
        status = manage_photos.summarize_photo_archive(
            manifest_path=manifest_path,
            site_dir=self.site_dir,
        )
        self.assertEqual(1, status["total_photos"])
        self.assertEqual(1, status["reviewed"])
        self.assertEqual(0, status["unreviewed"])
        self.assertEqual(1, status["exported_webp_count"])
        self.assertEqual(1, status["linked_unique_entries"])

        sync_push = manage_photos.sync_photo_manifest_with_drive(
            photos_dir=self.photos_dir,
            direction="push",
            dry_run=True,
        )
        self.assertTrue(sync_push["dry_run"])
        self.assertTrue(any("photo_manifest.jsonl" in " ".join(op["cmd"]) for op in sync_push["operations"]))

        sync_pull = manage_photos.sync_photo_manifest_with_drive(
            photos_dir=self.photos_dir,
            direction="pull",
            dry_run=True,
        )
        self.assertEqual("pull", sync_pull["direction"])
        self.assertEqual(1, len(sync_pull["operations"]))

        # Merge into entries.local.json and run live loopback HTTP WebP smoke test
        catalog = {
            "schema_version": 1,
            "sources": [{"source_id": "ZQ-S001", "title": "章丘县志（1992）", "page_count": 736, "public_fulltext": False}],
        }
        (self.site_dir / "data" / "catalog.local.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        (self.site_dir / "data" / "catalog.json").write_text(json.dumps({"schema_version": 1, "sources": []}), encoding="utf-8")
        (self.site_dir / "data" / "entries.json").write_text(json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8")
        shards_dir = self.root / "shards_http"
        shards_dir.mkdir()
        (shards_dir / "ZQ-S001.entries.jsonl").write_text(
            json.dumps(self.sample_entries["entries"][0], ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        merged, errs, _ = merge_entry_shards.merge_shards(
            catalog=catalog,
            shards_dir=shards_dir,
            photo_manifest_path=manifest_path,
            site_dir=self.site_dir,
        )
        self.assertEqual([], errs)
        self.entries_local_path.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")

        engine = serve_local_rag.LocalRagEngine(site_dir=self.site_dir, parsed_root=parsed_root)
        server = serve_local_rag.create_server(engine=engine, site_dir=self.site_dir, host="127.0.0.1", port=0, quiet=True)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/assets/photos/{aid}.webp", timeout=5) as resp:
                self.assertEqual(200, resp.status)
                self.assertEqual("image/webp", resp.headers.get("Content-Type"))
                self.assertEqual("nosniff", resp.headers.get("X-Content-Type-Options"))
                body = resp.read()
                self.assertEqual((web_dir / f"{aid}.webp").read_bytes(), body)
            image = web_dir / f"{aid}.webp"
            image.write_bytes(body + b"changed")
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/assets/photos/{aid}.webp", timeout=5)
            self.assertEqual(404, error.exception.code)
            image.write_bytes(body)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/data/entries.local.json", timeout=5) as resp2:
                self.assertEqual(200, resp2.status)
                payload = json.loads(resp2.read().decode("utf-8"))
                self.assertEqual(aid, payload["entries"][0]["assets"][0]["asset_id"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
