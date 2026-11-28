#!/usr/bin/env python3
"""Validate public catalog and evidence references before local preview or publication."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit


def validate(catalog, content):
    errors = []
    sources = catalog.get('sources', [])
    source_map = {}
    for source in sources:
        sid = source.get('source_id')
        if not sid or sid in source_map:
            errors.append(f'duplicate or empty source_id: {sid}')
        source_map[sid] = source
        if not source.get('title'):
            errors.append(f'{sid}: title is required')
        if source.get('page_count') is not None and (
                type(source['page_count']) is not int or source['page_count'] < 1):
            errors.append(f'{sid}: invalid page_count')
        if source.get('public_fulltext') is not False:
            errors.append(f'{sid}: public catalog must explicitly exclude full-book text')
        for key in ('drive_file_id', 'drive_url', 'local_path', 'original_filename', 'access_token', 'refresh_token'):
            if key in source:
                errors.append(f'{sid}: private field in public catalog: {key}')
    seen = set()
    for entry in content.get('entries', []):
        eid = entry.get('entry_id')
        if not eid or eid in seen:
            errors.append(f'duplicate or empty entry_id: {eid}')
        seen.add(eid)
        if entry.get('status') == 'published' and entry.get('verification_status') != 'reviewed':
            errors.append(f'{eid}: published entry must be reviewed')
        citations = entry.get('citations', [])
        if entry.get('status') == 'published' and not citations:
            errors.append(f'{eid}: published entry has no evidence')
        for citation in citations:
            source = source_map.get(citation.get('source_id'))
            page = citation.get('physical_page', citation.get('pdf_page'))
            if not source:
                errors.append(f'{eid}: unknown citation source')
            elif type(page) is not int or page < 1 or (
                    source.get('page_count') is not None and page > source['page_count']):
                errors.append(f'{eid}: citation page outside source')
            elif page in source.get('excluded_from_knowledge_pages', []):
                errors.append(f'{eid}: file-conversion page cannot support a history claim')
            url = citation.get('public_url')
            if url and urlsplit(url).scheme not in ('http', 'https'):
                errors.append(f'{eid}: unsupported citation URL')
        start, end = entry.get('start_year'), entry.get('end_year')
        if start == 0 or end == 0:
            errors.append(f'{eid}: historical year numbering has no year zero')
        if start is not None and end is not None and start > end:
            errors.append(f'{eid}: reversed date range')
        for place in entry.get('places', []):
            coordinates = place.get('coordinates')
            if coordinates is None:
                continue
            if (not isinstance(coordinates, list) or len(coordinates) != 2 or
                    any(type(v) not in (int, float) for v in coordinates) or
                    not -180 <= coordinates[0] <= 180 or not -90 <= coordinates[1] <= 90):
                errors.append(f'{eid}: coordinates must be [longitude, latitude]')
            if not place.get('crs') or not place.get('evidence') or not place.get('precision'):
                errors.append(f'{eid}: coordinates lack CRS, precision or evidence')
        for asset in entry.get('assets', []):
            if entry.get('status') == 'published' and asset.get('public_status') != 'approved':
                errors.append(f'{eid}: unpublished asset in a published entry')
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', default=str(Path(__file__).resolve().parents[1] / 'site'))
    args = parser.parse_args()
    site = Path(args.site)
    catalog = json.loads((site / 'data/catalog.json').read_text('utf-8'))
    content = json.loads((site / 'data/entries.json').read_text('utf-8'))
    errors = validate(catalog, content)
    for path in site.rglob('*'):
        if path.is_file() and (path.suffix.lower() in {'.pdf', '.traineddata', '.onnx'} or path.name in {'pages.jsonl', 'manifest.json', 'images.zip'}):
            errors.append(f'private ingestion artifact inside site: {path.relative_to(site)}')
    if errors:
        for error in errors:
            print('ERROR:', error)
        return 1
    print(f"Validated {len(catalog['sources'])} sources and {len(content['entries'])} site entries; no private corpus artifacts in site.")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
