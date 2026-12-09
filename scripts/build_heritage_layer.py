#!/usr/bin/env python3
"""Build local-only heritage sites GeoJSON layer (208 records) and link report for AI Zhangqiu."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from entity_aliases import normalize_place_name  # noqa: E402
from places_registry import (  # noqa: E402
    ALLOWED_PRECISIONS,
    DEFAULT_TOWNSHIPS_GEOJSON,
    DISTRICT_TOLERANCE_KM,
    ZHANGQIU_WGS84_BOUNDS,
    distance_to_district_km,
    load_district_polygons,
    load_gazetteer_jsonl,
    resolve_place,
)

DEFAULT_INPUT = ROOT / "data" / "private" / "heritage" / "zhangqiu_wenbao_209.json"
DEFAULT_OVERRIDES = ROOT / "data" / "private" / "heritage" / "heritage_coord_overrides.jsonl"
DEFAULT_GAZETTEER = ROOT / "data" / "private" / "places_gazetteer.jsonl"
DEFAULT_ENTRIES = ROOT / "site" / "data" / "entries.local.json"
DEFAULT_OUTPUT = ROOT / "site" / "data" / "heritage_sites.local.json"
DEFAULT_REPORT = ROOT / "data" / "private" / "heritage" / "heritage_link_report.md"

HERITAGE_ATTRIBUTION = (
    "章丘区文物保护单位一览表（209处）；济南市文旅局国保/省保/市保名录；"
    "坐标 © OpenStreetMap contributors (ODbL) / Wikidata (CC0)"
)
ALLOWED_LEVELS = {"国家级", "省级", "市级", "区级", "已消失"}
NUMERIC_C_ID_RE = re.compile(r"^zq-place-\d+$")
LINKED_ENTRIES_CAP = 20

# Ordered longest/most-specific first so "西周"/"西汉"/"北齐"/"近现代" match before "周"/"汉"/"北朝"/"现代".
ERA_KEYWORDS: tuple[tuple[str, tuple[int, int]], ...] = (
    ("后李", (-6500, -5500)),
    ("北辛", (-5300, -4100)),
    ("大汶口", (-4100, -2600)),
    ("龙山", (-2600, -1900)),
    ("岳石", (-1900, -1500)),
    ("新石器", (-6500, -1900)),
    ("夏商", (-2070, -1046)),
    ("商周", (-1600, -256)),
    ("西周", (-1046, -771)),
    ("东周", (-770, -256)),
    ("春秋", (-770, -476)),
    ("战国", (-475, -221)),
    ("两汉", (-202, 220)),
    ("西汉", (-202, 8)),
    ("东汉", (25, 220)),
    ("秦汉", (-221, 220)),
    ("汉魏", (-202, 265)),
    ("魏晋", (220, 420)),
    ("南北朝", (420, 589)),
    ("北齐", (550, 577)),
    ("北朝", (386, 581)),
    ("隋唐", (581, 907)),
    ("五代", (907, 960)),
    ("宋元", (960, 1368)),
    ("宋金", (960, 1234)),
    ("金元", (1115, 1368)),
    ("明清", (1368, 1911)),
    ("近现代", (1840, 2026)),
    ("中华民国", (1912, 1949)),
    ("民国", (1912, 1949)),
    ("现代", (1949, 2026)),
    ("当代", (1949, 2026)),
    ("商", (-1600, -1046)),
    ("周", (-1046, -256)),
    ("秦", (-221, -206)),
    ("汉", (-202, 220)),
    ("晋", (266, 420)),
    ("隋", (581, 618)),
    ("唐", (618, 907)),
    ("宋", (960, 1279)),
    ("金", (1115, 1234)),
    ("元", (1271, 1368)),
    ("明", (1368, 1644)),
    ("清", (1644, 1911)),
)

YEAR_RANGE_RE = re.compile(
    r"(公元前)?(\d{3,4})\s*(?:年)?\s*[至\-—–~到]\s*(公元前)?(\d{3,4})\s*年?"
)
SINGLE_YEAR_RE = re.compile(r"(公元前)?(\d{3,4})\s*年")

HERITAGE_NAME_SUFFIX_RE = re.compile(
    r"(?:古遗址|遗址群|遗址|故城址|故城|城址|古墓群|汉墓群|画像石墓群|石墓群|墓群|古墓葬|墓葬|墓塔|墓碑|墓|"
    r"烈士陵园|烈士墓|纪念馆|纪念碑|纪念亭|革命旧址|老县委旧址|旧址|故居|家祠|宗祠|祠堂|祠|"
    r"古圩墙|圩墙|古楼|文昌阁|阁|禅寺|古寺|寺|庙|观|桥|造像|摩崖造像|石刻|石碑|碑刻|碑|洞|泉|书院|小学旧址|大院|窑址)$"
)
PAREN_RE = re.compile(r"[（(][^）)]*[）)]")
ADDRESS_VILLAGE_RE = re.compile(r"([\u4e00-\u9fff]{2,6}?(?:村|庄|集|店|屯|峪|埠|沟|崖|湾|口|寨|台|铺|营))")
ADDRESS_TOWNSHIP_RE = re.compile(r"([\u4e00-\u9fff]{2,5}?(?:街道办事处|街道|镇|乡))")
BROAD_TOWNSHIP_CORE = frozenset({
    "章丘", "明水", "绣惠", "刁镇", "埠村", "官庄", "文祖", "垛庄", "曹范",
    "龙山", "枣园", "普集", "相公庄", "圣井", "双山", "高官寨", "宁家埠", "白云湖", "黄河",
})


def _atomic_write_text(path: Path, text: str) -> None:
    if path.exists() and path.is_symlink():
        raise ValueError(f"Refusing symlink target: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        fp.write(text)
    tmp.replace(path)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def normalize_level(raw_level: str | None, raw_status: str | None = None) -> str:
    lvl = str(raw_level or "").strip()
    st = str(raw_status or "").strip()
    if "已消失" in lvl or "已消失" in st:
        return "已消失"
    for allowed in ("国家级", "省级", "市级", "区级"):
        if lvl == allowed or lvl.startswith(allowed):
            return allowed
    return lvl


def make_heritage_id(seq: Any, vanished_counter: list[int]) -> str:
    raw = str(seq or "").strip()
    if raw.isdigit():
        return f"zq-wb-{int(raw):03d}"
    m = re.search(r"消失[-—–_]?(\d+)", raw)
    if m:
        return f"zq-wb-x{int(m.group(1))}"
    vanished_counter[0] += 1
    return f"zq-wb-x{vanished_counter[0]}"


def _heritage_sort_key(heritage_id: str) -> tuple[int, int, str]:
    m_num = re.match(r"^zq-wb-(\d+)$", heritage_id)
    if m_num:
        return (0, int(m_num.group(1)), heritage_id)
    m_van = re.match(r"^zq-wb-x(\d+)$", heritage_id)
    if m_van:
        return (1, int(m_van.group(1)), heritage_id)
    return (2, 0, heritage_id)


def parse_era_range(era_label: str | None) -> tuple[int | None, int | None]:
    """Deterministically parse Chinese archaeological/dynastic era labels and numeric years."""
    text = str(era_label or "").strip()
    if not text:
        return (None, None)

    starts: list[int] = []
    ends: list[int] = []

    def _signed(bc_flag: str | None, digits: str) -> int | None:
        val = int(digits)
        if val == 0:
            return None
        return -val if bc_flag else val

    # 1. Explicit numeric year ranges & single years
    masked = text
    for m in YEAR_RANGE_RE.finditer(text):
        y1 = _signed(m.group(1), m.group(2))
        y2 = _signed(m.group(3), m.group(4))
        if y1 is not None and y2 is not None:
            starts.append(min(y1, y2))
            ends.append(max(y1, y2))
    masked = YEAR_RANGE_RE.sub(" ", masked)
    for m in SINGLE_YEAR_RE.finditer(masked):
        y = _signed(m.group(1), m.group(2))
        if y is not None:
            starts.append(y)
            ends.append(y)

    # 2. Dynastic / archaeological keywords (longest first, consuming matches to avoid substring double-hits)
    rem = masked
    for kw, (s, e) in ERA_KEYWORDS:
        if kw in rem:
            starts.append(s)
            ends.append(e)
            rem = rem.replace(kw, " ")

    if not starts or not ends:
        return (None, None)
    lo, hi = min(starts), max(ends)
    if lo == 0:
        lo = 1
    if hi == 0:
        hi = -1 if lo < 0 else 1
    return (lo, hi)


def strip_heritage_core_name(name: str) -> str:
    cleaned = PAREN_RE.sub("", str(name or "").strip()).strip()
    prev = None
    cur = cleaned
    while cur != prev:
        prev = cur
        cur = HERITAGE_NAME_SUFFIX_RE.sub("", cur).strip()
    return cur or cleaned


def resolve_heritage_place_id(
    name: str,
    address: str,
    gazetteer_overrides: dict[str, dict[str, Any]],
) -> tuple[str | None, str]:
    """Resolve heritage site to A/B place_id namespace (never C numeric ID)."""

    def _try(candidate: str) -> str | None:
        if not candidate or len(candidate.strip()) < 2:
            return None
        hit = resolve_place(candidate.strip(), gazetteer_overrides=gazetteer_overrides)
        if not hit:
            norm = normalize_place_name(candidate.strip())
            if norm and norm != candidate.strip():
                hit = resolve_place(norm, gazetteer_overrides=gazetteer_overrides)
        if hit and isinstance(hit.get("place_id"), str):
            pid = hit["place_id"]
            if NUMERIC_C_ID_RE.match(pid):
                raise ValueError(f"Forbidden numeric C-table place_id returned: {pid}")
            return pid
        return None

    # 1. Exact name
    pid = _try(name)
    if pid:
        return pid, "name_exact"
    no_paren = PAREN_RE.sub("", name).strip()
    if no_paren and no_paren != name:
        pid = _try(no_paren)
        if pid:
            return pid, "name_exact"

    # 2. Stripped suffix core name
    core = strip_heritage_core_name(name)
    if core and core != name:
        pid = _try(core)
        if pid:
            return pid, "name_core"
        # Also try removing directional suffix like 东/西/南/北/东南/西北 on site names (e.g. 西鹅庄北遗址 -> 西鹅庄)
        core_nodir = re.sub(r"(?:东南|东北|西南|西北|[东西南北])$", "", core).strip()
        if len(core_nodir) >= 2 and core_nodir != core:
            pid = _try(core_nodir)
            if pid:
                return pid, "name_core"

    # 3. Address regex (village/zhuang first, then street/town — linking only, NEVER upgrades precision)
    addr = str(address or "").strip()
    addr_clean = re.sub(r"^济南市?章丘(?:区|市|县)?", "", addr)
    for m in ADDRESS_VILLAGE_RE.finditer(addr_clean):
        cand = m.group(1)
        # Skip administrative prefixes captured inside a longer string
        for sub in (cand, re.sub(r"^.*?(?:街道办事处|街道|镇|乡)", "", cand)):
            pid = _try(sub)
            if pid:
                return pid, "address_village"
    for m in ADDRESS_TOWNSHIP_RE.finditer(addr_clean):
        pid = _try(m.group(1))
        if pid:
            return pid, "address_township"

    return None, "unresolved"


def load_overrides(path: Path | None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    overrides: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    if path is None or not path.is_file():
        return overrides, errors

    west, east, south, north = ZHANGQIU_WGS84_BOUNDS
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}:{line_no}: invalid JSON: {exc}")
            continue
        if not isinstance(obj, dict):
            errors.append(f"{path.name}:{line_no}: override must be a JSON object")
            continue
        hid = obj.get("heritage_id")
        if not isinstance(hid, str) or not hid.strip():
            errors.append(f"{path.name}:{line_no}: heritage_id is required")
            continue
        if hid in overrides:
            errors.append(f"{path.name}:{line_no}: duplicate override for {hid}")
            continue
        coords = obj.get("coordinates")
        if (
            not isinstance(coords, list)
            or len(coords) != 2
            or any(type(v) not in (int, float) for v in coords)
            or not (west <= float(coords[0]) <= east and south <= float(coords[1]) <= north)
        ):
            errors.append(
                f"{path.name}:{line_no} ({hid}): coordinates {coords!r} out of ZHANGQIU_WGS84_BOUNDS"
            )
            continue
        if obj.get("crs") != "WGS84":
            errors.append(f"{path.name}:{line_no} ({hid}): crs must be 'WGS84'")
            continue
        prec = obj.get("precision")
        if prec not in ALLOWED_PRECISIONS:
            errors.append(f"{path.name}:{line_no} ({hid}): invalid precision {prec!r}")
            continue
        ev = obj.get("evidence")
        if not isinstance(ev, str) or not ev.strip():
            errors.append(f"{path.name}:{line_no} ({hid}): non-empty evidence is required")
            continue
        overrides[hid] = obj
    return overrides, errors


def build_entry_index(entries_path: Path | None) -> dict[str, list[tuple[str, str]]]:
    """Map place_id -> list[(entry_id, searchable_text)] from entries.local.json."""
    by_place: dict[str, list[tuple[str, str]]] = defaultdict(list)
    if entries_path is None or not entries_path.is_file():
        return by_place
    data = json.loads(entries_path.read_text(encoding="utf-8"))
    for entry in data.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        eid = entry.get("entry_id")
        if not isinstance(eid, str) or not eid:
            continue
        text = " ".join(
            str(entry.get(k) or "") for k in ("title", "summary", "body")
        )
        seen_pids: set[str] = set()
        for pl in entry.get("places") or []:
            if not isinstance(pl, dict):
                continue
            pid = pl.get("place_id")
            if isinstance(pid, str) and pid and pid not in seen_pids:
                seen_pids.add(pid)
                by_place[pid].append((eid, text))
    return by_place


def link_entries_for_heritage(
    name: str,
    place_id: str | None,
    entries_by_place: dict[str, list[tuple[str, str]]],
) -> tuple[list[str], int]:
    if not place_id:
        return [], 0
    candidates = entries_by_place.get(place_id) or []
    if not candidates:
        return [], 0

    full_name = str(name or "").strip()
    no_paren = PAREN_RE.sub("", full_name).strip()
    core = strip_heritage_core_name(full_name)
    needles: list[str] = []
    for n in (full_name, no_paren):
        if len(n) >= 2 and n not in needles:
            needles.append(n)
    if len(core) >= 2 and core not in BROAD_TOWNSHIP_CORE and core not in needles:
        needles.append(core)

    matched: list[str] = []
    for eid, text in candidates:
        if any(needle in text for needle in needles):
            matched.append(eid)
    return matched[:LINKED_ENTRIES_CAP], len(matched)


def build_heritage_layer(
    *,
    input_json: Path = DEFAULT_INPUT,
    overrides_jsonl: Path | None = DEFAULT_OVERRIDES,
    gazetteer_jsonl: Path | None = DEFAULT_GAZETTEER,
    entries_json: Path | None = DEFAULT_ENTRIES,
    townships_geojson: Path | dict[str, Any] | None = DEFAULT_TOWNSHIPS_GEOJSON,
    district_tolerance_km: float = DISTRICT_TOLERANCE_KM,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """Build GeoJSON FeatureCollection, validation error list, and diagnostic summary."""
    errors: list[str] = []
    if not input_json.is_file():
        return {}, [f"Heritage input JSON not found: {input_json}"], {}

    raw_doc = json.loads(input_json.read_text(encoding="utf-8"))
    records = raw_doc.get("records")
    if not isinstance(records, list):
        return {}, [f"{input_json}: expected top-level 'records' list"], {}

    overrides, ov_errors = load_overrides(overrides_jsonl)
    errors.extend(ov_errors)

    gaz_overrides = load_gazetteer_jsonl(gazetteer_jsonl) if (gazetteer_jsonl and gazetteer_jsonl.is_file()) else {}
    entries_by_place = build_entry_index(entries_json)
    district_polygons = (
        load_district_polygons(townships_geojson)
        if townships_geojson is not None
        else None
    )

    west, east, south, north = ZHANGQIU_WGS84_BOUNDS
    features: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    vanished_counter = [0]

    level_counts: Counter[str] = Counter()
    precision_counts: Counter[str] = Counter()
    place_method_counts: Counter[str] = Counter()
    unresolved_places: list[dict[str, str]] = []
    coord_groups: dict[tuple[float, float], list[dict[str, str]]] = defaultdict(list)
    override_distances: list[dict[str, Any]] = []
    linked_summary: list[dict[str, Any]] = []
    district_inside = 0
    district_within_tol = 0
    district_violations: list[dict[str, Any]] = []
    overrides_applied = 0
    with_coords = 0
    without_coords = 0

    for idx, rec in enumerate(records, 1):
        if not isinstance(rec, dict):
            errors.append(f"records[{idx}]: must be an object")
            continue
        hid = make_heritage_id(rec.get("序号"), vanished_counter)
        if hid in seen_ids:
            errors.append(f"duplicate heritage_id: {hid}")
            continue
        seen_ids.add(hid)

        name = str(rec.get("名称") or "").strip()
        if not name:
            errors.append(f"{hid}: missing 名称")
            continue

        level = normalize_level(rec.get("现行核定级别"), rec.get("存续状态"))
        if level not in ALLOWED_LEVELS:
            errors.append(f"{hid} ({name}): invalid level {level!r}")
        level_counts[level] += 1

        htype = str(rec.get("类型") or "").strip()
        era_label = str(rec.get("时代") or "").strip()
        era_start, era_end = parse_era_range(era_label)
        address = str(rec.get("地址") or "").strip()
        status = str(rec.get("存续状态") or "").strip()

        orig_lon = rec.get("lon_wgs84")
        orig_lat = rec.get("lat_wgs84")
        lon = orig_lon
        lat = orig_lat
        precision = str(rec.get("coord_precision") or "").strip() or None
        evidence = str(rec.get("coord_evidence") or "").strip()

        if hid in overrides:
            ov = overrides[hid]
            lon, lat = float(ov["coordinates"][0]), float(ov["coordinates"][1])
            precision = str(ov["precision"])
            evidence = str(ov["evidence"]).strip()
            overrides_applied += 1
            dist_km: float | None = None
            if isinstance(orig_lon, (int, float)) and isinstance(orig_lat, (int, float)):
                dist_km = round(haversine_km(float(orig_lon), float(orig_lat), lon, lat), 3)
            override_distances.append(
                {
                    "heritage_id": hid,
                    "name": name,
                    "level": level,
                    "old_precision": str(rec.get("coord_precision") or "") or None,
                    "new_precision": precision,
                    "distance_km": dist_km,
                    "evidence": evidence,
                    "flag_gt_5km": bool(dist_km is not None and dist_km > 5.0),
                }
            )

        geometry: dict[str, Any] | None = None
        if lon is not None or lat is not None:
            if type(lon) not in (int, float) or type(lat) not in (int, float):
                errors.append(f"{hid} ({name}): invalid coordinate pair ({lon!r}, {lat!r})")
            else:
                lon_f, lat_f = float(lon), float(lat)
                if not (west <= lon_f <= east and south <= lat_f <= north):
                    errors.append(
                        f"{hid} ({name}): coordinates [{lon_f}, {lat_f}] out of ZHANGQIU_WGS84_BOUNDS"
                    )
                if district_polygons is not None:
                    dist_km = distance_to_district_km(lon_f, lat_f, district_polygons)
                    if dist_km == 0.0:
                        district_inside += 1
                    elif dist_km <= district_tolerance_km:
                        district_within_tol += 1
                    else:
                        district_violations.append(
                            {
                                "heritage_id": hid,
                                "name": name,
                                "level": level,
                                "coordinates": [round(lon_f, 6), round(lat_f, 6)],
                                "distance_km": round(dist_km, 3),
                            }
                        )
                        errors.append(
                            f"{hid} ({name}): coordinates [{lon_f}, {lat_f}] outside district polygon "
                            f"by {dist_km:.3f} km (> {district_tolerance_km:.1f} km tolerance)"
                        )
                if precision not in ALLOWED_PRECISIONS:
                    errors.append(f"{hid} ({name}): invalid coord_precision {precision!r}")
                if not evidence:
                    errors.append(f"{hid} ({name}): coord_evidence must be non-empty when coordinates set")
                geometry = {"type": "Point", "coordinates": [round(lon_f, 6), round(lat_f, 6)]}
                with_coords += 1
                precision_counts[str(precision)] += 1
                coord_groups[(round(lon_f, 5), round(lat_f, 5))].append(
                    {"heritage_id": hid, "name": name, "level": level, "precision": str(precision)}
                )
        else:
            without_coords += 1
            precision = None
            precision_counts["none"] += 1

        place_id, match_method = resolve_heritage_place_id(name, address, gaz_overrides)
        place_method_counts[match_method] += 1
        if place_id is None:
            unresolved_places.append({"heritage_id": hid, "name": name, "level": level, "address": address})

        linked_ids, linked_total = link_entries_for_heritage(name, place_id, entries_by_place)
        if linked_total > 0:
            linked_summary.append(
                {
                    "heritage_id": hid,
                    "name": name,
                    "level": level,
                    "place_id": place_id,
                    "linked_entry_count": linked_total,
                }
            )

        features.append(
            {
                "type": "Feature",
                "geometry": geometry,
                "properties": {
                    "heritage_id": hid,
                    "name": name,
                    "level": level,
                    "type": htype,
                    "era_label": era_label,
                    "era_start": era_start,
                    "era_end": era_end,
                    "address": address,
                    "status": status,
                    "coord_precision": precision,
                    "coord_evidence": evidence,
                    "place_id": place_id,
                    "linked_entry_ids": linked_ids,
                    "linked_entry_count": linked_total,
                },
            }
        )

    # Check if any override references an unknown heritage_id
    for ov_hid in sorted(overrides.keys()):
        if ov_hid not in seen_ids:
            errors.append(f"override references unknown heritage_id: {ov_hid}")

    features.sort(key=lambda f: _heritage_sort_key(f["properties"]["heritage_id"]))
    overlap_groups = [
        {"coord_5dp": list(coord), "count": len(items), "items": items}
        for coord, items in sorted(coord_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if len(items) > 1
    ]

    fc: dict[str, Any] = {
        "type": "FeatureCollection",
        "schema_version": 1,
        "attribution": HERITAGE_ATTRIBUTION,
        "generated_from": {
            "records_total": len(features),
            "with_coordinates": with_coords,
            "without_coordinates": without_coords,
            "overrides_applied": overrides_applied,
            "levels": dict(sorted(level_counts.items())),
            "precisions": dict(sorted(precision_counts.items())),
            "linked_sites": len(linked_summary),
        },
        "features": features,
    }
    diagnostics: dict[str, Any] = {
        "records_total": len(features),
        "with_coordinates": with_coords,
        "without_coordinates": without_coords,
        "overrides_applied": overrides_applied,
        "levels": dict(level_counts),
        "precisions": dict(precision_counts),
        "place_methods": dict(place_method_counts),
        "unresolved_places": unresolved_places,
        "overlap_groups": overlap_groups,
        "override_distances": override_distances,
        "linked_summary": sorted(linked_summary, key=lambda x: (-x["linked_entry_count"], x["heritage_id"])),
        "district_audit": {
            "enabled": district_polygons is not None,
            "tolerance_km": district_tolerance_km,
            "inside_count": district_inside,
            "within_tolerance_count": district_within_tol,
            "violations": district_violations,
        },
    }
    return fc, errors, diagnostics


def render_link_report_markdown(fc: dict[str, Any], diag: dict[str, Any]) -> str:
    lines: list[str] = [
        "# 章丘区文物保护单位图层与挂接报告（Phase A1/A2）",
        "",
        f"- **总单位数**：{diag['records_total']} 处（有坐标 {diag['with_coordinates']} 处，无坐标 {diag['without_coordinates']} 处）",
        f"- **已应用坐标覆写**：{diag['overrides_applied']} 处",
        f"- **已挂接 Tier-1 知识卡单位**：{len(diag['linked_summary'])} 处",
        f"- **坐标重叠组（5 位小数相同且数量 > 1）**：{len(diag['overlap_groups'])} 组",
        "",
        "## 1. 核定级别分布",
        "",
        "| 级别 | 数量 |",
        "| --- | ---: |",
    ]
    for lvl in ("国家级", "省级", "市级", "区级", "已消失"):
        lines.append(f"| {lvl} | {diag['levels'].get(lvl, 0)} |")

    lines.extend([
        "",
        "## 2. 坐标精度分布",
        "",
        "| 精度 (`coord_precision`) | 数量 |",
        "| --- | ---: |",
    ])
    for prec in ("exact_site", "village_center", "township_center", "approximate_area", "none"):
        lines.append(f"| `{prec}` | {diag['precisions'].get(prec, 0)} |")

    # Priority 66 (国/省/市) precision breakdown
    pri_feats = [f["properties"] for f in fc.get("features", []) if f["properties"]["level"] in {"国家级", "省级", "市级"}]
    pri_prec = Counter(p["coord_precision"] or "none" for p in pri_feats)
    lines.extend([
        "",
        f"### 重点 66 处（国/省/市保，实计 {len(pri_feats)} 处）精度分布",
        "",
        f"- `exact_site`: **{pri_prec.get('exact_site', 0)}** / {len(pri_feats)}",
        f"- `village_center`: {pri_prec.get('village_center', 0)}",
        f"- `township_center`: {pri_prec.get('township_center', 0)}",
        f"- `approximate_area`: {pri_prec.get('approximate_area', 0)}",
        "",
    ])
    non_exact_pri = [p for p in pri_feats if p["coord_precision"] != "exact_site"]
    if non_exact_pri:
        lines.extend([
            "#### 未达 `exact_site` 的重点单位及留存原因",
            "",
            "| 编号 | 级别 | 名称 | 当前精度 | 现有依据 / 未升精原因 |",
            "| --- | --- | --- | --- | --- |",
        ])
        for p in non_exact_pri:
            ev = p["coord_evidence"] or "待补"
            reason = (
                "线性跨镇遗存，属区域级标注"
                if p["coord_precision"] == "approximate_area"
                else f"OSM/Wikidata/A表无独立点位，按规保留原精度（{ev}）"
            )
            lines.append(f"| `{p['heritage_id']}` | {p['level']} | {p['name']} | `{p['coord_precision']}` | {reason} |")
        lines.append("")

    if diag["override_distances"]:
        lines.extend([
            "## 3. 坐标覆写与偏移审计",
            "",
            "| 编号 | 级别 | 名称 | 原精度 → 新精度 | 偏移距离 (km) | >5 km 复核 | 新坐标依据 |",
            "| --- | --- | --- | --- | ---: | :---: | --- |",
        ])
        for row in sorted(diag["override_distances"], key=lambda r: (-(r["distance_km"] or -1.0), r["heritage_id"])):
            dist_s = f"{row['distance_km']:.3f}" if row["distance_km"] is not None else "N/A"
            flag = "⚠️ 需复核" if row["flag_gt_5km"] else "OK"
            lines.append(
                f"| `{row['heritage_id']}` | {row['level']} | {row['name']} | "
                f"`{row['old_precision']}` → `{row['new_precision']}` | {dist_s} | {flag} | {row['evidence']} |"
            )
        lines.append("")

    lines.extend([
        f"## 4. 坐标重叠组（共 {len(diag['overlap_groups'])} 组）",
        "",
        "| 坐标 (5dp) | 数量 | 组内单位 |",
        "| --- | ---: | --- |",
    ])
    for grp in diag["overlap_groups"]:
        coord_s = f"`{grp['coord_5dp'][0]:.5f}, {grp['coord_5dp'][1]:.5f}`"
        members = "、".join(f"{it['name']}({it['heritage_id']})" for it in grp["items"])
        lines.append(f"| {coord_s} | {grp['count']} | {members} |")

    lines.extend([
        "",
        f"## 5. Tier-1 知识卡挂接统计（共 {len(diag['linked_summary'])} 处命中）",
        "",
        f"- `place_id` 解析方式分布：{json.dumps(diag['place_methods'], ensure_ascii=False)}",
        "",
        "| 编号 | 级别 | 名称 | `place_id` | 关联卡片数 |",
        "| --- | --- | --- | --- | ---: |",
    ])
    for row in diag["linked_summary"][:40]:
        lines.append(
            f"| `{row['heritage_id']}` | {row['level']} | {row['name']} | `{row['place_id']}` | {row['linked_entry_count']} |"
        )

    lines.extend([
        "",
        f"## 6. 未解析 `place_id` 名单（共 {len(diag['unresolved_places'])} 处）",
        "",
        "| 编号 | 级别 | 名称 | 地址 |",
        "| --- | --- | --- | --- |",
    ])
    for row in diag["unresolved_places"]:
        lines.append(f"| `{row['heritage_id']}` | {row['level']} | {row['name']} | {row['address']} |")

    da = diag.get("district_audit") or {}
    lines.extend([
        "",
        "## 7. 区界校验",
        "",
        f"- 校验基准：`site/layers/zhangqiu_townships.geojson`（18 镇街并集，边界容差 `{da.get('tolerance_km', DISTRICT_TOLERANCE_KM):.1f} km`）",
        f"- 镇街多边形内：**{da.get('inside_count', 0)}** 处；边界容差内（≤{da.get('tolerance_km', DISTRICT_TOLERANCE_KM):.1f} km）：**{da.get('within_tolerance_count', 0)}** 处；越界违规：**{len(da.get('violations') or [])}** 处",
    ])
    if da.get("violations"):
        lines.extend([
            "",
            "| 编号 | 级别 | 名称 | 坐标 | 距区界 (km) |",
            "| --- | --- | --- | --- | ---: |",
        ])
        for v in da["violations"]:
            lines.append(
                f"| `{v['heritage_id']}` | {v['level']} | {v['name']} | `{v['coordinates'][0]}, {v['coordinates'][1]}` | {v['distance_km']:.3f} |"
            )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Read-only wenbao JSON source")
    parser.add_argument("--overrides", type=Path, default=DEFAULT_OVERRIDES, help="Optional coord overrides JSONL")
    parser.add_argument("--gazetteer", type=Path, default=DEFAULT_GAZETTEER, help="B gazetteer JSONL")
    parser.add_argument("--entries", type=Path, default=DEFAULT_ENTRIES, help="Local Tier-1 entries JSON")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output GeoJSON path")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT, help="Output Markdown link report")
    parser.add_argument(
        "--townships",
        type=Path,
        default=DEFAULT_TOWNSHIPS_GEOJSON,
        help="Public townships GeoJSON used for district-polygon containment checks",
    )
    parser.add_argument("--check", action="store_true", help="Validate only and print stats without writing files")
    args = parser.parse_args(argv)

    fc, errors, diag = build_heritage_layer(
        input_json=args.input,
        overrides_jsonl=args.overrides,
        gazetteer_jsonl=args.gazetteer,
        entries_json=args.entries,
        townships_geojson=args.townships,
    )
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print(
        f"Heritage layer validated: total={diag['records_total']}, with_coords={diag['with_coordinates']}, "
        f"without_coords={diag['without_coordinates']}, overrides={diag['overrides_applied']}, "
        f"linked_sites={len(diag['linked_summary'])}, overlap_groups={len(diag['overlap_groups'])}, "
        f"levels={diag['levels']}, precisions={diag['precisions']}"
    )
    if not args.check:
        _atomic_write_json(args.output, fc)
        _atomic_write_text(args.report, render_link_report_markdown(fc, diag))
        print(f"Wrote {args.output} and {args.report}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
