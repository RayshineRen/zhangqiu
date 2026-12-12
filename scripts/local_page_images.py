#!/usr/bin/env python3
"""Index locally mounted PDF originals by digest. No scans or PDF files are exported."""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import io
import importlib.util
import json
import math
from pathlib import Path
import re
import threading
from typing import Any

from entry_bundle import write_atomic

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INDEX = ROOT / "data" / "private" / "pdf_sources.json"
MAX_SIDE = 1850
PDF_LOCK = threading.Lock()


def _digest(file) -> str:
    digest = hashlib.sha256()
    while block := file.read(1024 * 1024):
        digest.update(block)
    return digest.hexdigest()


def _part_path(folder: Path, filename: str) -> Path:
    if (not isinstance(filename, str) or not filename.lower().endswith(".pdf")
            or any(c in filename for c in ("/", "\\", ":", "\0"))):
        raise ValueError("invalid PDF filename")
    path = folder / filename
    if not folder.is_absolute() or path.resolve() != path or not path.is_file():
        raise ValueError("missing or linked original")
    return path


def inspect_original(path: Path, expected_sha: str, expected_pages: int) -> dict:
    import pypdfium2 as pdfium

    with path.open("rb") as file:
        if _digest(file) != expected_sha:
            raise ValueError("source digest differs")
        file.seek(0)
        with pdfium.PdfDocument(file) as document:
            if len(document) != expected_pages:
                raise ValueError("source page count differs")
    return {"file": path.name, "sha256": expected_sha, "pages": expected_pages}


def create_index(folder: Path, catalog: dict, parsed: Path, volumes: dict) -> dict:
    """A single file must match exactly. A bound work requires a supplied volume map."""
    root = folder.resolve(strict=True)
    candidates: dict[int, list[Path]] = defaultdict(list)
    for file in root.iterdir():
        if file.suffix.lower() == ".pdf" and file.is_file() and not file.is_symlink():
            candidates[file.stat().st_size].append(file)
    inputs = {}
    for path in parsed.glob("*/metadata.json"):
        obj = json.loads(path.read_text("utf-8-sig"))
        if obj.get("source_id") in inputs:
            raise ValueError("duplicate parsed source")
        inputs[obj["source_id"]] = obj
    records = {}
    for source in catalog["sources"]:
        if source.get("page_kind") == "logical" or str(source.get("parser_engine", "")).startswith("markdown-"):
            continue
        sid, sha, count = source["source_id"], source["source_sha256"], source["page_count"]
        if sid in records or not re.fullmatch(r"[a-f0-9]{64}", sha) or type(count) is not int or count < 1:
            raise ValueError(f"{sid}: invalid source record")
        meta = inputs.get(sid)
        if not meta or meta.get("source_sha256") != sha or meta.get("page_count") != count:
            raise ValueError(f"{sid}: source registration and parsed metadata differ")
        parts = []
        if sid in volumes:
            spec = volumes[sid]
            if spec.get("source_sha256") != sha or len(spec.get("parts", [])) < 2:
                raise ValueError(f"{sid}: volume map does not match this edition")
            seen = set()
            for part in spec["parts"]:
                digest = part["sha256"]
                if (type(part["pages"]) is not int or part["pages"] < 1 or digest in seen
                        or not re.fullmatch(r"[a-f0-9]{64}", digest)):
                    raise ValueError(f"{sid}: invalid volume map")
                path = _part_path(root, part["file"])
                parts.append(inspect_original(path, digest, part["pages"]))
                seen.add(digest)
        else:
            for path in candidates.get(meta["source_size_bytes"], []):
                try:
                    parts.append(inspect_original(_part_path(root, path.name), sha, count))
                except ValueError:
                    continue
                break
        if sum(p["pages"] for p in parts) != count:
            raise ValueError(f"{sid}: no verified original or incomplete volume map")
        records[sid] = {"source_sha256": sha, "page_count": count, "parts": parts}
    if set(volumes) - records.keys() or not records:
        raise ValueError("unknown volume source or empty index")
    return {"schema_version": 1, "root": str(root), "sources": records}


@dataclass(frozen=True)
class PageImage:
    jpeg: bytes
    volume: int
    volumes: int
    page: int


class LocalPageImages:
    """Read a single authorized page from the registered local PDF, never a client-supplied path."""

    def __init__(self, index: Path | None = None):
        self.records: dict[str, Any] = {}
        self._verified: dict[Path, tuple] = {}
        if index is None or not index.is_file():
            return
        if index.is_symlink() or index.resolve() != index.absolute():
            raise ValueError("linked PDF index")
        payload = json.loads(index.read_text("utf-8-sig"))
        if (not isinstance(payload, dict) or payload.get("schema_version") != 1
                or not isinstance(payload.get("sources"), dict)
                or not isinstance(payload.get("root"), str) or not Path(payload["root"]).is_absolute()):
            raise ValueError("invalid private PDF index")
        if any(importlib.util.find_spec(package) is None for package in ("PIL", "pypdfium2")):
            raise ImportError("optional PDF preview packages missing")
        self.root = Path(payload["root"])
        for sid, record in payload["sources"].items():
            if (not re.fullmatch(r"ZQ-S[0-9]{3}", sid) or not isinstance(record, dict)
                    or not re.fullmatch(r"[a-f0-9]{64}", str(record.get("source_sha256")))
                    or type(record.get("page_count")) is not int
                    or not isinstance(record.get("parts"), list) or not record["parts"]):
                raise ValueError("invalid PDF source record")
            seen = set()
            for part in record["parts"]:
                if (not isinstance(part, dict) or not isinstance(part.get("file"), str)
                        or type(part.get("pages")) is not int or part["pages"] < 1
                        or not re.fullmatch(r"[a-f0-9]{64}", str(part.get("sha256")))
                        or part["sha256"] in seen):
                    raise ValueError("invalid PDF part")
                seen.add(part["sha256"])
            if (sum(p["pages"] for p in record["parts"]) != record["page_count"]
                    or len(seen) == 1 and record["source_sha256"] not in seen):
                raise ValueError("inconsistent PDF source map")
        self.records = payload["sources"]

    def render(self, source: dict, page: int) -> PageImage | None:
        record = self.records.get(source.get("source_id"))
        if (not record or type(page) is not int or page < 1 or source.get("page_kind", "pdf") != "pdf"
                or record.get("source_sha256") != source.get("source_sha256")
                or not record.get("source_sha256") or source.get("page_count") != record.get("page_count")
                or page > record["page_count"] or page in source.get("excluded_from_knowledge_pages", [])):
            return None
        parts = record["parts"]
        for volume, part in enumerate(parts, 1):
            if page > part["pages"]:
                page -= part["pages"]
                continue
            path = _part_path(self.root, part["file"])
            with PDF_LOCK, path.open("rb") as file:
                raw = self._page_bytes(file, path, part, page)
            return PageImage(raw, volume, len(parts), page)
        return None

    def _page_bytes(self, file, path: Path, part: dict, page: int) -> bytes:
        import os
        import pypdfium2 as pdfium

        def signature():
            st = os.fstat(file.fileno())
            return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, part["sha256"]

        before = signature()
        if self._verified.get(path) != before:
            if _digest(file) != part["sha256"] or signature() != before:
                raise ValueError("PDF changed since indexing")
            self._verified[path] = before
            file.seek(0)
        buf = io.BytesIO()
        document = pdfium.PdfDocument(file)
        try:
            if len(document) != part["pages"]:
                raise ValueError("page count changed")
            sheet = document[page - 1]
            width, height = sheet.get_size()
            if not all(math.isfinite(x) and x > 0 for x in (width, height)):
                raise ValueError("invalid page dimensions")
            bitmap = sheet.render(scale=MAX_SIDE / max(width, height), draw_annots=False)
            try:
                bitmap.to_pil().convert("RGB").save(buf, format="JPEG", quality=89)
            finally:
                bitmap.close()
        finally:
            document.close()
        if signature() != before:
            raise ValueError("PDF changed while rendering")
        return buf.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-root", required=True, type=Path, help="Folder of originals, e.g. a mounted Drive folder")
    parser.add_argument("--catalog", type=Path, default=ROOT / "site" / "data" / "catalog.local.json")
    parser.add_argument("--parsed-root", type=Path, default=ROOT / "data" / "private" / "drive_mirror" / "parsed")
    parser.add_argument("--volumes", type=Path, help="Checked multi-volume library map, stored privately")
    parser.add_argument("--output", type=Path, default=DEFAULT_INDEX)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to((ROOT / "site").resolve()):
        parser.error("Private PDF index cannot be served as a site file")
    try:
        catalog = json.loads(args.catalog.read_text("utf-8-sig"))
        volumes = json.loads(args.volumes.read_text("utf-8-sig")) if args.volumes else {}
        index = create_index(args.pdf_root, catalog, args.parsed_root, volumes)
        write_atomic(args.output, (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode())
    except (KeyError, ValueError, OSError, ImportError, RuntimeError) as exc:
        parser.error(str(exc))
    print(f"Validated {len(index['sources'])} PDF sources, {sum(s['page_count'] for s in index['sources'].values())} pages.")


if __name__ == "__main__":
    main()
