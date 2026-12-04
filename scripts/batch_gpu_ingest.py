#!/usr/bin/env python3
"""Reusable multi-GPU batch PDF ingest, two-phase SSH pull, Drive mirror, and local image audit CLI.

All host-specific endpoints and paths are configurable via CLI flags or environment variables
(`ZHANGQIU_RCLONE_BIN`, `ZHANGQIU_GPU_HOST`, `ZHANGQIU_REMOTE_INCOMING`,
`ZHANGQIU_REMOTE_OUTPUT`, `ZHANGQIU_REMOTE_PARSER_BIN`).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from catalog_specs import BOOK_CATALOG_SPECS  # noqa: E402

IMAGE_LINK_RE = re.compile(r"!\[[^\]]*\]\((images/[^)]+)\)")


def default_rclone_bin() -> str:
    env_val = os.environ.get("ZHANGQIU_RCLONE_BIN", "").strip()
    if env_val:
        return env_val
    found = shutil.which("rclone")
    return found or "rclone"


def resolve_target_books(source_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Return BOOK_CATALOG_SPECS filtered by optional source_ids (preserving catalog order)."""
    if not source_ids:
        return list(BOOK_CATALOG_SPECS)
    wanted = {sid.strip() for sid in source_ids if sid.strip()}
    known = {spec["source_id"] for spec in BOOK_CATALOG_SPECS}
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"Unknown source_id(s) not registered in catalog_specs.py: {', '.join(unknown)}")
    return [spec for spec in BOOK_CATALOG_SPECS if spec["source_id"] in wanted]


def audit_local_parsed_dir(parsed_dir: Path) -> dict[str, Any]:
    """Audit one locally mirrored MinerU parsed directory for metadata, image parity, and broken links."""
    meta_path = parsed_dir / "metadata.json"
    full_md_path = parsed_dir / "full.md"
    issues: list[str] = []

    if not meta_path.is_file():
        issues.append("missing metadata.json")
        return {
            "slug": parsed_dir.name,
            "ok": False,
            "page_count": 0,
            "expected_images": 0,
            "local_images": 0,
            "md_image_refs": 0,
            "broken_links": [],
            "issues": issues,
        }
    if not full_md_path.is_file():
        issues.append("missing full.md")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    page_count = int(meta.get("page_count") or 0)
    parsed_pages = int(meta.get("parsed_pages") or 0)
    expected_images = int(meta.get("image_count") or 0)
    if page_count <= 0 or parsed_pages != page_count:
        issues.append(f"incomplete pages ({parsed_pages}/{page_count})")
    if int(meta.get("broken_image_links") or 0) != 0:
        issues.append(f"metadata reports broken_image_links={meta.get('broken_image_links')}")

    img_dir = parsed_dir / "images"
    local_images = len([p for p in img_dir.iterdir() if p.is_file()]) if img_dir.is_dir() else 0
    if local_images != expected_images:
        issues.append(f"image count mismatch (local={local_images}, metadata={expected_images})")

    broken_links: list[str] = []
    md_refs: list[str] = []
    if full_md_path.is_file():
        md_text = full_md_path.read_text(encoding="utf-8")
        md_refs = IMAGE_LINK_RE.findall(md_text)
        broken_links = [ref for ref in md_refs if not (parsed_dir / ref).is_file()]
        if broken_links:
            issues.append(f"{len(broken_links)} broken markdown image link(s)")

    return {
        "slug": parsed_dir.name,
        "ok": len(issues) == 0,
        "page_count": page_count,
        "expected_images": expected_images,
        "local_images": local_images,
        "md_image_refs": len(md_refs),
        "broken_links": broken_links,
        "issues": issues,
    }


def build_remote_dispatcher_script(
    *,
    books: list[tuple[str, str]],
    gpus: list[int],
    remote_incoming: str,
    remote_output: str,
    parser_bin: str,
    tier: str = "advanced",
    ocr_mode: str = "ocr",
    poll_seconds: int = 15,
) -> str:
    """Generate a self-contained LF-only Python script for single-SSH multi-GPU parsing on the GPU host."""
    if not gpus:
        raise ValueError("At least one GPU index is required")
    script = f"""import json, os, subprocess, time

REMOTE_INCOMING = {remote_incoming!r}
REMOTE_OUTPUT = {remote_output!r}
PARSER_BIN = {parser_bin!r}
GPUS = {list(gpus)!r}
TIER = {tier!r}
OCR_MODE = {ocr_mode!r}
POLL_SECONDS = {int(poll_seconds)}
BOOKS = {[(sid, slug) for sid, slug in books]!r}


def get_ps():
    out = subprocess.check_output(["ps", "-eo", "args"], text=True, errors="replace")
    return [line for line in out.splitlines() if "pdf_tool.py parse" in line]


def load_valid_meta(slug):
    p = f"{{REMOTE_OUTPUT}}/{{slug}}/metadata.json"
    if not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            m = json.load(f)
        if (
            m.get("page_count", 0) > 0
            and m.get("parsed_pages") == m.get("page_count")
            and m.get("broken_image_links", -1) == 0
        ):
            return m
    except Exception:
        return None
    return None


launched = {{}}
announced = set()

while True:
    ps_lines = get_ps()
    busy_gpus = {{g for g in GPUS if any(f"--gpu {{g}}" in l for l in ps_lines)}}
    running_slugs = {{slug for _, slug in BOOKS if any(f"--book-slug {{slug}}" in l for l in ps_lines)}}

    pending = []
    done_map = {{}}
    for sid, slug in BOOKS:
        m = load_valid_meta(slug)
        if m:
            done_map[sid] = m
            if sid not in announced:
                announced.add(sid)
                print(
                    f"[DONE] {{sid}} {{slug}}: pages={{m['page_count']}} imgs={{m.get('image_count', 0)}} "
                    f"broken={{m.get('broken_image_links')}} sha256={{m.get('source_sha256', '')[:12]}}",
                    flush=True,
                )
        elif slug not in running_slugs:
            pending.append((sid, slug))

    if len(done_map) == len(BOOKS):
        total_p = sum(int(m["page_count"]) for m in done_map.values())
        total_i = sum(int(m.get("image_count", 0)) for m in done_map.values())
        print(f"=== ALL {{len(BOOKS)}} BOOKS COMPLETE: pages={{total_p}}, images={{total_i}} ===", flush=True)
        break

    free_gpus = [g for g in GPUS if g not in busy_gpus]
    for gpu, (sid, slug) in zip(free_gpus, pending):
        os.makedirs(f"{{REMOTE_OUTPUT}}/{{slug}}", exist_ok=True)
        log_path = f"/tmp/zq_parse_{{sid}}.log"
        cmd = [
            PARSER_BIN,
            "parse",
            "--input", f"{{REMOTE_INCOMING}}/{{slug}}.pdf",
            "--output-dir", f"{{REMOTE_OUTPUT}}/{{slug}}",
            "--job-id", slug,
            "--source-id", sid,
            "--book-slug", slug,
            "--tier", TIER,
            "--ocr-mode", OCR_MODE,
            "--gpu", str(gpu),
        ]
        log_f = open(log_path, "wb")
        proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT, start_new_session=True)
        launched[sid] = (proc, log_f, log_path)
        print(f"[LAUNCHED GPU {{gpu}}] {{sid}} {{slug}} (pid={{proc.pid}})", flush=True)

    for sid, (proc, log_f, log_path) in list(launched.items()):
        rc = proc.poll()
        if rc is not None:
            log_f.close()
            del launched[sid]
            slug = dict(BOOKS)[sid]
            if rc != 0 or not load_valid_meta(slug):
                tail = open(log_path, "r", encoding="utf-8", errors="replace").read()[-2000:]
                raise SystemExit(f"Parse failed for {{sid}} ({{slug}}) rc={{rc}}:\\n{{tail}}")

    time.sleep(POLL_SECONDS)
"""
    return script.replace("\r\n", "\n")


def _drain_and_wait_tar(proc: subprocess.Popen[bytes], label: str) -> None:
    """Drain trailing tar padding bytes from stdout before waiting to avoid SSH pipe deadlock."""
    assert proc.stdout is not None
    try:
        proc.stdout.read()
    finally:
        proc.stdout.close()
    stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"SSH tar stream failed for {label} (rc={rc}): {stderr}")


def pull_text_one(gpu_host: str, remote_output: str, local_parsed_root: Path, source_id: str, slug: str) -> dict[str, Any]:
    t0 = time.time()
    dst = local_parsed_root / slug
    dst.mkdir(parents=True, exist_ok=True)
    remote_cmd = (
        f"tar -C '{remote_output}/{slug}' "
        "--exclude='.chunks' --exclude='./.chunks' --exclude='images' --exclude='./images' -czf - ."
    )
    proc = subprocess.Popen(["ssh", gpu_host, remote_cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    with tarfile.open(fileobj=proc.stdout, mode="r|gz") as tf:
        tf.extractall(path=dst, filter="data")
    _drain_and_wait_tar(proc, f"{slug}:text")
    meta = json.loads((dst / "metadata.json").read_text(encoding="utf-8"))
    print(
        f"[PULL-TEXT] {source_id} {slug}: pages={meta['page_count']} imgs={meta.get('image_count', 0)} "
        f"({time.time() - t0:.1f}s)",
        flush=True,
    )
    return meta


def pull_images_one(gpu_host: str, remote_output: str, local_parsed_root: Path, source_id: str, slug: str) -> dict[str, Any]:
    t0 = time.time()
    dst = local_parsed_root / slug
    dst.mkdir(parents=True, exist_ok=True)
    meta = json.loads((dst / "metadata.json").read_text(encoding="utf-8"))
    expected = int(meta.get("image_count") or 0)
    img_dir = dst / "images"
    existing = len([p for p in img_dir.iterdir() if p.is_file()]) if img_dir.is_dir() else 0
    if existing != expected:
        remote_cmd = f"tar -C '{remote_output}/{slug}' -cf - images"
        proc = subprocess.Popen(["ssh", gpu_host, remote_cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdout is not None
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            tf.extractall(path=dst, filter="data")
        _drain_and_wait_tar(proc, f"{slug}:images")

    audit = audit_local_parsed_dir(dst)
    if not audit["ok"]:
        raise RuntimeError(f"Post-pull audit failed for {source_id} ({slug}): {audit['issues']}")
    print(
        f"[PULL-IMGS] {source_id} {slug}: {audit['local_images']}/{audit['expected_images']} imgs, "
        f"{audit['md_image_refs']} refs (0 broken) in {time.time() - t0:.1f}s",
        flush=True,
    )
    return audit


def cmd_sync_raw(args: argparse.Namespace) -> int:
    rclone = args.rclone
    subprocess.run(
        [rclone, "copy", args.src_remote, args.raw_remote, "--transfers", str(args.transfers)],
        check=True,
    )
    src_out = subprocess.check_output([rclone, "lsjson", args.src_remote, "--files-only"], text=True, encoding="utf-8")
    raw_out = subprocess.check_output([rclone, "lsjson", args.raw_remote, "--files-only"], text=True, encoding="utf-8")
    src_map = {x["Name"]: x["Size"] for x in json.loads(src_out)}
    raw_map = {x["Name"]: x["Size"] for x in json.loads(raw_out)}
    diff = [k for k in set(src_map) | set(raw_map) if src_map.get(k) != raw_map.get(k)]
    print(f"Drive raw parity: src={len(src_map)}, raw-pdfs={len(raw_map)}, diff={len(diff)}")
    if diff:
        print("Mismatched files:", diff[:10], file=sys.stderr)
        return 1
    return 0


def cmd_parse_remote(args: argparse.Namespace) -> int:
    specs = resolve_target_books(args.source_ids)
    gpus = [int(x.strip()) for x in args.gpus.split(",") if x.strip()]
    payload = build_remote_dispatcher_script(
        books=[(s["source_id"], s["book_slug"]) for s in specs],
        gpus=gpus,
        remote_incoming=args.remote_incoming,
        remote_output=args.remote_output,
        parser_bin=args.remote_parser_bin,
        tier=args.tier,
        ocr_mode=args.ocr_mode,
        poll_seconds=args.poll_seconds,
    )
    if args.dry_run:
        print(payload)
        return 0
    proc = subprocess.run(["ssh", args.gpu_host, "python3 -u -"], input=payload.encode("utf-8"))
    return proc.returncode


def cmd_pull(args: argparse.Namespace, *, images: bool) -> int:
    specs = resolve_target_books(args.source_ids)
    fn = pull_images_one if images else pull_text_one
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [
            pool.submit(fn, args.gpu_host, args.remote_output, args.parsed_root, s["source_id"], s["book_slug"])
            for s in specs
        ]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()
    return 0


def cmd_sync_drive(args: argparse.Namespace) -> int:
    specs = resolve_target_books(args.source_ids)
    for spec in specs:
        slug = spec["book_slug"]
        src = args.parsed_root / slug
        audit = audit_local_parsed_dir(src)
        if not audit["ok"]:
            raise RuntimeError(f"Refusing to sync unhealthy parsed dir {slug}: {audit['issues']}")
        targets = [f"{args.drive_parsed_base.rstrip('/')}/{slug}"]
        if args.drive_inbox_base and args.inbox_date_prefix:
            targets.append(f"{args.drive_inbox_base.rstrip('/')}/{args.inbox_date_prefix}-zhangqiu-{slug}-parsed")
        for target in targets:
            subprocess.run(
                [
                    args.rclone,
                    "copy",
                    str(src),
                    target,
                    "--exclude",
                    ".chunks/**",
                    "--transfers",
                    str(args.transfers),
                    "--checkers",
                    str(args.transfers),
                ],
                check=True,
            )
        print(f"[DRIVE-SYNCED] {spec['source_id']} {slug} ({audit['local_images']} imgs)", flush=True)
    return 0


def cmd_audit_images(args: argparse.Namespace) -> int:
    specs = resolve_target_books(args.source_ids)
    total_pages = 0
    total_imgs = 0
    failures: list[tuple[str, list[str]]] = []
    for spec in specs:
        res = audit_local_parsed_dir(args.parsed_root / spec["book_slug"])
        total_pages += res["page_count"]
        total_imgs += res["local_images"]
        if not res["ok"]:
            failures.append((spec["source_id"], res["issues"]))
    print(
        f"Audited {len(specs)} volume(s): pages={total_pages}, local_images={total_imgs}, failures={len(failures)}"
    )
    for sid, issues in failures:
        print(f"  FAIL {sid}: {'; '.join(issues)}", file=sys.stderr)
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rclone", default=default_rclone_bin(), help="Path to rclone binary")
    parser.add_argument(
        "--gpu-host",
        default=os.environ.get("ZHANGQIU_GPU_HOST", "ky-4090"),
        help="SSH host alias for the GPU parsing machine",
    )
    parser.add_argument(
        "--remote-incoming",
        default=os.environ.get("ZHANGQIU_REMOTE_INCOMING", "/data/doc-parser/incoming/zhangqiu"),
        help="Remote directory containing staged <book_slug>.pdf files",
    )
    parser.add_argument(
        "--remote-output",
        default=os.environ.get("ZHANGQIU_REMOTE_OUTPUT", "/data/doc-parser/output/zhangqiu"),
        help="Remote directory containing parsed <book_slug>/ outputs",
    )
    parser.add_argument(
        "--remote-parser-bin",
        default=os.environ.get("ZHANGQIU_REMOTE_PARSER_BIN", "run-pdf-tool.sh"),
        help="Remote MinerU wrapper script path",
    )
    parser.add_argument(
        "--parsed-root",
        type=Path,
        default=ROOT / "data" / "private" / "drive_mirror" / "parsed",
        help="Local mirrored parsed directory root",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_sync_raw = sub.add_parser("sync-raw", help="Server-side rclone copy from source Drive folder to raw-pdfs")
    p_sync_raw.add_argument("--src-remote", default="gdrive:章丘")
    p_sync_raw.add_argument("--raw-remote", default="gdrive:AI-Cloud-Hub/datasets/zhangqiu/raw-pdfs")
    p_sync_raw.add_argument("--transfers", type=int, default=8)

    p_parse = sub.add_parser("parse-remote", help="Run single-SSH multi-GPU dynamic parser dispatcher")
    p_parse.add_argument("--source-ids", nargs="+", required=True, help="Target source_ids (e.g. ZQ-S046 ZQ-S047)")
    p_parse.add_argument("--gpus", default="0,1,2,3", help="Comma-separated CUDA GPU indices")
    p_parse.add_argument("--tier", default="advanced")
    p_parse.add_argument("--ocr-mode", default="ocr", choices=["ocr", "auto"])
    p_parse.add_argument("--poll-seconds", type=int, default=15)
    p_parse.add_argument("--dry-run", action="store_true", help="Print remote dispatcher script without executing")

    p_text = sub.add_parser("pull-text", help="Fast-pull full.md/metadata/toc/content_list (excludes images/.chunks)")
    p_text.add_argument("--source-ids", nargs="+", required=True)
    p_text.add_argument("--workers", type=int, default=2)

    p_imgs = sub.add_parser("pull-images", help="Pull images/ with tar stdout-drain guard and verify 0 broken links")
    p_imgs.add_argument("--source-ids", nargs="+", required=True)
    p_imgs.add_argument("--workers", type=int, default=2)

    p_drive = sub.add_parser("sync-drive", help="Upload audited local parsed dirs (excluding .chunks) to Google Drive")
    p_drive.add_argument("--source-ids", nargs="+", required=True)
    p_drive.add_argument("--drive-parsed-base", default="gdrive:AI-Cloud-Hub/datasets/zhangqiu/parsed")
    p_drive.add_argument("--drive-inbox-base", default="", help="Optional inbox-processed/YYYY-MM remote base")
    p_drive.add_argument("--inbox-date-prefix", default="", help="Optional YYYYMMDD prefix for inbox mirror dir")
    p_drive.add_argument("--transfers", type=int, default=16)

    p_audit = sub.add_parser("audit-images", help="Verify local images/ parity and 0 broken full.md image links")
    p_audit.add_argument("--source-ids", nargs="*", default=None, help="Optional subset of source_ids (default: all)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "sync-raw":
        return cmd_sync_raw(args)
    if args.command == "parse-remote":
        return cmd_parse_remote(args)
    if args.command == "pull-text":
        return cmd_pull(args, images=False)
    if args.command == "pull-images":
        return cmd_pull(args, images=True)
    if args.command == "sync-drive":
        return cmd_sync_drive(args)
    if args.command == "audit-images":
        return cmd_audit_images(args)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
