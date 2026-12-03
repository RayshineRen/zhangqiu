#!/usr/bin/env python3
"""Verify that Git-tracked files obey public repository privacy and size boundaries."""
from __future__ import annotations

import argparse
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
    "knowledge/private/",
    "inbox/",
    "dist/",
    "local-dev/",
)
FORBIDDEN_SUFFIXES = (
    ".pdf",
    ".zip",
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
)
FORBIDDEN_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private ebook source marker", re.compile(r"\b(?:z-library\.sk|1lib\.sk|z-lib\.sk)\b", re.IGNORECASE)),
    ("Google OAuth client secret", re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{20,}\b")),
    ("Google API key", re.compile(r"\bAIzaSy[A-Za-z0-9_-]{30,}\b")),
    ("Google OAuth access token", re.compile(r"\bya29\.[A-Za-z0-9._-]{30,}\b")),
    ("PEM private key header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
DEFAULT_MAX_FILE_BYTES = 512 * 1024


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
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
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
) -> list[str]:
    errors: list[str] = []
    allowed_slugs = set(CANONICAL_BOOK_SLUGS.values())

    for rel in rel_paths:
        posix_rel = PurePosixPath(rel).as_posix()
        lower_rel = posix_rel.lower()
        file_path = repo_root / rel
        if not file_path.is_file():
            continue

        if any(lower_rel.startswith(pfx) for pfx in FORBIDDEN_PREFIXES):
            errors.append(f"{posix_rel}: file inside forbidden private directory")
            continue
        if posix_rel == ".env" or (posix_rel.startswith(".env.") and posix_rel != ".env.example"):
            errors.append(f"{posix_rel}: environment secret file must not be tracked")
            continue
        if any(lower_rel.endswith(sfx) for sfx in FORBIDDEN_SUFFIXES):
            errors.append(f"{posix_rel}: forbidden private/binary file suffix")
            continue

        size = file_path.stat().st_size
        if size > max_file_bytes:
            errors.append(
                f"{posix_rel}: tracked file size ({size:,} B) exceeds {max_file_bytes:,} B public limit"
            )
            continue

        try:
            text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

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
                    errors.append(f"{posix_rel}: suspected Google Drive file ID '{token}'")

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
    errors = scan_files(repo_root, targets, max_file_bytes=args.max_kb * 1024)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"Checked {len(targets)} {scope_label} files: public repository boundaries clean.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
