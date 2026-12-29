"""Compact entry collections. The manifest is replaced last so readers never see half a bundle."""
from __future__ import annotations

from collections.abc import Callable, Iterable
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

MAX_FILE_BYTES = 512 * 1024
PART_RE = re.compile(r"(places|entries)-[a-f0-9]{20}\.json")
Record = dict[str, Any]


def _encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def pack_parts(kind: str, records: Iterable[Record], *, limit: int = MAX_FILE_BYTES) -> tuple[list[Record], dict[str, bytes]]:
    if kind not in ("entries", "places", "notes"):
        raise ValueError("invalid part type")
    result: dict[str, bytes] = {}
    parts: list[Record] = []

    def emit(chunks: list[bytes]) -> None:
        content = b"[" + b",".join(chunks) + b"]\n"
        digest = hashlib.sha256(content).hexdigest()
        name = f"{kind}-{digest[:20]}.json"
        if name in result:
            raise ValueError(f"repeated {kind} segment")
        result[name] = content
        parts.append({"file": name, "sha256": digest, "count": len(chunks)})

    chunks: list[bytes] = []
    size = 3
    for row in records:
        encoded = _encode(row)[:-1]
        if len(encoded) + 3 > limit:
            raise ValueError(f"{kind} record exceeds the {limit} byte limit")
        if chunks and size + 1 + len(encoded) > limit:
            emit(chunks)
            chunks, size = [], 3
        size += len(encoded) + bool(chunks)
        chunks.append(encoded)
    if chunks:
        emit(chunks)
    return parts, result


def pack_entries(payload: Record, *, split: bool = False, limit: int = MAX_FILE_BYTES) -> dict[str, bytes]:
    """Retain the v1 envelope for small collections. v2 factors out shared places."""
    blob = _encode(payload)
    if not split and len(blob) <= limit:
        return {"entries.json": blob}

    result: dict[str, bytes] = {}
    parts: list[Record] = []
    places: dict[str, Record] = {}
    rows: list[Record] = []
    for entry in payload["entries"]:
        item = dict(entry)
        refs: list[str] = []
        for point in item.pop("places", []):
            pid = point.get("place_id")
            if not isinstance(pid, str) or not pid or pid in refs:
                raise ValueError(f"{entry.get('entry_id')}: invalid or repeated place_id")
            if places.setdefault(pid, point) != point:
                raise ValueError(f"{pid}: same place has conflicting definitions")
            refs.append(pid)
        item["place_ids"] = refs
        rows.append(item)

    for kind, records in (("places", places.values()), ("entries", rows)):
        index, files = pack_parts(kind, records, limit=limit)
        parts.extend(index)
        result.update(files)
    manifest = _encode({"schema_version": 2, "parts": parts, "count": len(rows)})
    if len(manifest) > limit:
        raise ValueError("entry manifest exceeds the file size limit")
    result["entries.json"] = manifest
    return result


def expand_entries(manifest: Record, read: Callable[[str], bytes]) -> Record:
    if manifest.get("schema_version", 1) == 1:
        if "parts" in manifest:
            raise ValueError("v1 cannot specify parts")
        return manifest
    if manifest.get("schema_version") != 2 or set(manifest) != {"schema_version", "parts", "count"}:
        raise ValueError("invalid entry manifest")
    if not isinstance(manifest["parts"], list) or type(manifest["count"]) is not int:
        raise ValueError("invalid manifest parts or count")
    seen: set[str] = set()
    places: dict[str, Record] = {}
    entries: list[Record] = []
    for part in manifest["parts"]:
        if not isinstance(part, dict) or set(part) != {"file", "sha256", "count"}:
            raise ValueError("invalid entry part")
        name = part["file"]
        if not isinstance(name, str) or not PART_RE.fullmatch(name) or name in seen:
            raise ValueError("invalid or duplicate entry part filename")
        seen.add(name)
        data = read(name)
        digest = hashlib.sha256(data).hexdigest()
        if (len(data) > MAX_FILE_BYTES or digest != part["sha256"]
                or not name.endswith(f"-{digest[:20]}.json")):
            raise ValueError(f"{name}: entry part integrity check failed")
        values = json.loads(data.decode("utf-8"))
        if (not isinstance(values, list) or type(part["count"]) is not int
                or not values or len(values) != part["count"] or any(not isinstance(x, dict) for x in values)):
            raise ValueError(f"{name}: invalid entry part contents")
        if name.startswith("places-"):
            for p in values:
                pid = p.get("place_id")
                if not isinstance(pid, str) or not pid or pid in places:
                    raise ValueError("invalid or duplicate place in directory")
                places[pid] = p
        else:
            entries.extend(values)

    if len(entries) != manifest["count"]:
        raise ValueError("entry count mismatch")
    used: set[str] = set()
    for item in entries:
        refs = item.pop("place_ids", None)
        if ("places" in item or not isinstance(refs, list)
                or any(not isinstance(pid, str) or pid not in places for pid in refs)
                or len(set(refs)) != len(refs)):
            raise ValueError("invalid or unresolved place reference")
        item["places"] = [places[pid] for pid in refs]
        used.update(refs)
    if used != places.keys():
        raise ValueError("unreferenced place in directory")
    return {"schema_version": 1, "entries": entries}


def has_linked_path(path: Path) -> bool:
    """Reject symlinks and junctions without misclassifying Windows 8.3 short paths."""
    current = path.absolute()
    if os.name == "nt":
        for candidate in (current, *current.parents):
            if candidate.is_symlink():
                return True
            is_junction = getattr(candidate, "is_junction", None)
            if callable(is_junction) and is_junction():
                return True
        return False
    return path.is_symlink() or path.resolve() != current


def write_atomic(target: Path, data: bytes) -> None:
    if has_linked_path(target):
        raise ValueError(f"refusing linked output: {target.name}")
    if target.is_file() and target.read_bytes() == data:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
    tmp = Path(handle.name)
    try:
        with handle:
            handle.write(data)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def write_entries(index: Path, payload: Record, *, split: bool = False) -> None:
    for name, data in pack_entries(payload, split=split).items():
        write_atomic(index if name == "entries.json" else index.with_name(name), data)
