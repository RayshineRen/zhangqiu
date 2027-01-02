#!/usr/bin/env python3
"""Verify that Git-tracked files obey public repository privacy and size boundaries."""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from catalog_specs import CANONICAL_BOOK_SLUGS  # noqa: E402
from validate_collation_checklist import DRIVE_ID_RE  # noqa: E402

FORBIDDEN_PREFIXES = (
    "data/private/",
    "data/raw/",
    "data/pdfs/",
    "data/parsed/",
    "docs/private/",
    "site/local/",
    "site/assets/photos/",
    "site/assets/aerial/",
    "site/assets/gallery/",
    "knowledge/private/",
    "inbox/",
    "dist/",
    "local-dev/",
)
FORBIDDEN_SUFFIXES = (
    ".pdf",
    ".zip",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".onnx",
    ".traineddata",
    ".pem",
    ".key",
    ".sqlite",
    ".sqlite3",
    ".local.json",
    ".dng",
    ".cr2",
    ".cr3",
    ".nef",
    ".arw",
    ".heic",
    ".heif",
    ".psd",
    ".tif",
    ".tiff",
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".webm",
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
)
TRACKED_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif")
ALLOWED_PUBLIC_REPO_IMAGES = frozenset({"site/layers/hillshade.webp"})
FORBIDDEN_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private ebook source marker", re.compile(r"\b(?:z-library\.sk|1lib\.sk|z-lib\.sk)\b", re.IGNORECASE)),
    ("Google OAuth client secret", re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{20,}\b")),
    ("Google API key", re.compile(r"\bAIzaSy[A-Za-z0-9_-]{30,}\b")),
    ("Google OAuth access token", re.compile(r"\bya29\.[A-Za-z0-9._-]{30,}\b")),
    ("PEM private key header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
DEFAULT_MAX_FILE_BYTES = 512 * 1024
SITE_TEMPLATES = {
    "site/data/catalog.json": {"schema_version": 1, "project": "AI 章丘", "batch_status": "empty", "sources": []},
    "site/data/entries.json": {"schema_version": 1, "entries": []},
}
PRIVATE_FILENAMES = {
    "pdf_sources.json", "pdf_volumes.json", "canonical_entries.jsonl", "photo_manifest.jsonl",
    "media_manifest.jsonl", "panoramas.json", "direct_gallery.json",
    "corpus_collation_checklist.jsonl", "places_gazetteer.jsonl", "full.md", "content_list.json",
}


def list_tracked_files(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    return [item for item in raw.split("\0") if item]


def list_staged_files(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    return [item for item in raw.split("\0") if item]


def list_untracked_public_files(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    return [item for item in raw.split("\0") if item]


def scan_files(
    repo_root: Path,
    rel_paths: list[str],
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    staged: bool = False,
) -> list[str]:
    errors: list[str] = []
    allowed_slugs = set(CANONICAL_BOOK_SLUGS.values())
    modes = {}
    if staged and rel_paths:
        ls_files = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=repo_root)
        for record in ls_files.decode("utf-8", errors="surrogateescape").split("\0"):
            if record:
                header, name = record.split("\t", 1)
                modes[name] = header.split(" ", 1)[0]

    for rel in rel_paths:
        posix_rel = PurePosixPath(rel).as_posix()
        lower_rel = posix_rel.lower()
        file_path = repo_root / rel
        if (staged and modes.get(rel) not in {"100644", "100755"}) or (
                not staged and (file_path.is_symlink() or file_path.resolve() != repo_root.resolve() / rel)):
            errors.append(f"{posix_rel}: linked or non-regular file cannot be published")
            continue
        if not staged and not file_path.is_file():
            continue

        if any(lower_rel.startswith(pfx) for pfx in FORBIDDEN_PREFIXES):
            errors.append(f"{posix_rel}: file inside forbidden private directory")
            continue
        filename = PurePosixPath(lower_rel).name
        if filename == ".env" or (filename.startswith(".env.") and filename != ".env.example"):
            errors.append(f"{posix_rel}: environment secret file must not be tracked")
            continue
        if (filename in PRIVATE_FILENAMES or re.fullmatch(r"site/data/(?:notes|entries|places)-[0-9a-f]{20}\.json", lower_rel)):
            errors.append(f"{posix_rel}: private data or release part must stay outside Git")
            continue
        if lower_rel.endswith(FORBIDDEN_SUFFIXES) or ".local." in filename:
            errors.append(f"{posix_rel}: forbidden private/binary file suffix")
            continue
        if lower_rel.endswith(TRACKED_IMAGE_SUFFIXES) and lower_rel not in ALLOWED_PUBLIC_REPO_IMAGES:
            errors.append(f"{posix_rel}: binary image file must not be tracked in public Git repository")
            continue

        if staged:
            size = int(subprocess.check_output(["git", "cat-file", "-s", f":{rel}"], cwd=repo_root))
        else:
            size = file_path.stat().st_size
        if size > max_file_bytes:
            errors.append(
                f"{posix_rel}: tracked file size ({size:,} B) exceeds {max_file_bytes:,} B public limit"
            )
            continue

        try:
            raw = (subprocess.check_output(["git", "cat-file", "blob", f":{rel}"], cwd=repo_root)
                   if staged else file_path.read_bytes())
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            if lower_rel in SITE_TEMPLATES:
                errors.append(f"{posix_rel}: expected a UTF-8 site template")
            continue

        if lower_rel in SITE_TEMPLATES:
            try:
                template = json.loads(text)
            except ValueError:
                template = None
            if template != SITE_TEMPLATES[lower_rel]:
                errors.append(f"{posix_rel}: Git must keep the empty site template")

        is_test_or_guard = posix_rel.startswith("tests/") or posix_rel == "scripts/check_repo_boundary.py"
        for label, pattern in FORBIDDEN_TEXT_PATTERNS:
            if is_test_or_guard and label == "private ebook source marker":
                continue
            if posix_rel == "scripts/merge_entry_shards.py" and label == "private ebook source marker":
                continue
            if pattern.search(text):
                errors.append(f"{posix_rel}: detected {label}")

        if not is_test_or_guard:
            for token in DRIVE_ID_RE.findall(text):
                if token not in allowed_slugs:
                    errors.append(f"{posix_rel}: suspected Google Drive file ID")
                    break

    return errors


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Git repository root")
    parser.add_argument(
        "--staged",
        action="store_true",
        help="Scan only Git-staged files (ideal for pre-commit hooks)",
    )
    parser.add_argument(
        "--max-kb",
        type=int,
        default=512,
        help="Maximum allowed size per tracked file in KiB (default: 512)",
    )
    args = parser.parse_args(argv)
    repo_root = args.root.resolve()
    if args.staged:
        targets = list_staged_files(repo_root)
        scope_label = "staged"
    else:
        targets = sorted(
            set(list_tracked_files(repo_root))
            | set(list_staged_files(repo_root))
            | set(list_untracked_public_files(repo_root))
        )
        scope_label = "tracked/staged/untracked"
    errors = scan_files(repo_root, targets, max_file_bytes=args.max_kb * 1024, staged=args.staged)
    if not args.staged:
        index_errors = scan_files(repo_root, list_staged_files(repo_root),
                                  max_file_bytes=args.max_kb * 1024, staged=True)
        errors.extend(f"index: {e}" for e in index_errors if e not in errors)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"Checked {len(targets)} {scope_label} files: public repository boundaries clean.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
