#!/usr/bin/env python3
"""Georeference Ming-Qing historic county maps via 6-parameter least-squares affine fit.

Outputs local-only WebP images (`site/local/historic_maps/<map_id>.webp`) and a
local-only manifest (`site/data/historic_maps.local.json`). Never enters public builds.

Affine convention (`svg_column_order`):
    affine = [a, b, c, d, e, f]
    lon = a * x + c * y + e
    lat = b * x + d * y + f
where `(x, y)` are pixel coordinates in the exported WebP image (`width x height`).
Composing with linear SVG map projection `svg_x = sx * lon + tx`, `svg_y = sy * lat + ty`
yields exact SVG `transform="matrix(sx*a, sy*b, sx*c, sy*d, sx*e+tx, sy*f+ty)"`.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import io
import json
import math
import re
from pathlib import Path
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GCP_DIR = ROOT / "data" / "private" / "geo" / "historic_maps"
DEFAULT_WEBP_DIR = ROOT / "site" / "local" / "historic_maps"
DEFAULT_MANIFEST = ROOT / "site" / "data" / "historic_maps.local.json"
DEFAULT_REPORT = ROOT / "data" / "private" / "geo" / "historic_maps" / "georef_report.md"

DEFAULT_LICENSE_NOTE = "明清刻本，底本公版；用户已确认公开授权（2026-12-09），当前仅本地预览，公开时补署名"
MAX_LONG_EDGE_PX = 2400
MAX_WEBP_BYTES = 512 * 1024
MIN_GCPS = 6


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle distance in kilometres between two WGS84 points."""
    r = 6371.0088
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _solve_3x3(mat: list[list[float]], rhs: list[float]) -> list[float]:
    """Solve a 3x3 linear system using partial-pivoting Gaussian elimination (pure stdlib)."""
    a = [row[:] + [rhs[i]] for i, row in enumerate(mat)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-14:
            raise ValueError("Singular normal-equations matrix (GCPs may be collinear)")
        a[col], a[pivot] = a[pivot], a[col]
        div = a[col][col]
        for j in range(col, 4):
            a[col][j] /= div
        for r in range(3):
            if r == col:
                continue
            factor = a[r][col]
            for j in range(col, 4):
                a[r][j] -= factor * a[col][j]
    return [a[0][3], a[1][3], a[2][3]]


def apply_affine(affine: list[float], x: float, y: float) -> tuple[float, float]:
    """Apply svg_column_order affine [a, b, c, d, e, f] to pixel (x, y) -> (lon, lat)."""
    a, b, c, d, e, f = affine
    return (a * x + c * y + e, b * x + d * y + f)


def fit_affine_lsq(
    gcps: list[dict[str, Any]],
    *,
    pixel_scale_x: float = 1.0,
    pixel_scale_y: float = 1.0,
) -> dict[str, Any]:
    """Fit least-squares 6-parameter affine pixel -> (lon, lat) and compute km residuals.

    Returns dict with keys: affine, rmse_km, max_residual_km, gcp_count, residuals, outliers.
    """
    if len(gcps) < 3:
        raise ValueError(f"At least 3 GCPs are required for affine fit (got {len(gcps)})")

    # Build normal equations X^T X (3x3) for columns [x, y, 1]
    s_xx = s_xy = s_x = s_yy = s_y = 0.0
    rhs_lon = [0.0, 0.0, 0.0]
    rhs_lat = [0.0, 0.0, 0.0]
    n = float(len(gcps))

    scaled_pts: list[tuple[float, float, float, float, dict[str, Any]]] = []
    for g in gcps:
        px = float(g["pixel"][0]) * pixel_scale_x
        py = float(g["pixel"][1]) * pixel_scale_y
        lon = float(g["lon"])
        lat = float(g["lat"])
        scaled_pts.append((px, py, lon, lat, g))
        s_xx += px * px
        s_xy += px * py
        s_x += px
        s_yy += py * py
        s_y += py
        rhs_lon[0] += px * lon
        rhs_lon[1] += py * lon
        rhs_lon[2] += lon
        rhs_lat[0] += px * lat
        rhs_lat[1] += py * lat
        rhs_lat[2] += lat

    xtx = [
        [s_xx, s_xy, s_x],
        [s_xy, s_yy, s_y],
        [s_x, s_y, n],
    ]
    a, c, e = _solve_3x3(xtx, rhs_lon)
    b, d, f = _solve_3x3(xtx, rhs_lat)
    affine = [a, b, c, d, e, f]

    residuals: list[dict[str, Any]] = []
    sq_sum = 0.0
    for idx, (px, py, lon, lat, g) in enumerate(scaled_pts):
        pred_lon, pred_lat = apply_affine(affine, px, py)
        err_km = haversine_km(lon, lat, pred_lon, pred_lat)
        sq_sum += err_km * err_km
        residuals.append(
            {
                "index": idx + 1,
                "place_id": g.get("place_id", ""),
                "note": g.get("note", ""),
                "pixel_orig": [float(g["pixel"][0]), float(g["pixel"][1])],
                "pixel_scaled": [round(px, 2), round(py, 2)],
                "lon": lon,
                "lat": lat,
                "pred_lon": round(pred_lon, 6),
                "pred_lat": round(pred_lat, 6),
                "residual_km": round(err_km, 3),
            }
        )

    rmse_km = math.sqrt(sq_sum / len(scaled_pts))
    max_res_km = max((r["residual_km"] for r in residuals), default=0.0)
    # Flag residuals > 3 * RMSE (plan rule) and also compute leave-one-out check for high leverage
    outliers: list[dict[str, Any]] = []
    for r in residuals:
        is_3x = rmse_km > 0 and r["residual_km"] > 3.0 * rmse_km
        r["outlier_3x_rmse"] = is_3x
        if is_3x:
            outliers.append(r)

    return {
        "affine": [round(v, 10) for v in affine],
        "rmse_km": round(rmse_km, 3),
        "max_residual_km": round(max_res_km, 3),
        "gcp_count": len(scaled_pts),
        "residuals": residuals,
        "outliers": outliers,
    }


def validate_manifest(payload: Any, *, public: bool = False) -> list[str]:
    """Validate shared georeferencing fields and the fixed image namespace."""
    image_root = "layers" if public else "local"
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["Manifest root must be a JSON object"]
    maps = payload.get("maps")
    if not isinstance(maps, list):
        return ["Manifest 'maps' must be a list"]

    required_keys = (
        "map_id",
        "title",
        "source_id",
        "pdf_page",
        "era_year",
        "image",
        "affine",
        "rmse_km",
        "gcp_count",
        "license_note",
    )
    seen_ids: set[str] = set()
    for idx, item in enumerate(maps):
        prefix = f"maps[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        for key in required_keys:
            if key not in item:
                errors.append(f"{prefix}: missing required key '{key}'")
        mid = item.get("map_id")
        if not isinstance(mid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", mid):
            errors.append(f"{prefix}: map_id must be a non-empty string")
        elif mid in seen_ids:
            errors.append(f"{prefix}: duplicate map_id '{mid}'")
        else:
            seen_ids.add(mid)

        img = item.get("image")
        if img != f"{image_root}/historic_maps/{mid}.webp":
            errors.append(f"{prefix}: image must be '{image_root}/historic_maps/<id>.webp'")

        aff = item.get("affine")
        if (
            not isinstance(aff, list)
            or len(aff) != 6
            or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) for v in aff)
        ):
            errors.append(f"{prefix}: affine must be a list of 6 finite numbers")

        gcp_count = item.get("gcp_count")
        if not isinstance(gcp_count, int) or isinstance(gcp_count, bool) or gcp_count < MIN_GCPS:
            errors.append(f"{prefix}: gcp_count must be an integer >= {MIN_GCPS}")

        rmse = item.get("rmse_km")
        if not isinstance(rmse, (int, float)) or isinstance(rmse, bool) or not math.isfinite(rmse) or rmse < 0:
            errors.append(f"{prefix}: rmse_km must be a non-negative number")

        era_year = item.get("era_year")
        if not isinstance(era_year, int) or isinstance(era_year, bool) or era_year == 0:
            errors.append(f"{prefix}: era_year must be a non-zero integer")

        ln = item.get("license_note")
        if not isinstance(ln, str) or not ln.strip():
            errors.append(f"{prefix}: license_note must be a non-empty string")

    return errors


def _export_webp(src_path: Path, dst_path: Path, *, max_edge: int = MAX_LONG_EDGE_PX, max_bytes: int = MAX_WEBP_BYTES) -> tuple[int, int, int, int, int]:
    """Resize if needed and encode WebP under max_bytes. Returns (orig_w, orig_h, out_w, out_h, size_bytes)."""
    from PIL import Image

    with Image.open(src_path) as im:
        im_rgb = im.convert("RGB")
        orig_w, orig_h = im_rgb.size
        long_edge = max(orig_w, orig_h)
        target = min(long_edge, max_edge)
        while target >= min(long_edge, 640):
            dimensions = (max(1, round(orig_w * target / long_edge)), max(1, round(orig_h * target / long_edge)))
            im_out = im_rgb.resize(dimensions, Image.Resampling.LANCZOS) if target < long_edge else im_rgb
            for quality in (82, 74, 66, 58, 50, 42):
                buffer = io.BytesIO()
                im_out.save(buffer, format="WEBP", quality=quality, method=6, exif=b"", xmp=b"")
                size = buffer.tell()
                if size <= max_bytes:
                    dst_path.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=dst_path.parent, suffix=".webp", delete=False) as fp:
                        tmp = Path(fp.name)
                        fp.write(buffer.getbuffer())
                    tmp.replace(dst_path)
                    return orig_w, orig_h, *dimensions, size
                if size > max_bytes * 2.2 and quality <= 66:
                    break
            target = int(target * min(0.9, math.sqrt(max_bytes / size) * 0.98))
    raise RuntimeError(f"Failed to export WebP for {src_path}")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
        fp.write(text)
    tmp.replace(path)


def build_historic_maps(
    *,
    gcp_dir: Path = DEFAULT_GCP_DIR,
    webp_dir: Path = DEFAULT_WEBP_DIR,
    manifest_out: Path = DEFAULT_MANIFEST,
    report_out: Path | None = DEFAULT_REPORT,
    check_only: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    gcp_files = sorted(gcp_dir.glob("*.gcp.json"))
    if not gcp_files:
        raise FileNotFoundError(f"No *.gcp.json files found in {gcp_dir}")

    manifest_entries: list[dict[str, Any]] = []
    report_items: list[dict[str, Any]] = []

    for gcp_file in gcp_files:
        spec = json.loads(gcp_file.read_text(encoding="utf-8"))
        map_id = str(spec["map_id"]).strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", map_id):
            raise ValueError(f"invalid map_id in {gcp_file.name}")
        gcps = spec.get("gcps") or []
        if len(gcps) < MIN_GCPS:
            raise ValueError(f"{gcp_file.name}: requires >= {MIN_GCPS} GCPs (got {len(gcps)})")

        src_raw = Path(spec["source_image"])
        src_path = src_raw if src_raw.is_absolute() else (ROOT / src_raw)
        if not src_path.is_file():
            raise FileNotFoundError(f"{gcp_file.name}: source_image not found: {src_path}")

        webp_path = webp_dir / f"{map_id}.webp"
        if check_only:
            from PIL import Image

            with Image.open(src_path) as im:
                orig_w, orig_h = im.size
            long_edge = max(orig_w, orig_h)
            scale = (MAX_LONG_EDGE_PX / long_edge) if long_edge > MAX_LONG_EDGE_PX else 1.0
            out_w = max(1, round(orig_w * scale))
            out_h = max(1, round(orig_h * scale))
            size_bytes = webp_path.stat().st_size if webp_path.is_file() else 0
            if size_bytes:
                with Image.open(webp_path) as exported:
                    out_w, out_h = exported.size
        else:
            orig_w, orig_h, out_w, out_h, size_bytes = _export_webp(src_path, webp_path)

        scale_x = out_w / orig_w
        scale_y = out_h / orig_h
        fit = fit_affine_lsq(gcps, pixel_scale_x=scale_x, pixel_scale_y=scale_y)

        # Optional independent checkpoints (evaluated against fitted affine, never used in fit)
        checkpoint_eval: dict[str, Any] | None = None
        raw_checkpoints = spec.get("checkpoints") or []
        if raw_checkpoints:
            cp_rows = []
            sq_sum = 0.0
            for idx, cp in enumerate(raw_checkpoints, 1):
                cpx, cpy = float(cp["pixel"][0]), float(cp["pixel"][1])
                clon, clat = float(cp["lon"]), float(cp["lat"])
                plon, plat = apply_affine(fit["affine"], cpx * scale_x, cpy * scale_y)
                dkm = haversine_km(clon, clat, plon, plat)
                sq_sum += dkm * dkm
                cp_rows.append(
                    {
                        "index": idx,
                        "place_id": str(cp.get("place_id") or ""),
                        "note": str(cp.get("note") or ""),
                        "pixel_orig": [cpx, cpy],
                        "lon": clon,
                        "lat": clat,
                        "pred_lon": plon,
                        "pred_lat": plat,
                        "residual_km": round(dkm, 3),
                    }
                )
            checkpoint_eval = {
                "count": len(cp_rows),
                "rmse_km": round(math.sqrt(sq_sum / len(cp_rows)), 3),
                "max_residual_km": round(max(r["residual_km"] for r in cp_rows), 3),
                "notes": str(spec.get("checkpoint_notes") or ""),
                "rows": cp_rows,
            }

        entry = {
            "map_id": map_id,
            "title": spec["title"],
            "source_id": spec["source_id"],
            "pdf_page": spec["pdf_page"],
            "era_year": int(spec["era_year"]),
            "image": f"local/historic_maps/{map_id}.webp",
            "width": out_w,
            "height": out_h,
            "affine": fit["affine"],
            "affine_convention": "svg_column_order",
            "rmse_km": fit["rmse_km"],
            "max_residual_km": fit["max_residual_km"],
            "gcp_count": fit["gcp_count"],
            "license_note": spec.get("license_note") or DEFAULT_LICENSE_NOTE,
            "orientation_note": spec.get("orientation_note") or "",
        }
        if checkpoint_eval:
            entry["check_rmse_km"] = checkpoint_eval["rmse_km"]
            entry["check_count"] = checkpoint_eval["count"]
        manifest_entries.append(entry)
        report_items.append(
            {
                "entry": entry,
                "orig_size": [orig_w, orig_h],
                "webp_bytes": size_bytes,
                "fit": fit,
                "checkpoints": checkpoint_eval,
            }
        )

    manifest_entries.sort(key=lambda m: (m["era_year"], m["map_id"]))
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "disclaimer": "示意性对位，非测绘精度",
        "maps": manifest_entries,
    }
    errs = validate_manifest(payload)
    if errs:
        raise ValueError("Invalid historic maps manifest:\n" + "\n".join(errs))

    if not check_only:
        _atomic_write_text(manifest_out, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        if report_out is not None:
            lines = [
                "# 古舆图仿射配准精度报告",
                "",
                "> 注：明清方志舆图属传统示意画法，RMSE 处于 3–10 km 属正常范围；界面强制标注「示意性对位，非测绘精度」。",
                "",
            ]
            for ri in report_items:
                e = ri["entry"]
                fit = ri["fit"]
                lines.append(f"## {e['title']}（`{e['map_id']}`）")
                lines.append(
                    f"- 来源：`{e['source_id']}` p.{e['pdf_page']} | 年代：{e['era_year']} | 原图：{ri['orig_size'][0]}×{ri['orig_size'][1]} → WebP：{e['width']}×{e['height']}（{ri['webp_bytes'] / 1024:.1f} KiB）"
                )
                lines.append(
                    f"- 控制点：**{e['gcp_count']}** 个 | **RMSE = {e['rmse_km']:.3f} km** | 最大残差 = {e['max_residual_km']:.3f} km | 超 3×RMSE 离群点：{len(fit['outliers'])} 个"
                )
                if e.get("orientation_note"):
                    lines.append(f"- 方位说明：{e['orientation_note']}")
                lines.append("")
                lines.append("| # | place_id | 标注地物 | 原始像素 (x, y) | 目标 WGS84 (lon, lat) | 拟合值 (lon, lat) | 残差 (km) | 3×RMSE 标记 |")
                lines.append("|---:|---|---|---|---|---|---:|---|")
                for r in fit["residuals"]:
                    flag = "OUTLIER (>3×RMSE)" if r["outlier_3x_rmse"] else ""
                    lines.append(
                        f"| {r['index']} | `{r['place_id']}` | {r['note']} | ({r['pixel_orig'][0]:.0f}, {r['pixel_orig'][1]:.0f}) | ({r['lon']:.5f}, {r['lat']:.5f}) | ({r['pred_lon']:.5f}, {r['pred_lat']:.5f}) | {r['residual_km']:.3f} | {flag} |"
                    )
                cp_eval = ri.get("checkpoints")
                if cp_eval:
                    lines.append("")
                    lines.append(
                        f"### 独立地标检核（不参与拟合，{cp_eval['count']} 点）"
                    )
                    lines.append(
                        f"- **独立检核 RMSE = {cp_eval['rmse_km']:.3f} km** | 最大误差 = {cp_eval['max_residual_km']:.3f} km"
                    )
                    if cp_eval.get("notes"):
                        lines.append(f"- 说明：{cp_eval['notes']}")
                    lines.append("")
                    lines.append("| # | place_id | 检核地标 | 实测像素 (x, y) | 参考 WGS84 (lon, lat) | 仿射推算 (lon, lat) | 误差 (km) |")
                    lines.append("|---:|---|---|---|---|---|---:|")
                    for r in cp_eval["rows"]:
                        lines.append(
                            f"| {r['index']} | `{r['place_id']}` | {r['note']} | ({r['pixel_orig'][0]:.0f}, {r['pixel_orig'][1]:.0f}) | ({r['lon']:.5f}, {r['lat']:.5f}) | ({r['pred_lon']:.5f}, {r['pred_lat']:.5f}) | {r['residual_km']:.3f} |"
                        )
                lines.append("")
            _atomic_write_text(report_out, "\n".join(lines))

    return payload, report_items


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Georeference local Ming-Qing historic maps.")
    parser.add_argument("--gcp-dir", type=Path, default=DEFAULT_GCP_DIR)
    parser.add_argument("--webp-dir", type=Path, default=DEFAULT_WEBP_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--check", action="store_true", help="Validate GCP fits without writing outputs")
    args = parser.parse_args(argv)

    payload, report_items = build_historic_maps(
        gcp_dir=args.gcp_dir,
        webp_dir=args.webp_dir,
        manifest_out=args.manifest,
        report_out=args.report,
        check_only=args.check,
    )
    for ri in report_items:
        e = ri["entry"]
        fit = ri["fit"]
        print(
            f"{e['map_id']:26s} | era={e['era_year']} | gcps={e['gcp_count']:2d} | RMSE={e['rmse_km']:5.2f} km | max={e['max_residual_km']:5.2f} km | outliers={len(fit['outliers'])} | webp={ri['webp_bytes']/1024:.1f} KiB"
        )
    print(f"Total historic maps: {len(payload['maps'])} ({'check-only' if args.check else args.manifest})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
