#!/usr/bin/env python3
"""Adapt the private WGS84 atlas to the four existing map layers, without publishing it."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from entry_bundle import MAX_FILE_BYTES, write_atomic
from places_registry import _point_in_polygon, load_gazetteer_jsonl, resolve_place

ROOT = Path(__file__).resolve().parents[1]
CREDIT = "© OpenStreetMap contributors (ODbL 1.0) · Wikidata (CC0)"


def checked_geometry(geometry: dict, kind: str) -> None:
    shape = geometry.get("type")
    depths = {"Point": 0, "LineString": 1, "Polygon": 2, "MultiLineString": 2, "MultiPolygon": 3}
    if shape not in depths:
        raise ValueError(f"{kind}: unsupported geometry")

    def check(points: list, depth: int) -> None:
        if not isinstance(points, list) or not points:
            raise ValueError(f"{kind}: missing coordinates")
        if depth:
            if depth == 1:
                polygon = shape in ("Polygon", "MultiPolygon")
                if len(points) < (4 if polygon else 2) or (polygon and points[0] != points[-1]):
                    raise ValueError(f"{kind}: invalid line or polygon")
            for item in points:
                check(item, depth - 1)
        elif (len(points) != 2 or any(type(n) not in (int, float) or not math.isfinite(n) for n in points)
              or not (117.13 <= points[0] <= 117.77 and 36.34 <= points[1] <= 37.22)):
            raise ValueError(f"{kind}: unexpected WGS84 point")
    check(geometry.get("coordinates"), depths[shape])


def _key(label: str) -> str:
    # A map feature without a resolved semantic place is never a gazetteer ID.
    return "shape-" + hashlib.sha256(label.encode("utf-8")).hexdigest()[:12]


def adapt_layer(layer: str, features: list[dict], gazetteer: dict) -> list[dict]:
    if not isinstance(features, list) or not features:
        raise ValueError(f"{layer}: features must be a nonempty list")
    output = []
    seen = set()
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict) or not isinstance(feature.get("geometry"), dict):
            raise ValueError(f"{layer}: invalid map feature")
        raw, geom = feature["properties"], feature["geometry"]
        title = raw.get("name")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"{layer}: feature name required")
        if raw.get("crs") != "WGS84":
            raise ValueError(f"{title}: WGS84 declaration is required")
        checked_geometry(geom, title)
        short = raw.get("canonical_name") or title.split("（")[0].split("—")[0]
        place = resolve_place(short, gazetteer_overrides=gazetteer)
        pid = place["place_id"] if place else _key(title)
        props: dict[str, Any] = {"name": title, "evidence": raw.get("source") or CREDIT}
        if raw.get("note"):
            props["summary"] = raw["note"]
        if layer == "townships":
            if not place or geom["type"] not in ("Polygon", "MultiPolygon"):
                raise ValueError(f"township without an unambiguous match: {short}")
            checked_geometry({"type": "Point", "coordinates": raw["center"]}, short)
            props.update(short_name=short, center=raw["center"], geometry_note=CREDIT)
        elif layer == "water":
            water_type = raw["water_type"]
            if geom["type"] == "Point":
                if water_type == "lake":
                    # Use the lake's areal feature instead of rendering its reference point as a spring.
                    continue
                props.update(feature_kind="spring", name=short)
            elif water_type in ("river", "river_reference"):
                props.update(feature_kind="river", name=short, reference=water_type == "river_reference")
            else:
                props.update(feature_kind="lake", name=short)
        elif layer == "greatwall":
            feature_type = raw["feature_kind"]
            if feature_type == "wall_ridge_corridor_reference":
                pid = "zq-place-qichangcheng"
                props.update(feature_kind="wall", name="齐长城山脊走向（示意）", reference=True)
            elif feature_type in ("osm_surveyed_wall", "pass_polygon"):
                pid = _key(title)
                props.update(feature_kind="wall")
            else:
                props.update(feature_kind="pass")
        else:
            raise ValueError(f"unknown atlas layer {layer}")

        if pid in seen:
            if layer == "townships":
                raise ValueError(f"duplicate township {title}")
            pid = _key(title)
        if pid in seen:
            raise ValueError(f"duplicate feature {title}")
        seen.add(pid)
        props["place_id"] = pid
        if geom["type"] == "Point":
            props["precision"] = place["precision"] if place and pid == place["place_id"] else "approximate_area"
        output.append({"type": "Feature", "properties": props, "geometry": geom})
    return output


def check_locations(features: list[dict], places: dict) -> dict[str, dict]:
    """Compare a representative point to the supplied polygons without changing its assignment."""
    areas = {}
    for feature in features:
        geom = feature["geometry"]
        polygons = geom["coordinates"]
        areas[feature["properties"]["name"]] = [polygons] if geom["type"] == "Polygon" else polygons

    results = {}
    for pid, place in places.items():
        coords = place.get("coordinates")
        declared = place.get("township")
        if not coords or not declared:
            continue
        located = sorted(name for name, polygons in areas.items()
                         if any(_point_in_polygon(*coords, rings) for rings in polygons))
        other_names = sorted(name for name in areas if name != declared and name in (place.get("location_note") or ""))
        if located != [declared] or other_names:
            results[pid] = dict(declared=declared, located=located, mentions=other_names, coordinates=coords)
    return results


def prepare_atlas(root: Path = ROOT) -> dict[str, int]:
    private = root / "data" / "private"
    site = root / "site"
    gazetteer = load_gazetteer_jsonl(private / "places_gazetteer.jsonl")
    points = {v["place_id"]: v for v in gazetteer.values()}
    files = {}
    counts = {}
    for layer, slug in (("townships", "18_townships"), ("water", "water_and_springs"), ("greatwall", "qi_great_wall")):
        raw = private / "geo" / f"zhangqiu_{slug}_wgs84.geojson"
        features = json.loads(raw.read_text("utf-8-sig"))["features"]
        detailed = adapt_layer(layer, features, gazetteer)
        filename = "zhangqiu_townships" if layer == "townships" else slug
        if layer != "townships":
            base = json.loads((site / "layers" / f"{filename}.geojson").read_text("utf-8-sig"))
            known = {f["properties"]["place_id"] for f in detailed}
            for feature in base["features"]:
                props = feature["properties"]
                pid = props.get("place_id")
                if pid in known:
                    continue
                if feature["geometry"]["type"] == "Point" and pid in points:
                    place = points[pid]
                    feature["geometry"]["coordinates"] = place["coordinates"]
                    props.update(evidence=place["evidence"], precision=place["precision"])
                else:
                    props.update(reference=True, evidence="底图示意，仅作方位参考")
                detailed.append(feature)
        if layer == "townships" and len(detailed) != 18:
            raise ValueError("expected the registered 18 townships")
        files[filename] = detailed

    # Make the seat and the corresponding entry use the same provisional coordinates.
    seats = json.loads((site / "layers" / "ancient_seats.geojson").read_text("utf-8-sig"))["features"]
    for feature in seats:
        props = feature["properties"]
        if props["feature_kind"] == "migration":
            feature["geometry"]["coordinates"] = [
                points[props[k]]["coordinates"] for k in ("from_place_id", "to_place_id")
            ]
        else:
            place = points[props["place_id"]]
            feature["geometry"]["coordinates"] = place["coordinates"]
            props.update(evidence=place["evidence"], precision=place["precision"])
    files["ancient_seats"] = seats

    target = site / "local" / "atlas"
    target.mkdir(parents=True, exist_ok=True)
    encoded = {}
    for name, features in files.items():
        for feat in features:
            checked_geometry(feat["geometry"], name)
        obj = {"type": "FeatureCollection", "attribution": CREDIT, "features": features}
        if name == "zhangqiu_townships":
            obj["location_checks"] = check_locations(features, points)
        blob = (json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(blob) > MAX_FILE_BYTES:
            raise ValueError(f"{name}: exceeds layer size limit")
        encoded[name] = blob
        counts[name] = len(features)
    for name, blob in encoded.items():
        path = target / f"{name}.geojson"
        write_atomic(path, blob)
    return counts


if __name__ == "__main__":
    print(json.dumps(prepare_atlas()))
