#!/usr/bin/env python3
"""Sync MinerU GPU parsed metadata (from Drive or local dir) into gitignored site/data/*.local.json."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from catalog_specs import BOOK_CATALOG_SPECS  # noqa: E402
from validate_public import validate  # noqa: E402


def _resolve_rclone_bin(override: str | None = None) -> str:
    if override:
        return override
    for cand in (
        shutil.which("rclone"),
        r"D:\ProgramFile\rclone\rclone.exe",
        "/usr/bin/rclone",
    ):
        if cand and Path(cand).is_file():
            return cand
    raise FileNotFoundError("rclone binary not found; pass --rclone-bin or --parsed-root.")


RCLONE_NOT_FOUND_EXIT_CODES = {3, 4}


def _load_json_via_rclone(
    rclone_bin: str,
    remote_path: str,
    *,
    allow_missing: bool = True,
    timeout: int = 90,
) -> dict[str, Any] | None:
    proc = subprocess.run(
        [rclone_bin, "cat", remote_path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        if allow_missing and proc.returncode in RCLONE_NOT_FOUND_EXIT_CODES:
            return None
        stderr = (proc.stderr or "").strip()
        raise RuntimeError(
            f"rclone cat failed for {remote_path} (exit {proc.returncode}): {stderr or 'no stderr'}"
        )
    if not proc.stdout.strip():
        return None
    data = json.loads(proc.stdout)
    return data if isinstance(data, dict) else None


def fetch_metadata_batch_via_rclone(
    rclone_bin: str,
    remote_base: str,
    *,
    specs: list[dict[str, Any]] | None = None,
    transfers: int = 8,
    timeout: int = 180,
) -> dict[str, dict[str, Any]]:
    """Fetch all <book_slug>/metadata.json files in a single rclone batch command."""
    specs = specs or BOOK_CATALOG_SPECS
    clean_remote = remote_base.rstrip("/")
    with tempfile.TemporaryDirectory(prefix="zq-mineru-meta-") as tmp:
        tmp_dir = Path(tmp)
        proc = subprocess.run(
            [
                rclone_bin,
                "copy",
                clean_remote,
                str(tmp_dir),
                "--include",
                "/*/metadata.json",
                "--max-depth",
                "2",
                "--transfers",
                str(max(1, transfers)),
                "--checkers",
                str(max(1, transfers)),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            raise RuntimeError(
                f"rclone batch metadata copy failed for {clean_remote} (exit {proc.returncode}): "
                f"{stderr or 'no stderr'}"
            )
        metadata_by_slug: dict[str, dict[str, Any]] = {}
        for spec in specs:
            slug = spec["book_slug"]
            meta_file = tmp_dir / slug / "metadata.json"
            if meta_file.is_file():
                data = json.loads(meta_file.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    metadata_by_slug[slug] = data
        return metadata_by_slug


def build_local_catalog(
    metadata_by_slug: dict[str, dict[str, Any]],
    *,
    specs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    specs = specs or BOOK_CATALOG_SPECS
    sources: list[dict[str, Any]] = []
    done_count = 0
    physical_pages = logical_pages = 0

    for spec in specs:
        slug = spec["book_slug"]
        meta = metadata_by_slug.get(slug) or {}
        has_meta = type(meta.get("page_count")) is int and meta["page_count"] > 0
        engine = meta.get("engine") or "mineru-4.2.3"
        logical = engine.startswith("markdown-")
        page_count = meta.get("page_count") if has_meta else None
        images_count = meta.get("cropped_image_count")
        if images_count is None:
            images_count = meta.get("image_count")

        completed = has_meta and meta.get("parsed_pages", page_count) == page_count
        status = "done" if completed and meta.get("broken_image_links", 0) == 0 else "queued"
        if status == "done":
            done_count += 1
        if page_count:
            if logical:
                logical_pages += page_count
            else:
                physical_pages += page_count

        pub_year = meta.get("publication_year")
        if pub_year is None:
            pub_year = spec.get("publication_year")

        sources.append({
            "source_id": spec["source_id"],
            "title": spec["title"],
            "short_title": spec["short_title"],
            "subtitle": spec["subtitle"],
            "category": spec["category"],
            "status": status,
            "page_count": page_count,
            "images_count": images_count,
            "pages_with_text": meta.get("non_empty_pages"),
            "text_characters": meta.get("char_count"),
            "publication_year": pub_year,
            "bibliographic_status": "pending_review",
            "description": spec["description"],
            "suggested_topics": list(spec["suggested_topics"]),
            "verification_status": "pending_review",
            "public_fulltext": False,
            "parser_engine": engine,
            "page_kind": "logical" if logical else "pdf",
            "parser_tier": meta.get("tier") or "advanced",
            "source_sha256": meta.get("source_sha256"),
            "parsed_at": meta.get("created_at"),
        })

    batch_status = "empty" if not sources else ("done" if done_count == len(sources) else "processing")
    return {
        "schema_version": 1,
        "project": "AI 章丘",
        "batch_status": batch_status,
        "updated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "total_physical_pages": physical_pages,
        "total_logical_pages": logical_pages,
        "sources": sources,
    }


def normalize_entries_payload(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not raw or not isinstance(raw.get("entries"), list):
        return {"schema_version": 1, "entries": []}
    return {
        "schema_version": int(raw.get("schema_version") or 1),
        "note": str(raw.get("note") or "本地整理草稿预览（保留 draft 状态，公开构建不读取）。"),
        "entries": list(raw["entries"]),
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    if path.exists() and path.is_symlink():
        raise ValueError(f"Refusing symlink target: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        json.dump(payload, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parsed-root", type=Path, default=None, help="Local directory containing <book_slug>/metadata.json")
    parser.add_argument("--rclone-remote", default="gdrive:AI-Cloud-Hub/datasets/zhangqiu/parsed")
    parser.add_argument("--draft-entries", type=Path, default=None, help="Explicit local draft entries JSON to write into entries.local.json")
    parser.add_argument(
        "--draft-entries-remote",
        default="gdrive:AI-Cloud-Hub/research/zhangqiu/首批知识条目草稿.json",
        help="Optional rclone path to seed draft entries JSON when entries.local.json is absent/empty (pass '' to skip)",
    )
    parser.add_argument(
        "--overwrite-entries",
        action="store_true",
        help="Replace an existing non-empty site/data/entries.local.json with --draft-entries-remote (or empty payload)",
    )
    parser.add_argument("--transfers", type=int, default=8, help="Parallel transfers for rclone batch metadata sync")
    parser.add_argument("--rclone-bin", default=None)
    parser.add_argument("--site", type=Path, default=Path(__file__).resolve().parents[1] / "site")
    args = parser.parse_args(argv)

    metadata_by_slug: dict[str, dict[str, Any]] = {}
    rclone_bin: str | None = None

    try:
        if args.parsed_root is not None:
            for spec in BOOK_CATALOG_SPECS:
                slug = spec["book_slug"]
                meta_file = args.parsed_root / slug / "metadata.json"
                if meta_file.is_file():
                    metadata_by_slug[slug] = json.loads(meta_file.read_text(encoding="utf-8-sig"))
        else:
            rclone_bin = _resolve_rclone_bin(args.rclone_bin)
            metadata_by_slug = fetch_metadata_batch_via_rclone(
                rclone_bin,
                args.rclone_remote,
                transfers=args.transfers,
            )

        entries_target = args.site / "data" / "entries.local.json"
        existing_entries_payload: dict[str, Any] | None = None
        if entries_target.is_file():
            loaded_existing = json.loads(entries_target.read_text(encoding="utf-8-sig"))
            if isinstance(loaded_existing, dict) and isinstance(loaded_existing.get("entries"), list):
                existing_entries_payload = loaded_existing

        preserve_existing_entries = False
        draft_raw: dict[str, Any] | None = None
        if args.draft_entries is not None:
            if not args.draft_entries.is_file():
                raise FileNotFoundError(f"--draft-entries file not found: {args.draft_entries}")
            draft_raw = json.loads(args.draft_entries.read_text(encoding="utf-8-sig"))
        elif (
            existing_entries_payload is not None
            and len(existing_entries_payload["entries"]) > 0
            and not args.overwrite_entries
        ):
            preserve_existing_entries = True
            entries = existing_entries_payload
        elif args.draft_entries_remote and args.parsed_root is None:
            rclone_bin = rclone_bin or _resolve_rclone_bin(args.rclone_bin)
            draft_raw = _load_json_via_rclone(rclone_bin, args.draft_entries_remote, allow_missing=True)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    catalog = build_local_catalog(metadata_by_slug)
    if not preserve_existing_entries:
        entries = normalize_entries_payload(draft_raw)

    errors = validate(catalog, entries)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    _atomic_write_json(args.site / "data" / "catalog.local.json", catalog)
    if not preserve_existing_entries:
        _atomic_write_json(entries_target, entries)
    done = sum(1 for s in catalog["sources"] if s["status"] == "done")
    entries_note = (
        f"preserved {len(entries['entries'])} existing local entries"
        if preserve_existing_entries
        else f"wrote {len(entries['entries'])} draft entries"
    )
    print(
        f"Synced local preview data: {done}/{len(catalog['sources'])} sources done, "
        f"{catalog['total_physical_pages']} PDF pages, {catalog['total_logical_pages']} logical pages, {entries_note}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
