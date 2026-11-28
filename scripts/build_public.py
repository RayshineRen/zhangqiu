#!/usr/bin/env python3
"""Build an explicit public-only file set. This does not deploy or publish anything."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from validate_public import validate

FILES = ('index.html', 'styles.css', 'app.js', 'data/catalog.json', 'data/entries.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='dist/public')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    site = root / 'site'
    output = Path(args.output).resolve()
    if output == site or site in output.parents:
        parser.error('build output must be outside the source site directory')
    if output.exists() and any(output.iterdir()):
        parser.error('choose an empty output directory; existing files are never removed automatically')
    catalog = json.loads((site / 'data/catalog.json').read_text('utf-8'))
    entries = json.loads((site / 'data/entries.json').read_text('utf-8'))
    errors = validate(catalog, entries)
    if errors:
        parser.error('; '.join(errors))
    receipts = {}
    for name in FILES:
        source = site / name
        if source.is_symlink():
            parser.error('symlink source not permitted: ' + name)
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        receipts[name] = hashlib.sha256(destination.read_bytes()).hexdigest()
    print(json.dumps({'output': str(output), 'public_files': receipts, 'private_files_included': False}, indent=2))


if __name__ == '__main__':
    main()
