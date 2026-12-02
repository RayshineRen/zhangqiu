#!/usr/bin/env python3
"""Prepare verified, independently extractable ZIP parts for a private PDF package."""
import argparse
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
import zipfile

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]
    import msvcrt


MIB = 1024 * 1024
INDEX_NAME = "image_index.json"
CANONICAL_NAME = "images.zip"


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(MIB), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def safe_image_path(value):
    if not isinstance(value, str) or "\\" in value:
        raise ValueError("Invalid image path in canonical index")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or len(path.parts) < 2 or path.parts[0] != "images" or str(path) != value:
        raise ValueError(f"Unsafe image path: {value!r}")
    return value


def read_assets(archive):
    members = archive.infolist()
    names = [member.filename for member in members]
    if len(names) != len(set(names)):
        raise ValueError("Canonical ZIP contains duplicate member names")
    index_bytes = archive.read(INDEX_NAME)
    index = json.loads(index_bytes)
    assets = {}
    for asset in index["assets"]:
        name = safe_image_path(asset["path"])
        if name in assets:
            raise ValueError(f"Duplicate indexed image: {name}")
        if not isinstance(asset.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", asset["sha256"]):
            raise ValueError(f"Invalid image SHA256: {name}")
        if not isinstance(asset.get("bytes"), int) or asset["bytes"] < 0:
            raise ValueError(f"Invalid image byte count: {name}")
        if archive.getinfo(name).file_size != asset["bytes"]:
            raise ValueError(f"Image byte count mismatch: {name}")
        assets[name] = asset
    files = {member.filename for member in members if not member.is_dir()}
    if files != {INDEX_NAME, *assets}:
        raise ValueError("Canonical ZIP image members do not exactly match the complete index")
    return index_bytes, assets


def zip_member(name):
    # Fixed metadata makes reruns byte-identical. Contents are copied without re-encoding.
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED
    info.external_attr = 0o100644 << 16
    return info


def groups_for_cap(assets, index_size, cap):
    target = int(cap * 0.75)
    # Reserve central-directory/header space, including ZIP64 overhead if ever needed.
    base = index_size + 1024 + len(INDEX_NAME.encode("utf-8")) * 2
    if base >= cap:
        raise ValueError("The complete image index alone cannot fit within the file size cap")
    groups, current = [], []
    data_size, estimated_size = 0, base
    for name, asset in assets.items():
        cost = asset["bytes"] + 256 + len(name.encode("utf-8")) * 2
        if base + cost >= cap:
            raise ValueError(f"A single image plus the complete index exceeds the file size cap: {name}")
        if current and (data_size + asset["bytes"] > target or estimated_size + cost >= cap):
            groups.append(current)
            current, data_size, estimated_size = [], 0, base
        current.append(name)
        data_size += asset["bytes"]
        estimated_size += cost
    if current:
        groups.append(current)
    if not groups:
        raise ValueError("Oversized canonical ZIP has no image assets to partition")
    return groups


def write_part(destination, source, names, index_bytes, assets):
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(zip_member(INDEX_NAME), index_bytes)
        for name in names:
            digest = hashlib.sha256()
            copied = 0
            with source.open(name) as reader, archive.open(zip_member(name), "w") as writer:
                for block in iter(lambda: reader.read(MIB), b""):
                    digest.update(block)
                    copied += len(block)
                    writer.write(block)
            if copied != assets[name]["bytes"] or digest.hexdigest() != assets[name]["sha256"]:
                raise ValueError(f"Canonical image SHA256/size mismatch: {name}")


def verify_parts(paths, assets, index_bytes, cap):
    seen = set()
    records = []
    for path in paths:
        size = path.stat().st_size
        if size >= cap:
            raise ValueError(f"Prepared part is not below the file size cap: {path.name}")
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"Prepared part CRC verification failed: {path.name}")
            if archive.read(INDEX_NAME) != index_bytes:
                raise ValueError(f"Prepared part has a different image index: {path.name}")
            members = archive.namelist()
            if len(members) != len(set(members)):
                raise ValueError(f"Prepared part contains duplicate members: {path.name}")
            names = [name for name in members if name != INDEX_NAME]
            for name in names:
                if name not in assets or name in seen:
                    raise ValueError(f"Unexpected or repeated image in parts: {name}")
                digest = hashlib.sha256()
                count = 0
                with archive.open(name) as stream:
                    for block in iter(lambda: stream.read(MIB), b""):
                        digest.update(block)
                        count += len(block)
                if digest.hexdigest() != assets[name]["sha256"] or count != assets[name]["bytes"]:
                    raise ValueError(f"Prepared image SHA256/size mismatch: {name}")
                seen.add(name)
        records.append({"name": path.name, "bytes": size, "sha256": file_sha256(path), "image_count": len(names)})
    if seen != set(assets):
        raise ValueError("Prepared parts do not cover every indexed image exactly once")
    return records


@contextlib.contextmanager
def directory_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o666)
    with os.fdopen(fd, "r+b") as lock_file:
        if fcntl is not None:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(lock_file, fcntl.LOCK_UN)
        else:
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            try:
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise BlockingIOError("Directory lock already held") from exc
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def prepare_parts(directory, max_file_mb=100):
    directory = Path(directory).resolve()
    if not math.isfinite(max_file_mb) or max_file_mb <= 0:
        raise ValueError("--max-file-mb must be a positive finite number (MiB)")
    cap = int(max_file_mb * MIB)
    with directory_lock(directory / ".ingest.lock"):
        manifest_path = directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text("utf-8"))
        if manifest.get("status") != "done" or manifest.get("parsing_complete") is not True:
            raise ValueError("Only a mechanically complete parsing package may be prepared for upload")
        canonical = directory / CANONICAL_NAME
        canonical_size = canonical.stat().st_size
        canonical_sha = file_sha256(canonical)
        expected = manifest["outputs"][CANONICAL_NAME]
        if expected["bytes"] != canonical_size or expected["sha256"] != canonical_sha:
            raise ValueError("Canonical images.zip differs from manifest.outputs; no transport was prepared")
        if canonical_size < cap:
            return {"split_required": False, "canonical_file": CANONICAL_NAME,
                    "bytes": canonical_size, "file_size_cap_bytes": cap,
                    "transport": manifest.get("transport")}
        with zipfile.ZipFile(canonical) as source:
            index_bytes, assets = read_assets(source)
            groups = groups_for_cap(assets, len(index_bytes), cap)
            with tempfile.TemporaryDirectory(prefix=".upload-parts-", dir=directory) as temporary:
                staged = []
                for number, names in enumerate(groups, start=1):
                    path = Path(temporary) / f"images.part{number:02d}.zip"
                    write_part(path, source, names, index_bytes, assets)
                    staged.append(path)
                records = verify_parts(staged, assets, index_bytes, cap)
                transport = {
                    "canonical_file": CANONICAL_NAME,
                    "canonical_file_uploaded": False,
                    "canonical_file_bytes": canonical_size,
                    "canonical_sha256": canonical_sha,
                    "format": "independent_zip_parts",
                    "file_size_cap_bytes": cap,
                    "group_target_bytes": int(cap * 0.75),
                    "index_name": INDEX_NAME,
                    "index_sha256": hashlib.sha256(index_bytes).hexdigest(),
                    "parts": records,
                    "validation": {"crc_ok": True, "all_images_covered_once": True,
                                   "image_sha256_verified": True},
                }
                # Install only after every staged part passes validation; manifest is committed last.
                for path in staged:
                    os.replace(path, directory / path.name)
                manifest["transport"] = transport
                atomic_json(manifest_path, manifest)
        return {"split_required": True, "transport": transport}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="Completed private parsing package directory")
    parser.add_argument("--max-file-mb", type=float, default=100,
                        help="Strict maximum per file in MiB (1 MiB = 1,048,576 bytes), default: 100")
    args = parser.parse_args()
    try:
        result = prepare_parts(args.directory, args.max_file_mb)
    except BlockingIOError:
        print("Package directory is locked by another task", file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"Upload preparation failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
