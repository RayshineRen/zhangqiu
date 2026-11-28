#!/usr/bin/env python3
"""Run/resume a local private PDF registry without publishing or uploading anything."""
import argparse
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('registry', help='Private JSON array of source_id, title, local_path')
    parser.add_argument('--output', required=True)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--ocr-engine', choices=['rapidocr', 'tesseract'], default='rapidocr')
    parser.add_argument('--dpi', type=int, default=180)
    parser.add_argument('--force-ocr', action='store_true')
    parser.add_argument('--tessdata-dir')
    parser.add_argument('--ocr-lang', default='chi_sim')
    args = parser.parse_args()
    sources = json.loads(Path(args.registry).read_text('utf-8'))
    if not isinstance(sources, list) or not sources:
        parser.error('registry must be a nonempty JSON array')
    identifiers = [source['source_id'] for source in sources]
    if len(set(identifiers)) != len(identifiers):
        parser.error('duplicate source_id in registry')
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    summary = []
    for source in sources:
        destination = output / source['source_id']
        command = [sys.executable, str(Path(__file__).with_name('ingest_pdf.py')),
                   source['local_path'], '--source-id', source['source_id'],
                   '--title', source['title'], '--output', str(destination),
                   '--workers', str(args.workers), '--ocr-engine', args.ocr_engine,
                   '--dpi', str(args.dpi), '--ocr-lang', args.ocr_lang]
        for key, flag in [('original_filename', '--original-name'),
                          ('drive_url', '--source-url'), ('drive_file_id', '--drive-file-id')]:
            if source.get(key):
                command.extend([flag, source[key]])
        if args.force_ocr:
            command.append('--force-ocr')
        if args.tessdata_dir:
            command.extend(['--tessdata-dir', args.tessdata_dir])
        print(json.dumps({'event': 'batch_source', 'source_id': source['source_id']}, ensure_ascii=False), flush=True)
        result = subprocess.run(command, check=False)
        manifest_path = destination / 'manifest.json'
        manifest = json.loads(manifest_path.read_text('utf-8')) if manifest_path.exists() else {}
        row = {'source_id': source['source_id'], 'returncode': result.returncode,
               'status': manifest.get('status', 'failed'), 'page_count': manifest.get('page_count'),
               'updated_at': dt.datetime.now(dt.timezone.utc).isoformat()}
        summary.append(row)
        temporary = output / '.batch_summary.json.tmp'
        temporary.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', 'utf-8')
        temporary.replace(output / 'batch_summary.json')
    return 0 if all(row['returncode'] == 0 and row['status'] == 'done' for row in summary) else 2


if __name__ == '__main__':
    raise SystemExit(main())
