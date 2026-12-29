#!/usr/bin/env python3
"""Validate public catalog and evidence references before local preview or publication."""
import argparse
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

ALLOWED_PRECISIONS = {'exact_site', 'village_center', 'township_center', 'approximate_area'}
PUBLIC_WGS84_BOUNDS = (116.5, 118.5, 36.0, 37.6)


def validate(catalog, content, *, public_only=False):
    errors = []
    if not isinstance(catalog, dict) or not isinstance(catalog.get('sources'), list):
        return ['catalog must contain a sources list']
    if not isinstance(content, dict) or not isinstance(content.get('entries'), list):
        return ['entries.json must contain an entries list']
    sources = catalog['sources']
    source_map = {}
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get('source_id'), str):
            errors.append('source must have a string source_id')
            continue
        sid = source.get('source_id')
        if not sid or sid in source_map:
            errors.append(f'duplicate or empty source_id: {sid}')
        source_map[sid] = source
        if not source.get('title'):
            errors.append(f'{sid}: title is required')
        if source.get('page_count') is not None and (
                type(source['page_count']) is not int or source['page_count'] < 1):
            errors.append(f'{sid}: invalid page_count')
        if source.get('page_kind', 'pdf') not in ('pdf', 'logical'):
            errors.append(f'{sid}: invalid page_kind')
        excluded = source.get('excluded_from_knowledge_pages', [])
        if not isinstance(excluded, list) or any(type(p) is not int or p < 1 for p in excluded):
            errors.append(f'{sid}: invalid excluded_from_knowledge_pages')
        if source.get('public_fulltext') is not False:
            errors.append(f'{sid}: public catalog must explicitly exclude full-book text')
        for key in ('drive_file_id', 'drive_url', 'local_path', 'original_filename', 'access_token', 'refresh_token'):
            if key in source:
                errors.append(f'{sid}: private field in public catalog: {key}')
    seen = set()
    for entry in content.get('entries', []):
        if not isinstance(entry, dict) or not isinstance(entry.get('entry_id'), str):
            errors.append('entry must have a string entry_id')
            continue
        eid = entry.get('entry_id')
        if public_only and entry.get('status') != 'published':
            errors.append(f'{eid}: public entries must be published')
        if not eid or eid in seen:
            errors.append(f'duplicate or empty entry_id: {eid}')
        seen.add(eid)
        if entry.get('status') == 'published' and entry.get('verification_status') != 'reviewed':
            errors.append(f'{eid}: published entry must be reviewed')
        citations = entry.get('citations', [])
        if entry.get('status') == 'published' and not citations:
            errors.append(f'{eid}: published entry has no evidence')
        if not isinstance(citations, list):
            errors.append(f'{eid}: citations must be a list')
            continue
        for citation in citations:
            if not isinstance(citation, dict) or not isinstance(citation.get('source_id'), str):
                errors.append(f'{eid}: invalid citation')
                continue
            source = source_map.get(citation['source_id'])
            page = citation.get('physical_page', citation.get('pdf_page'))
            if not source:
                errors.append(f'{eid}: unknown citation source')
            elif type(page) is not int or page < 1 or (
                    type(source.get('page_count')) is int and page > source['page_count']):
                errors.append(f'{eid}: citation page outside source')
            elif isinstance(source.get('excluded_from_knowledge_pages'), list) and page in source['excluded_from_knowledge_pages']:
                errors.append(f'{eid}: file-conversion page cannot support a history claim')
            url = citation.get('public_url')
            if url and (not isinstance(url, str) or urlsplit(url).scheme not in ('http', 'https')):
                errors.append(f'{eid}: unsupported citation URL')
        start, end = entry.get('start_year'), entry.get('end_year')
        if any(y is not None and type(y) is not int for y in (start, end)):
            errors.append(f'{eid}: years must be integers or null')
        elif start == 0 or end == 0:
            errors.append(f'{eid}: historical year numbering has no year zero')
        elif start is not None and end is not None and start > end:
            errors.append(f'{eid}: reversed date range')
        if not isinstance(entry.get('places', []), list) or not isinstance(entry.get('assets', []), list):
            errors.append(f'{eid}: places and assets must be lists')
            continue
        for place in entry.get('places', []):
            if not isinstance(place, dict):
                errors.append(f'{eid}: place must be an object')
                continue
            pid = place.get('place_id')
            if isinstance(pid, str) and pid.startswith('zq-place-') and pid.removeprefix('zq-place-').isdigit():
                errors.append(f'{eid}: numeric reference table place_id cannot be used')
            coordinates = place.get('coordinates')
            if coordinates is None:
                continue
            west, east, south, north = PUBLIC_WGS84_BOUNDS
            if (not isinstance(coordinates, list) or len(coordinates) != 2 or
                    any(type(v) not in (int, float) for v in coordinates) or
                    not (west <= coordinates[0] <= east and south <= coordinates[1] <= north)):
                errors.append(f'{eid}: coordinates must be [longitude, latitude] within Zhangqiu WGS84 bounds')
            if place.get('crs') != 'WGS84':
                errors.append(f'{eid}: coordinates require crs="WGS84"')
            if place.get('precision') not in ALLOWED_PRECISIONS:
                errors.append(f'{eid}: coordinates require precision in {sorted(ALLOWED_PRECISIONS)}')
            if not isinstance(place.get('evidence'), str) or not place['evidence'].strip():
                errors.append(f'{eid}: coordinates require non-empty evidence')
            if entry.get('status') == 'published' and place.get('verification_status') != 'reviewed':
                errors.append(f'{eid}: published place with coordinates must have verification_status="reviewed"')
        for asset in entry.get('assets', []):
            if not isinstance(asset, dict):
                errors.append(f'{eid}: asset must be an object')
                continue
            if (entry.get('status') == 'published' or public_only) and asset.get('public_status') != 'approved':
                errors.append(f'{eid}: unpublished asset in a published entry')
            asset_license = asset.get('license')
            if isinstance(asset_license, str) and asset_license.strip().lower() in {'copyrighted_reference_only', 'all_rights_reserved', 'not_cleared'}:
                if public_only or entry.get('status') == 'published' or asset.get('public_status') == 'approved':
                    errors.append(f'{eid}: copyrighted_reference_only asset cannot be approved or published')
            for key in ('drive_file_id', 'drive_url', 'local_path', 'local_original_path', 'original_filename', 'exif_gps_wgs84', 'source_rel_path', 'takeout_metadata', 'back_inscription_ocr', 'access_token', 'refresh_token', 'source_url'):
                if key in asset:
                    errors.append(f'{eid}: private field in asset: {key}')
            raw_path = asset.get('path')
            if isinstance(raw_path, str) and raw_path.strip():
                rel_p = PurePosixPath(raw_path.replace('\\', '/'))
                if rel_p.is_absolute() or '..' in rel_p.parts:
                    errors.append(f'{eid}: invalid asset path: {raw_path}')
                elif rel_p.parts and rel_p.parts[0].lower() == 'local' and (
                        public_only or entry.get('status') == 'published' or asset.get('public_status') == 'approved'):
                    errors.append(f'{eid}: local-only asset path cannot be approved or published: {raw_path}')
    return errors


def validate_eras(eras_payload):
    errors = []
    if not isinstance(eras_payload, dict):
        return ['eras.json root must be a JSON object']
    for key in ('drive_file_id', 'drive_url', 'local_path', 'original_filename', 'access_token', 'refresh_token'):
        if key in eras_payload:
            errors.append(f'eras.json: private field in public eras: {key}')
    eras = eras_payload.get('eras')
    if not isinstance(eras, list) or not eras:
        return errors + ['eras.json: eras must be a non-empty list']
    seen_ids = set()
    previous_end = None
    for idx, era in enumerate(eras):
        if not isinstance(era, dict):
            errors.append(f'eras[{idx}]: must be an object')
            continue
        era_id = era.get('era_id')
        if not isinstance(era_id, str) or not era_id.strip():
            errors.append(f'eras[{idx}]: era_id is required')
        elif era_id in seen_ids:
            errors.append(f'eras[{idx}]: duplicate era_id: {era_id}')
        else:
            seen_ids.add(era_id)
        for req in ('label', 'short_label', 'seat_label', 'headline', 'summary'):
            val = era.get(req)
            if not isinstance(val, str) or not val.strip():
                errors.append(f'{era_id or idx}: {req} is required')
        start = era.get('start_year')
        end = era.get('end_year')
        if type(start) is not int or type(end) is not int:
            errors.append(f'{era_id or idx}: start_year and end_year must be integers')
        else:
            if start == 0 or end == 0:
                errors.append(f'{era_id or idx}: historical year numbering has no year zero')
            if start > end:
                errors.append(f'{era_id or idx}: reversed era year range')
            if previous_end is not None and start <= previous_end:
                errors.append(f'{era_id or idx}: eras must be chronological and disjoint')
            previous_end = end
        seats = era.get('active_seat_place_ids')
        if not isinstance(seats, list) or any(not isinstance(pid, str) or not pid.strip() for pid in seats):
            errors.append(f'{era_id or idx}: active_seat_place_ids must be a list of strings')
    return errors


def validate_eras_with_seats(eras_payload, seats_geojson):
    errors = []
    if not isinstance(eras_payload, dict) or not isinstance(eras_payload.get('eras'), list):
        return ['eras.json must contain an eras list for seat validation']
    if not isinstance(seats_geojson, dict) or not isinstance(seats_geojson.get('features'), list):
        return ['ancient_seats.geojson must be a FeatureCollection with features']
    seats_by_id = {}
    for feat in seats_geojson.get('features', []):
        if not isinstance(feat, dict):
            continue
        geom = feat.get('geometry') or {}
        props = feat.get('properties') or {}
        if props.get('feature_kind') == 'migration' or geom.get('type') != 'Point':
            continue
        pid = props.get('place_id')
        if isinstance(pid, str) and pid.strip():
            seats_by_id[pid] = props
    for era in eras_payload.get('eras', []):
        if not isinstance(era, dict):
            continue
        era_id = era.get('era_id') or '<unknown>'
        e_start, e_end = era.get('start_year'), era.get('end_year')
        for pid in era.get('active_seat_place_ids') or []:
            seat = seats_by_id.get(pid)
            if not seat:
                errors.append(f'{era_id}: active_seat_place_id {pid!r} not found in ancient_seats.geojson')
                continue
            s_start, s_end = seat.get('start_year'), seat.get('end_year')
            if type(e_start) is int and type(e_end) is int and type(s_start) is int and type(s_end) is int:
                if s_start > e_end or s_end < e_start:
                    errors.append(
                        f'{era_id}: seat {pid!r} span ({s_start}..{s_end}) does not overlap era ({e_start}..{e_end})'
                    )
    return errors


def validate_hillshade_meta(meta):
    errors = []
    if not isinstance(meta, dict):
        return ['layers/hillshade.json: must be a JSON object']
    for key in ('drive_file_id', 'drive_url', 'local_path', 'original_filename', 'access_token', 'refresh_token', 'cache_dir'):
        if key in meta:
            errors.append(f'layers/hillshade.json: private field in hillshade metadata: {key}')
    bounds = meta.get('bounds')
    if not isinstance(bounds, dict):
        errors.append('layers/hillshade.json: bounds object is required')
    else:
        vals = [bounds.get(k) for k in ('minLon', 'maxLon', 'minLat', 'maxLat')]
        if any(type(v) not in (int, float) for v in vals):
            errors.append('layers/hillshade.json: bounds must contain numeric minLon, maxLon, minLat, maxLat')
        else:
            min_lon, max_lon, min_lat, max_lat = vals
            west, east, south, north = PUBLIC_WGS84_BOUNDS
            if not (min_lon < max_lon and min_lat < max_lat):
                errors.append('layers/hillshade.json: invalid bounds ordering')
            elif not (west <= min_lon and max_lon <= east and south <= min_lat and max_lat <= north):
                errors.append('layers/hillshade.json: bounds outside Zhangqiu WGS84 limits')
    attr = meta.get('attribution')
    if not isinstance(attr, str) or not attr.strip():
        errors.append('layers/hillshade.json: non-empty attribution is required')
    for dim in ('width', 'height'):
        val = meta.get(dim)
        if type(val) is not int or val < 1:
            errors.append(f'layers/hillshade.json: {dim} must be a positive integer')
    return errors


def validate_webp_bytes(data, label='layers/hillshade.webp'):
    if not isinstance(data, (bytes, bytearray)) or len(data) < 12 or data[:4] != b'RIFF' or data[8:12] != b'WEBP':
        return [f'{label}: invalid WebP magic header']
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', default=str(Path(__file__).resolve().parents[1] / 'site'))
    args = parser.parse_args()
    site = Path(args.site)
    from build_public import collect_public_files

    errors = []
    try:
        files = collect_public_files(site)
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    for path in site.rglob('*'):
        if path.is_file() and (path.suffix.lower() in {'.pdf', '.traineddata', '.onnx'} or path.name in {'pages.jsonl', 'manifest.json', 'images.zip'}):
            errors.append(f'private ingestion artifact inside site: {path.relative_to(site)}')
    if errors:
        for error in errors:
            print('ERROR:', error)
        return 1
    print(f"Validated {len(files)} public site files and their evidence references.")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
