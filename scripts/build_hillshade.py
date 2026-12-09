#!/usr/bin/env python3
"""Build public SRTM/AWS Terrain Tiles hillshade basemap (WebP + JSON) for AI Zhangqiu."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import tempfile
import time
from typing import Any
import urllib.error
import urllib.request

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]

# Must stay identical to REF_LAT_DEG and DEFAULT_BOUNDS in site/js/spacetime-map.js.
REF_LAT_DEG = 36.72
COS_LAT = math.cos(math.radians(REF_LAT_DEG))
DEFAULT_BBOX = (117.13, 117.77, 36.34, 37.22)
DEFAULT_TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
# Verbatim attribution clause per tilezen/joerd docs/attribution.md (SRTM + Mapzen Terrain Tiles).
DEFAULT_ATTRIBUTION = (
    "Mapzen Terrain Tiles (AWS Open Data); "
    "global GMTED2010 and SRTM terrain data courtesy of the U.S. Geological Survey (NASA/NGA)."
)
MAX_OUTPUT_BYTES = 512 * 1024
SHADOW_RGB = (59, 51, 40)  # Warm deep sepia-gray (#3b3328) harmonized with xuan-paper palette


def parse_bbox(spec: str) -> tuple[float, float, float, float]:
    parts = [float(p.strip()) for p in spec.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected bbox as 'minLon,maxLon,minLat,maxLat', got {spec!r}")
    min_lon, max_lon, min_lat, max_lat = parts
    if not (min_lon < max_lon and min_lat < max_lat):
        raise ValueError(f"Invalid bbox ordering: {parts}")
    if not (-180.0 <= min_lon < max_lon <= 180.0 and -85.0 <= min_lat < max_lat <= 85.0):
        raise ValueError(f"Bbox out of WebMercator range: {parts}")
    return (min_lon, max_lon, min_lat, max_lat)


def lonlat_to_tile_xy(lon: float, lat: float, zoom: int) -> tuple[float, float]:
    n = float(1 << zoom)
    tx = (lon + 180.0) / 360.0 * n
    lat_rad = math.radians(lat)
    ty = (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) * 0.5 * n
    return tx, ty


def tile_range_for_bbox(
    bbox: tuple[float, float, float, float],
    zoom: int,
) -> tuple[int, int, int, int]:
    min_lon, max_lon, min_lat, max_lat = bbox
    tx_min, ty_min = lonlat_to_tile_xy(min_lon, max_lat, zoom)
    tx_max, ty_max = lonlat_to_tile_xy(max_lon, min_lat, zoom)
    max_idx = (1 << zoom) - 1
    x0 = max(0, min(max_idx, int(math.floor(tx_min))))
    x1 = max(0, min(max_idx, int(math.floor(tx_max))))
    y0 = max(0, min(max_idx, int(math.floor(ty_min))))
    y1 = max(0, min(max_idx, int(math.floor(ty_max))))
    return x0, x1, y0, y1


def decode_terrarium_rgb(rgb: np.ndarray) -> np.ndarray:
    """Decode Mapzen/AWS Terrarium RGB channels to elevation in meters."""
    arr = np.asarray(rgb, dtype=np.float64)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError(f"Expected HxWx3 RGB array, got shape {arr.shape}")
    return arr[..., 0] * 256.0 + arr[..., 1] + arr[..., 2] / 256.0 - 32768.0


def fetch_tiles(
    x_min: int,
    x_max: int,
    y_min: int,
    y_max: int,
    zoom: int,
    cache_dir: Path,
    *,
    offline: bool = False,
    tile_url: str = DEFAULT_TILE_URL,
    retries: int = 3,
    timeout: int = 20,
) -> dict[tuple[int, int], Path]:
    """Download Terrarium PNG tiles serially with caching and retries."""
    z_dir = cache_dir / f"z{zoom}"
    z_dir.mkdir(parents=True, exist_ok=True)
    tile_paths: dict[tuple[int, int], Path] = {}
    downloaded = 0
    cached = 0

    for ty in range(y_min, y_max + 1):
        for tx in range(x_min, x_max + 1):
            local = z_dir / f"{tx}_{ty}.png"
            if local.is_file() and local.stat().st_size > 16:
                cached += 1
                tile_paths[(tx, ty)] = local
                continue
            if offline:
                raise FileNotFoundError(
                    f"Offline mode: missing cached tile z={zoom} x={tx} y={ty} ({local})"
                )
            url = tile_url.format(z=zoom, x=tx, y=ty)
            last_err: Exception | None = None
            for attempt in range(1, retries + 1):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "ai-zhangqiu-hillshade/1.0"})
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        data = resp.read()
                    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError(f"Unexpected non-PNG payload from {url}")
                    tmp = local.with_suffix(".png.tmp")
                    tmp.write_bytes(data)
                    tmp.replace(local)
                    downloaded += 1
                    last_err = None
                    break
                except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                    last_err = exc
                    if attempt < retries:
                        time.sleep(0.6 * attempt)
            if last_err is not None:
                raise RuntimeError(f"Failed to download tile {url} after {retries} attempts: {last_err}") from last_err
            tile_paths[(tx, ty)] = local

    print(
        f"Terrarium tiles z={zoom} ({x_min}..{x_max}, {y_min}..{y_max}): "
        f"{len(tile_paths)} total ({cached} cached, {downloaded} downloaded)."
    )
    return tile_paths


def stitch_tiles(
    tile_paths: dict[tuple[int, int], Path],
    x_min: int,
    x_max: int,
    y_min: int,
    y_max: int,
) -> np.ndarray:
    """Decode and stitch cached 256x256 Terrarium PNG tiles into a single elevation mosaic."""
    cols = x_max - x_min + 1
    rows = y_max - y_min + 1
    mosaic = np.empty((rows * 256, cols * 256), dtype=np.float64)
    for ty in range(y_min, y_max + 1):
        for tx in range(x_min, x_max + 1):
            with Image.open(tile_paths[(tx, ty)]) as im:
                rgb = np.asarray(im.convert("RGB"), dtype=np.float64)
            elev = decode_terrarium_rgb(rgb)
            r0 = (ty - y_min) * 256
            c0 = (tx - x_min) * 256
            mosaic[r0 : r0 + 256, c0 : c0 + 256] = elev
    return mosaic


def compute_output_height(width: int, bbox: tuple[float, float, float, float]) -> int:
    min_lon, max_lon, min_lat, max_lat = bbox
    span_lon = max_lon - min_lon
    span_lat = max_lat - min_lat
    return max(2, int(round(width * span_lat / (span_lon * COS_LAT))))


def grid_lonlat_axes(
    bbox: tuple[float, float, float, float],
    width: int,
    height: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Return linear lon (west->east) and lat (north->south) axes matching spacetime-map.js project()."""
    min_lon, max_lon, min_lat, max_lat = bbox
    lons = np.linspace(min_lon, max_lon, width, dtype=np.float64)
    lats = np.linspace(max_lat, min_lat, height, dtype=np.float64)
    return lons, lats


def resample_mercator_to_linear_lonlat(
    mosaic: np.ndarray,
    x_min: int,
    y_min: int,
    zoom: int,
    bbox: tuple[float, float, float, float],
    width: int,
    height: int | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Resample WebMercator elevation mosaic onto the site's linear lon/lat grid via bilinear interpolation."""
    out_h = height if height is not None else compute_output_height(width, bbox)
    lons, lats = grid_lonlat_axes(bbox, width, out_h)
    mh, mw = mosaic.shape

    n = float(1 << zoom)
    tx = (lons + 180.0) / 360.0 * n
    lat_rad = np.radians(lats)
    ty = (1.0 - np.log(np.tan(lat_rad) + 1.0 / np.cos(lat_rad)) / math.pi) * 0.5 * n

    mx = np.clip((tx - x_min) * 256.0 - 0.5, 0.0, float(mw - 1))
    my = np.clip((ty - y_min) * 256.0 - 0.5, 0.0, float(mh - 1))

    x0 = np.floor(mx).astype(np.int64)
    y0 = np.floor(my).astype(np.int64)
    x1 = np.minimum(x0 + 1, mw - 1)
    y1 = np.minimum(y0 + 1, mh - 1)
    wx = (mx - x0)[None, :]
    wy = (my - y0)[:, None]

    z00 = mosaic[y0[:, None], x0[None, :]]
    z01 = mosaic[y0[:, None], x1[None, :]]
    z10 = mosaic[y1[:, None], x0[None, :]]
    z11 = mosaic[y1[:, None], x1[None, :]]
    dem = (z00 * (1.0 - wx) + z01 * wx) * (1.0 - wy) + (z10 * (1.0 - wx) + z11 * wx) * wy
    return dem, lons, lats


def compute_hillshade_horn(
    dem: np.ndarray,
    bbox: tuple[float, float, float, float],
    *,
    azimuth: float = 315.0,
    altitude: float = 45.0,
    z_factor: float = 1.5,
) -> np.ndarray:
    """Compute Horn 3x3 hillshade illumination in [0, 1] (0=deep shadow, 1=direct light)."""
    arr = np.asarray(dem, dtype=np.float64)
    height, width = arr.shape
    min_lon, max_lon, min_lat, max_lat = bbox
    span_lon = max_lon - min_lon
    span_lat = max_lat - min_lat
    lats = np.linspace(max_lat, min_lat, height, dtype=np.float64)

    dx = (span_lon / float(width)) * 111320.0 * np.cos(np.radians(lats))[:, None]
    dy = (span_lat / float(height)) * 110574.0

    p = np.pad(arr, 1, mode="edge")
    # x increases east; row index increases south (so dz/dN = -dz/dS).
    dz_de = (
        (p[:-2, 2:] + 2.0 * p[1:-1, 2:] + p[2:, 2:])
        - (p[:-2, :-2] + 2.0 * p[1:-1, :-2] + p[2:, :-2])
    ) / (8.0 * dx)
    dz_ds = (
        (p[2:, :-2] + 2.0 * p[2:, 1:-1] + p[2:, 2:])
        - (p[:-2, :-2] + 2.0 * p[:-2, 1:-1] + p[:-2, 2:])
    ) / (8.0 * dy)
    dz_dn = -dz_ds

    az_rad = math.radians(azimuth)
    alt_rad = math.radians(altitude)
    sun_e = math.sin(az_rad) * math.cos(alt_rad)
    sun_n = math.cos(az_rad) * math.cos(alt_rad)
    sun_z = math.sin(alt_rad)

    nx = -z_factor * dz_de
    ny = -z_factor * dz_dn
    inv_norm = 1.0 / np.sqrt(nx * nx + ny * ny + 1.0)
    illum = (nx * sun_e + ny * sun_n + sun_z) * inv_norm
    return np.clip(illum, 0.0, 1.0)


def rasterize_townships_mask(
    townships_geojson: Path | None,
    bbox: tuple[float, float, float, float],
    width: int,
    height: int,
    *,
    outside_factor: float = 0.35,
) -> np.ndarray:
    """Rasterize the union of Zhangqiu township polygons to 1.0 inside and outside_factor outside."""
    if townships_geojson is None or not townships_geojson.is_file():
        return np.ones((height, width), dtype=np.float64)

    fc = json.loads(townships_geojson.read_text(encoding="utf-8"))
    min_lon, max_lon, min_lat, max_lat = bbox
    span_lon = max_lon - min_lon
    span_lat = max_lat - min_lat

    mask_img = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask_img)

    def _to_px(ring: list[list[float]]) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for lon, lat in ring:
            px = (lon - min_lon) / span_lon * (width - 1)
            py = (max_lat - lat) / span_lat * (height - 1)
            pts.append((px, py))
        return pts

    for feat in fc.get("features") or []:
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
        for poly in polys:
            if not poly:
                continue
            outer = _to_px(poly[0])
            if len(outer) >= 3:
                draw.polygon(outer, fill=255)
            for hole in poly[1:]:
                hpts = _to_px(hole)
                if len(hpts) >= 3:
                    draw.polygon(hpts, fill=0)

    inside = np.asarray(mask_img, dtype=np.float64) / 255.0
    return outside_factor + (1.0 - outside_factor) * inside


def render_shadow_rgba(
    illum: np.ndarray,
    *,
    altitude: float = 45.0,
    mask_mult: np.ndarray | None = None,
    shadow_rgb: tuple[int, int, int] = SHADOW_RGB,
    max_alpha: float = 215.0,
) -> Image.Image:
    """Convert illumination array into shadow-only RGBA image (lit/flat areas transparent)."""
    flat = max(math.sin(math.radians(altitude)), 1e-6)
    shadow = np.clip((flat - illum) / flat, 0.0, 1.0)
    # Suppress tiny 1 m SRTM quantization noise on flat plains while keeping mountain relief crisp.
    shadow = np.where(shadow < 0.025, 0.0, (shadow - 0.025) / 0.975)
    shadow = np.power(shadow, 0.85)
    alpha = shadow * max_alpha
    if mask_mult is not None:
        alpha = alpha * mask_mult

    h, w = illum.shape
    rgba = np.empty((h, w, 4), dtype=np.uint8)
    rgba[..., 0] = shadow_rgb[0]
    rgba[..., 1] = shadow_rgb[1]
    rgba[..., 2] = shadow_rgb[2]
    rgba[..., 3] = np.clip(np.rint(alpha), 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        fp.write(data)
    tmp.replace(path)


def save_webp_within_limit(
    img: Image.Image,
    out_path: Path,
    *,
    max_bytes: int = MAX_OUTPUT_BYTES,
    initial_quality: int = 82,
) -> tuple[int, int, int, int]:
    """Encode RGBA WebP <= max_bytes, stepping down quality then width if needed."""
    qualities = [q for q in (initial_quality, 74, 65, 55, 45) if 20 <= q <= 100]
    cur = img
    for scale_step in range(5):
        for quality in qualities:
            with tempfile.NamedTemporaryFile(suffix=".webp", delete=False) as fp:
                tmp = Path(fp.name)
            try:
                cur.save(tmp, format="WEBP", quality=quality, method=6, alpha_quality=max(60, quality))
                data = tmp.read_bytes()
            finally:
                if tmp.exists():
                    tmp.unlink()
            if len(data) <= max_bytes:
                _atomic_write_bytes(out_path, data)
                return cur.width, cur.height, quality, len(data)
        next_w = int(round(cur.width * 0.85))
        next_h = int(round(cur.height * 0.85))
        if next_w < 700 or next_h < 700:
            break
        cur = img.resize((next_w, next_h), Image.Resampling.LANCZOS)
    raise RuntimeError(
        f"Hillshade WebP exceeds {max_bytes} bytes even after quality/width reduction."
    )


def build_hillshade(
    *,
    bbox: tuple[float, float, float, float] = DEFAULT_BBOX,
    zoom: int = 12,
    width: int = 1600,
    azimuth: float = 315.0,
    altitude: float = 45.0,
    z_factor: float = 1.5,
    cache_dir: Path = ROOT / "data" / "private" / "geo" / "dem_cache",
    offline: bool = False,
    townships_geojson: Path | None = ROOT / "site" / "layers" / "zhangqiu_townships.geojson",
    output_webp: Path = ROOT / "site" / "layers" / "hillshade.webp",
    output_json: Path = ROOT / "site" / "layers" / "hillshade.json",
    quality: int = 82,
    max_bytes: int = MAX_OUTPUT_BYTES,
) -> dict[str, Any]:
    x_min, x_max, y_min, y_max = tile_range_for_bbox(bbox, zoom)
    tile_paths = fetch_tiles(x_min, x_max, y_min, y_max, zoom, cache_dir, offline=offline)
    mosaic = stitch_tiles(tile_paths, x_min, x_max, y_min, y_max)
    dem, _, _ = resample_mercator_to_linear_lonlat(mosaic, x_min, y_min, zoom, bbox, width)
    illum = compute_hillshade_horn(dem, bbox, azimuth=azimuth, altitude=altitude, z_factor=z_factor)
    mask_mult = rasterize_townships_mask(townships_geojson, bbox, dem.shape[1], dem.shape[0])
    img = render_shadow_rgba(illum, altitude=altitude, mask_mult=mask_mult)
    final_w, final_h, final_q, final_bytes = save_webp_within_limit(
        img, output_webp, max_bytes=max_bytes, initial_quality=quality
    )

    min_lon, max_lon, min_lat, max_lat = bbox
    meta: dict[str, Any] = {
        "schema_version": 1,
        "bounds": {
            "minLon": round(min_lon, 6),
            "maxLon": round(max_lon, 6),
            "minLat": round(min_lat, 6),
            "maxLat": round(max_lat, 6),
        },
        "projection": "linear-lonlat-cos(REF_LAT)",
        "ref_lat_deg": REF_LAT_DEG,
        "width": final_w,
        "height": final_h,
        "source": f"AWS Terrain Tiles (terrarium, z{zoom})",
        "attribution": DEFAULT_ATTRIBUTION,
        "params": {
            "azimuth": azimuth,
            "altitude": altitude,
            "z_factor": z_factor,
        },
    }
    _atomic_write_bytes(
        output_json,
        (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    print(
        f"Wrote {output_webp} ({final_w}x{final_h}, q={final_q}, {final_bytes:,} bytes) "
        f"and {output_json}."
    )
    return meta


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bbox",
        default=",".join(str(v) for v in DEFAULT_BBOX),
        help="minLon,maxLon,minLat,maxLat (default matches spacetime-map.js DEFAULT_BOUNDS)",
    )
    parser.add_argument("--zoom", type=int, default=12, help="Terrarium zoom level (default: 12)")
    parser.add_argument("--width", type=int, default=1600, help="Target output width in px (default: 1600)")
    parser.add_argument("--azimuth", type=float, default=315.0, help="Light azimuth degrees clockwise from N")
    parser.add_argument("--altitude", type=float, default=45.0, help="Light elevation angle in degrees")
    parser.add_argument("--z-factor", type=float, default=1.5, help="Vertical exaggeration factor (default: 1.5)")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=ROOT / "data" / "private" / "geo" / "dem_cache",
        help="Local tile cache directory (gitignored)",
    )
    parser.add_argument("--offline", action="store_true", help="Use cached tiles only; fail if any tile missing")
    parser.add_argument(
        "--townships",
        type=Path,
        default=ROOT / "site" / "layers" / "zhangqiu_townships.geojson",
        help="Public township polygons for inside/outside alpha mask",
    )
    parser.add_argument("--output-webp", type=Path, default=ROOT / "site" / "layers" / "hillshade.webp")
    parser.add_argument("--output-json", type=Path, default=ROOT / "site" / "layers" / "hillshade.json")
    parser.add_argument("--quality", type=int, default=82, help="Initial WebP quality (default: 82)")
    args = parser.parse_args(argv)

    try:
        bbox = parse_bbox(args.bbox)
        build_hillshade(
            bbox=bbox,
            zoom=args.zoom,
            width=args.width,
            azimuth=args.azimuth,
            altitude=args.altitude,
            z_factor=args.z_factor,
            cache_dir=args.cache_dir,
            offline=args.offline,
            townships_geojson=args.townships,
            output_webp=args.output_webp,
            output_json=args.output_json,
            quality=args.quality,
        )
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
