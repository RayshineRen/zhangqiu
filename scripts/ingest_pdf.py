#!/usr/bin/env python3
"""Page-addressable, resumable PDF extraction. Full books stay outside public Git."""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import csv
import datetime as dt
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]
    import msvcrt

# This must be set before importing ONNX Runtime (directly or through RapidOCR),
# including in spawned processes. Do not use setdefault: a caller value of 0 must
# not enable an unnecessary network side effect for local document processing.
# Upstream privacy guidance: https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import fitz

PIPELINE_VERSION = "1.1.0"
GOOD_PAGE_STATUSES = {"complete", "needs_review", "blank"}
_worker_document = None
_worker_settings = None
_worker_rapidocr = None


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content.encode("utf-8") if isinstance(content, str) else content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp_name)


def write_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def log(event, **values):
    print(json.dumps({"event": event, **values}, ensure_ascii=False), flush=True)


def text_char_count(text):
    return sum(not char.isspace() for char in text)


def meaningful_native(text, minimum):
    meaningful = sum(char.isalnum() for char in text)
    return meaningful >= minimum and text.count("\ufffd") <= max(1, len(text) * 0.01)


def parse_page_selection(specification, page_count):
    """Resolve explicit 1-based pages without silently accepting missing or invalid ranges."""
    selected = set()
    if not specification:
        return selected
    for part in specification.split(","):
        match = re.fullmatch(r"([0-9]+)(?:\s*-\s*([0-9]+))?", part.strip())
        if not match:
            raise ValueError("force-ocr-pages must contain comma-separated page numbers or ranges")
        start, end = int(match[1]), int(match[2] or match[1])
        if start < 1 or end < start or end > page_count:
            raise ValueError(f"force-ocr-pages range {part!r} is outside 1..{page_count} or reversed")
        selected.update(range(start, end + 1))
    return selected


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


def probe_tesseract(executable, language, tessdata_dir):
    binary = shutil.which(str(executable))
    result = {"available": False, "binary": binary, "version": None,
              "requested_languages": language.split("+"), "missing_languages": [],
              "model_sha256": {}, "reason": None}
    if not binary:
        result["reason"] = "Tesseract executable not found"
        return result
    command = [binary]
    if tessdata_dir:
        command += ["--tessdata-dir", str(Path(tessdata_dir).resolve())]
    try:
        probe = subprocess.run(command + ["--list-langs"], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=20, check=True)
        lines = (probe.stdout + "\n" + probe.stderr).splitlines()
        available = {line.strip() for line in lines if re.fullmatch(r"[\w/.-]+", line.strip())}
        result["missing_languages"] = [x for x in result["requested_languages"] if x not in available]
        version = subprocess.run([binary, "--version"], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=20, check=True)
        result["version"] = version.stdout.splitlines()[0]
        if tessdata_dir:
            for lang in result["requested_languages"]:
                model = Path(tessdata_dir) / f"{lang}.traineddata"
                if model.is_file():
                    result["model_sha256"][lang] = sha256_file(model)
        result["available"] = not result["missing_languages"]
        if result["missing_languages"]:
            result["reason"] = "Missing OCR languages: " + ", ".join(result["missing_languages"])
    except (OSError, subprocess.SubprocessError) as error:
        result["reason"] = f"OCR preflight failed: {type(error).__name__}: {error}"
    return result


def probe_rapidocr():
    result = {"available": False, "binary": None, "version": None,
              "requested_languages": ["PP-OCRv4 Chinese/English model"], "missing_languages": [],
              "model_sha256": {}, "reason": None, "telemetry_disabled": True,
              "telemetry_controls": ["ORT_DISABLE_TELEMETRY=1 before import", "disable_telemetry_events()"],
              "telemetry_reference": "https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md"}
    try:
        spec = importlib.util.find_spec("rapidocr_onnxruntime")
        if not spec or not spec.origin:
            raise ImportError("rapidocr_onnxruntime is not installed in this Python environment")
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        import onnxruntime as ort
        ort.disable_telemetry_events()
        import cv2
        cv2.setNumThreads(1)
        import rapidocr_onnxruntime  # Validate runtime dependencies without creating inference sessions.
        result["version"] = importlib.metadata.version("rapidocr_onnxruntime")
        result["runtime_versions"] = {"onnxruntime": ort.__version__, "opencv": cv2.__version__}
        result["threading"] = {"opencv_num_threads": cv2.getNumThreads(),
                               "onnxruntime_intra_op_num_threads": 1,
                               "onnxruntime_inter_op_num_threads": 1,
                               "worker_OMP_NUM_THREADS": 1, "worker_OPENBLAS_NUM_THREADS": 1}
        model_dir = Path(spec.origin).parent / "models"
        for model in sorted(model_dir.glob("*.onnx")):
            result["model_sha256"][model.name] = sha256_file(model)
        if not result["model_sha256"]:
            raise ValueError("Bundled RapidOCR models were not found")
        result["available"] = True
    except Exception as error:
        result["reason"] = f"RapidOCR preflight failed: {type(error).__name__}: {error}"
    return result


def arrange_ocr_lines(raw_lines, minimum_line_confidence):
    """Conservative column separation, with original boxes and order kept for correction."""
    lines = []
    for index, value in enumerate(raw_lines or []):
        box, text, confidence = value[:3]
        points = [[round(float(x), 2), round(float(y), 2)] for x, y in box]
        text = str(text).strip()
        if not text:
            continue
        xs, ys = [point[0] for point in points], [point[1] for point in points]
        lines.append({"line_id": index, "box": points, "text": text,
                      "confidence": round(float(confidence) * 100, 2),
                      "bounds": [min(xs), min(ys), max(xs), max(ys)], "column": None})
    if not lines:
        return "", None, [], {"type": "no_text", "reading_order": [], "table_structure": "not_reconstructed"}, []
    left_edge = min(line["bounds"][0] for line in lines)
    right_edge = max(line["bounds"][2] for line in lines)
    width = max(1, right_edge - left_edge)
    top_edge = min(line["bounds"][1] for line in lines)
    bottom_edge = max(line["bounds"][3] for line in lines)
    height = max(1, bottom_edge - top_edge)
    candidates = []
    if len(lines) >= 14:
        for fraction in (0.45, 0.475, 0.5, 0.525, 0.55):
            split = left_edge + fraction * width
            crossing = []
            for line in lines:
                x0, y0, x1, y1 = line["bounds"]
                center_x, center_y = (x0 + x1) / 2, (y0 + y1) / 2
                wide_span = x1 - x0 >= width * 0.65
                centered_edge_label = (abs(center_x - split) < width * 0.06 and
                                       (center_y < top_edge + height * 0.08 or
                                        center_y > bottom_edge - height * 0.05))
                if x0 < split < x1 and (wide_span or centered_edge_label):
                    crossing.append(line)
            # Individual text lines can protrude a few pixels into the gutter. Assign them
            # by centre instead of falsely treating them as section-spanning headings.
            left = [line for line in lines if line not in crossing and
                    (line["bounds"][0] + line["bounds"][2]) / 2 < split]
            right = [line for line in lines if line not in crossing and line not in left]
            if min(len(left), len(right)) < max(5, int(len(lines) * 0.2)) or len(crossing) > len(lines) * 0.15:
                continue
            left_y = (min(line["bounds"][1] for line in left), max(line["bounds"][3] for line in left))
            right_y = (min(line["bounds"][1] for line in right), max(line["bounds"][3] for line in right))
            overlap = max(0, min(left_y[1], right_y[1]) - max(left_y[0], right_y[0]))
            if overlap / max(1, min(left_y[1] - left_y[0], right_y[1] - right_y[0])) < 0.5:
                continue
            candidates.append((len(crossing), -min(len(left), len(right)), split, left, right, crossing))
    sort_key = lambda line: ((line["bounds"][1] + line["bounds"][3]) / 2, line["bounds"][0])
    layout_type, split = "single_or_unresolved", None
    warnings = []
    if candidates:
        _, _, split, left, right, spanning = min(
            candidates, key=lambda value: (value[0], value[1], abs(value[2] - left_edge - width / 2)))
        layout_type = "two_columns_heuristic"
        warnings.append("two_column_reading_order_needs_review")
        for line in left:
            line["column"] = "left"
        for line in right:
            line["column"] = "right"
        for line in spanning:
            line["column"] = "spanning"
        ordered = []
        remaining = left + right
        for span in sorted(spanning, key=sort_key):
            cutoff = sort_key(span)[0]
            before = [line for line in remaining if sort_key(line)[0] < cutoff]
            ordered += sorted([line for line in before if line["column"] == "left"], key=sort_key)
            ordered += sorted([line for line in before if line["column"] == "right"], key=sort_key)
            ordered.append(span)
            remaining = [line for line in remaining if line not in before]
        ordered += sorted([line for line in remaining if line["column"] == "left"], key=sort_key)
        ordered += sorted([line for line in remaining if line["column"] == "right"], key=sort_key)
    else:
        ordered = lines  # Preserve detector order when the column hypothesis is uncertain.
    low_confidence = [line["line_id"] for line in lines if line["confidence"] < minimum_line_confidence]
    if low_confidence:
        warnings.append("low_confidence_ocr_lines")
    numeric = sum(bool(re.search(r"\d", line["text"])) for line in lines)
    if len(lines) >= 20 and numeric / len(lines) >= 0.35:
        warnings.append("possible_table_structure_not_reconstructed")
    weighted = sum(line["confidence"] * max(1, text_char_count(line["text"])) for line in lines)
    weight = sum(max(1, text_char_count(line["text"])) for line in lines)
    layout = {"type": layout_type, "column_split_x": round(split, 2) if split is not None else None,
              "reading_order": [line["line_id"] for line in ordered],
              "low_confidence_line_ids": low_confidence,
              "coordinate_space": "OCR input image pixels", "table_structure": "not_reconstructed"}
    return "\n".join(line["text"] for line in ordered), round(weighted / weight, 2), lines, layout, warnings


def parse_tsv(tsv):
    """Keep line structure while removing only artificial spaces between CJK tokens."""
    if not tsv.startswith("level\tpage_num\t"):
        raise ValueError("OCR did not return the requested TSV structure; output cannot be treated as empty text")
    lines, last_key, current = [], None, []
    confidence_sum, confidence_weight, words = 0.0, 0, 0
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row.get("level") != "5":
            continue
        text = (row.get("text") or "").strip()
        if not text:
            continue
        key = tuple(row.get(x) for x in ("block_num", "par_num", "line_num"))
        if key != last_key and current:
            lines.append(" ".join(current))
            current = []
        current.append(text)
        last_key = key
        words += 1
        try:
            confidence = float(row.get("conf", "-1"))
        except ValueError:
            confidence = -1
        if confidence >= 0:
            weight = max(1, text_char_count(text))
            confidence_sum += confidence * weight
            confidence_weight += weight
    if current:
        lines.append(" ".join(current))
    text = "\n".join(lines)
    text = re.sub(r"(?<=[\u3400-\u9fff])[ \t]+(?=[\u3400-\u9fff])", "", text)
    mean = round(confidence_sum / confidence_weight, 2) if confidence_weight else None
    return text, mean, words


def init_worker(input_path, settings):
    # Each process opens its own MuPDF document. PyMuPDF is not shared across threads.
    global _worker_document, _worker_settings, _worker_rapidocr
    _worker_document = fitz.open(input_path)
    _worker_settings = settings
    if settings["engine"] == "rapidocr":
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        os.environ["OMP_NUM_THREADS"] = "1"
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        import onnxruntime as ort
        ort.disable_telemetry_events()
        import cv2
        cv2.setNumThreads(1)
        from rapidocr_onnxruntime import RapidOCR
        _worker_rapidocr = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)


def ocr_page(page_number):
    settings = _worker_settings
    page = _worker_document[page_number - 1]
    started = time.monotonic()
    result = {"physical_page": page_number, "method": settings["engine"] + "_ocr",
              "status": "failed", "text": "", "ocr_mean_confidence": None,
              "ocr_word_count": 0, "warnings": [], "error": None}
    try:
        with tempfile.TemporaryDirectory(prefix=f"zq-p{page_number:04d}-", dir=settings["render_dir"]) as directory:
            image_path = Path(directory) / "page.png"
            direct = False
            actual_dpi = settings["dpi"]
            if not settings["render_always"] and page.rotation == 0:
                image_info = page.get_image_info(xrefs=True)
                if len(image_info) == 1:
                    info = image_info[0]
                    transform = info["transform"]
                    coverage = (fitz.Rect(info["bbox"]) & page.rect).get_area() / max(1, page.rect.get_area())
                    # Preserve adequate-resolution full-page scans. Smaller scans are enlarged;
                    # rotations, skew, masks, multiple images and vector overlays use rendering.
                    if (info.get("xref") and coverage >= 0.98 and info["width"] >= 1200
                            and not info.get("has-mask") and abs(transform[1]) < 0.001
                            and abs(transform[2]) < 0.001 and transform[0] > 0 and transform[3] > 0
                            and not page.get_drawings() and not page.get_text().strip()):
                        extracted = _worker_document.extract_image(info["xref"])
                        if extracted and extracted["ext"] in {"png", "jpg", "jpeg", "tif", "tiff"}:
                            image_path = Path(directory) / ("scan." + extracted["ext"])
                            image_path.write_bytes(extracted["image"])
                            actual_dpi = max(72, round(info["width"] / page.rect.width * 72))
                            direct = True
            if not direct:
                pixmap = page.get_pixmap(dpi=settings["dpi"], colorspace=fitz.csRGB, alpha=False)
                pixmap.save(image_path)
                del pixmap
            result["ocr_input"] = "embedded_page_scan" if direct else "rendered_page"
            result["ocr_input_dpi"] = actual_dpi
            process = None
            if settings["engine"] == "rapidocr":
                raw_lines, engine_elapsed = _worker_rapidocr(str(image_path))
                text, confidence, line_records, layout, warnings = arrange_ocr_lines(
                    raw_lines, settings["minimum_line_confidence"])
                words = 0  # RapidOCR emits lines, not a word-level transcript.
                result.update(ocr_lines=line_records, ocr_line_count=len(line_records), layout=layout,
                              ocr_engine_elapsed_seconds=engine_elapsed)
                result["warnings"].extend(warnings)
            else:
                command = [settings["binary"], str(image_path), "stdout", "-l", settings["language"],
                           "--dpi", str(actual_dpi), "--psm", str(settings["psm"])]
                if settings["tessdata_dir"]:
                    command += ["--tessdata-dir", settings["tessdata_dir"]]
                # Custom tessdata may contain models without configs/tsv. Validate the header too.
                command += ["-c", "tessedit_create_tsv=1"]
                environment = os.environ.copy()
                environment["OMP_THREAD_LIMIT"] = "1"
                process = subprocess.run(command, capture_output=True, text=True,
                                         encoding="utf-8", errors="replace", env=environment,
                                         timeout=settings["timeout"])
                if process.returncode:
                    raise RuntimeError(f"Tesseract exited {process.returncode}: {process.stderr[-1500:]}")
                text, confidence, words = parse_tsv(process.stdout)
            result.update(text=text, ocr_mean_confidence=confidence, ocr_word_count=words,
                          status="complete")
            if not text.strip():
                # Diagnostic only: a dark frame can make an otherwise blank scan nonblank.
                pixmap = page.get_pixmap(dpi=72, colorspace=fitz.csGRAY, alpha=False)
                samples = pixmap.samples
                samples = samples[::max(1, len(samples) // 50000)]
                result["render_nonwhite_fraction"] = round(sum(value < 235 for value in samples) / len(samples), 5)
                del pixmap, samples
                if result["render_nonwhite_fraction"] < 0.001:
                    result["status"] = "blank"
                    result["warnings"].append("ocr_empty_apparently_blank_page")
                else:
                    result["status"] = "needs_review"
                    result["warnings"].append("ocr_empty_nonblank_page_check_image")
            elif confidence is None or confidence < settings["minimum_confidence"]:
                result["status"] = "needs_review"
                result["warnings"].append("low_ocr_confidence")
            elif result["warnings"]:
                result["status"] = "needs_review"
            if process and process.stderr.strip():
                result["engine_note"] = process.stderr[-1000:]
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        result["warnings"].append("ocr_failed_retry_required")
    result["elapsed_seconds"] = round(time.monotonic() - started, 3)
    result["char_count"] = text_char_count(result["text"])
    return result


def store_image(image_bytes, extension, image_dir, assets, xref, role):
    digest = hashlib.sha256(image_bytes).hexdigest()
    asset_id = "img-" + digest
    extension = re.sub(r"[^a-zA-Z0-9]", "", extension or "bin").lower() or "bin"
    if asset_id not in assets:
        name = f"images/{digest}.{extension}"
        path = image_dir.parent / name
        if not path.exists() or path.stat().st_size != len(image_bytes):
            atomic_write(path, image_bytes)
        assets[asset_id] = {"asset_id": asset_id, "path": name, "sha256": digest,
                            "bytes": len(image_bytes), "extension": extension,
                            "pdf_xrefs": [xref] if xref else [], "roles": [role],
                            "public_status": "not_cleared"}
    else:
        if xref and xref not in assets[asset_id]["pdf_xrefs"]:
            assets[asset_id]["pdf_xrefs"].append(xref)
        if role not in assets[asset_id]["roles"]:
            assets[asset_id]["roles"].append(role)
    return asset_id


def collect_images(document, cache_dir):
    catalog_path = cache_dir / "image_catalog.json"
    if catalog_path.exists():
        catalog = json.loads(catalog_path.read_text("utf-8"))
        if len(catalog.get("pages", [])) == len(document) and all(
                (cache_dir / asset["path"]).is_file() and
                (cache_dir / asset["path"]).stat().st_size == asset["bytes"]
                for asset in catalog.get("assets", [])) and not catalog.get("errors"):
            return catalog
    image_dir = cache_dir / "images"
    image_dir.mkdir(exist_ok=True)
    assets, xrefs, page_rows, errors = {}, {}, [], []
    for number, page in enumerate(document, 1):
        mappings, page_errors, seen = [], [], set()
        for item in page.get_images(full=True):
            xref, soft_mask = item[0], item[1]
            if not xref or xref in seen:
                continue
            seen.add(xref)
            try:
                rectangles = page.get_image_rects(xref)
                boxes = [[round(x, 3) for x in rectangle] for rectangle in rectangles]
                page_area = max(1, page.rect.get_area())
                coverage = max([(rectangle & page.rect).get_area() / page_area
                                for rectangle in rectangles] or [0])
                role = "page_scan" if coverage >= 0.8 else "embedded_image"
                if xref not in xrefs:
                    extracted = document.extract_image(xref)
                    if not extracted:
                        raise ValueError("PDF image stream could not be extracted")
                    xrefs[xref] = store_image(extracted["image"], extracted["ext"], image_dir,
                                              assets, xref, role)
                asset_id = xrefs[xref]
                if role not in assets[asset_id]["roles"]:
                    assets[asset_id]["roles"].append(role)
                mapping = {"asset_id": asset_id, "pdf_xref": xref, "role": role,
                           "bboxes": boxes, "page_coverage": round(coverage, 5)}
                if soft_mask:
                    if soft_mask not in xrefs:
                        mask = document.extract_image(soft_mask)
                        if not mask:
                            raise ValueError("PDF soft mask could not be extracted")
                        xrefs[soft_mask] = store_image(mask["image"], mask["ext"], image_dir,
                                                       assets, soft_mask, "alpha_mask")
                    mapping["alpha_mask_asset_id"] = xrefs[soft_mask]
                mappings.append(mapping)
            except Exception as error:
                page_errors.append({"physical_page": number, "xref": xref,
                                    "error": f"{type(error).__name__}: {error}"})
        # Inline images are absent from get_images(). Preserve them as extracted image blocks.
        try:
            info = page.get_image_info(xrefs=True)
            if any(not value.get("xref") for value in info):
                for block in page.get_text("dict", flags=fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
                    if block.get("type") != 1:
                        continue
                    digest_id = "img-" + hashlib.sha256(block["image"]).hexdigest()
                    if any(mapping["asset_id"] == digest_id for mapping in mappings):
                        continue
                    box = fitz.Rect(block["bbox"])
                    coverage = (box & page.rect).get_area() / max(1, page.rect.get_area())
                    role = "page_scan" if coverage >= 0.8 else "embedded_image"
                    asset_id = store_image(block["image"], block.get("ext"), image_dir,
                                           assets, None, role)
                    mappings.append({"asset_id": asset_id, "pdf_xref": None, "role": role,
                                     "bboxes": [list(box)], "page_coverage": round(coverage, 5)})
        except Exception as error:
            page_errors.append({"physical_page": number, "xref": None,
                                "error": f"Inline image inspection: {type(error).__name__}: {error}"})
        page_rows.append({"physical_page": number, "images": mappings})
        errors.extend(page_errors)
        if number % 100 == 0 or number == len(document):
            log("images", completed=number, total=len(document), unique_images=len(assets))
    catalog = {"assets": list(assets.values()), "pages": page_rows, "errors": errors}
    write_json(catalog_path, catalog)
    return catalog


def package_images(cache_dir, catalog, output, source_id):
    destination = output / "images.zip"
    temporary = output / ".images.zip.tmp"
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            for asset in catalog["assets"]:
                archive.write(cache_dir / asset["path"], asset["path"])
            index = {"source_id": source_id, "physical_page_numbering": "1-based PDF pages",
                     "assets": catalog["assets"], "pages": catalog["pages"], "errors": catalog["errors"]}
            archive.writestr("image_index.json", json.dumps(index, ensure_ascii=False, indent=2))
        with zipfile.ZipFile(temporary) as archive:
            if len(archive.namelist()) != len(catalog["assets"]) + 1:
                raise ValueError("Image archive member count mismatch")
            bad_file = archive.testzip()
            if bad_file:
                raise ValueError(f"Image archive CRC failure: {bad_file}")
        os.replace(temporary, destination)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def ingest(args):
    input_path, output = Path(args.input).resolve(), Path(args.output).resolve()
    if not input_path.is_file():
        raise ValueError(f"Input file does not exist: {input_path}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.source_id):
        raise ValueError("source-id must be a stable ASCII identifier")
    output.mkdir(parents=True, exist_ok=True)
    source_sha = sha256_file(input_path)
    existing_path = output / "manifest.json"
    existing = json.loads(existing_path.read_text("utf-8")) if existing_path.exists() else None
    if existing and (existing.get("source_id") != args.source_id or
                     existing.get("source_sha256") != source_sha):
        raise ValueError("Output belongs to a different source or changed PDF; use a new output directory/version")
    document = fitz.open(input_path)
    try:
        if document.needs_pass:
            raise ValueError("Encrypted PDF requires an unlocked input copy")
        if not len(document):
            raise ValueError("PDF has no pages")
        forced_pages = parse_page_selection(args.force_ocr_pages, len(document))
    except Exception:
        document.close()
        raise
    ocr = (probe_rapidocr() if args.ocr_engine == "rapidocr" else
           probe_tesseract(args.tesseract, args.ocr_lang, args.tessdata_dir))
    configuration = {"pipeline_version": PIPELINE_VERSION, "pymupdf_version": fitz.VersionBind,
                     "dpi": args.dpi, "ocr_lang": args.ocr_lang, "psm": args.psm,
                     "render_always": args.render_always,
                     "ocr_engine": args.ocr_engine, "force_ocr": args.force_ocr,
                     "minimum_line_confidence": args.min_line_confidence,
                     "min_native_chars": args.min_native_chars,
                     "minimum_confidence": args.min_ocr_confidence,
                     "ocr_version": ocr["version"], "model_sha256": ocr["model_sha256"]}
    # Optional extraction policies do not change the fingerprint of existing default jobs.
    if forced_pages:
        configuration["force_ocr_pages"] = sorted(forced_pages)
    if args.native_needs_review:
        configuration["native_needs_review"] = True
    if args.preserve_native_text:
        configuration["preserve_native_text"] = True
    fingerprint = hashlib.sha256(json.dumps(configuration, sort_keys=True).encode()).hexdigest()
    cache_dir = output / ".cache" / (source_sha[:16] + "-" + fingerprint[:16])
    page_cache = cache_dir / "pages"
    page_cache.mkdir(parents=True, exist_ok=True)
    render_dir = cache_dir / "render"
    render_dir.mkdir(exist_ok=True)
    manifest = {"schema_version": 1, "pipeline_version": PIPELINE_VERSION,
                "source_id": args.source_id, "title": args.title or input_path.stem,
                "original_filename": args.original_name or input_path.name,
                "source_sha256": source_sha, "source_bytes": input_path.stat().st_size,
                "source_url": args.source_url, "drive_file_id": args.drive_file_id,
                "page_count": len(document), "pdf_metadata": document.metadata,
                "started_at": existing.get("started_at", utc_now()) if existing else utc_now(),
                "updated_at": utc_now(), "status": "processing", "parsing_complete": False,
                "verification_status": "pending_review", "public_status": "not_cleared",
                "configuration": configuration, "configuration_sha256": fingerprint,
                "ocr_engine": ocr,
                "page_number_note": "physical_page is 1-based; printed_page is unverified and null",
                "completion_note": "done means extraction completed; OCR text and image interpretation still need review"}
    write_json(existing_path, manifest)
    log("start", source_id=args.source_id, pages=len(document), source_sha256=source_sha,
        ocr_available=ocr["available"], workers=args.workers)
    catalog = collect_images(document, cache_dir)
    records, pending, reused = {}, [], 0
    image_pages = {row["physical_page"]: row["images"] for row in catalog["pages"]}
    for number, page in enumerate(document, 1):
        checkpoint = page_cache / f"{number:05d}.json"
        if checkpoint.exists():
            try:
                record = json.loads(checkpoint.read_text("utf-8"))
                if record.get("physical_page") == number and record.get("status") in GOOD_PAGE_STATUSES:
                    records[number] = record
                    reused += 1
                    continue
            except (OSError, ValueError):
                pass
        native = page.get_text("text", sort=True).strip()
        base = {"source_id": args.source_id, "physical_page": number, "printed_page": None,
                "pdf_page_label": page.get_label() or None, "images": image_pages[number],
                "native_text_char_count": text_char_count(native),
                "verification_status": "pending_review", "ocr_mean_confidence": None,
                "ocr_word_count": 0, "warnings": [], "error": None}
        if args.preserve_native_text:
            base["native_text"] = native
        if not args.force_ocr and number not in forced_pages and meaningful_native(native, args.min_native_chars):
            base.update(method="native_text", status="complete", text=native, char_count=text_char_count(native))
            if args.native_needs_review:
                base.update(status="needs_review", warnings=["existing_text_layer_unverified"],
                            layout={"type": "existing_text_layer", "table_structure": "not_reconstructed"})
        elif not native and not image_pages[number] and not page.get_drawings():
            base.update(method="empty_pdf_page", status="blank", text="", char_count=0,
                        warnings=["no_text_images_or_vector_drawings"])
        elif not ocr["available"]:
            base.update(method="ocr_unavailable", status="needs_ocr", text=native,
                        char_count=text_char_count(native), warnings=[ocr["reason"]])
        else:
            base["native_text_fallback"] = native
            records[number] = base
            pending.append(number)
            continue
        records[number] = base
        write_json(checkpoint, base)
    log("prepared", reused_pages=reused, ocr_pending=len(pending), total=len(document))
    if pending:
        settings = {"binary": ocr["binary"], "language": args.ocr_lang,
                    "engine": args.ocr_engine, "minimum_line_confidence": args.min_line_confidence,
                    "tessdata_dir": str(Path(args.tessdata_dir).resolve()) if args.tessdata_dir else None,
                    "render_dir": str(render_dir), "dpi": args.dpi, "psm": args.psm,
                    "render_always": args.render_always,
                    "timeout": args.ocr_timeout, "minimum_confidence": args.min_ocr_confidence}
        completed, last_log = len(document) - len(pending), time.monotonic()
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers,
                mp_context=multiprocessing.get_context("spawn"), initializer=init_worker,
                initargs=(str(input_path), settings)) as pool:
            futures = {pool.submit(ocr_page, number): number for number in pending}
            for future in concurrent.futures.as_completed(futures):
                number = futures[future]
                try:
                    result = future.result()
                except Exception as error:
                    result = {"method": args.ocr_engine + "_ocr", "status": "failed", "text": "", "char_count": 0,
                              "error": f"Worker failure: {type(error).__name__}: {error}",
                              "warnings": ["worker_failed_retry_required"]}
                record = records[number]
                record.update(result)
                if record["status"] == "failed" and record.get("native_text_fallback"):
                    record["text"] = record["native_text_fallback"]
                    record["char_count"] = text_char_count(record["text"])
                    record["warnings"].append("partial_native_text_retained")
                record.pop("native_text_fallback", None)
                write_json(page_cache / f"{number:05d}.json", record)
                completed += 1
                if completed % 10 == 0 or time.monotonic() - last_log > 20 or completed == len(document):
                    log("pages", completed=completed, total=len(document), last_page=number,
                        last_status=record["status"])
                    last_log = time.monotonic()
    ordered = [records[number] for number in range(1, len(document) + 1)]
    if any(row.get("status") is None for row in ordered):
        raise ValueError("A page is missing its completion status")
    atomic_write(output / "pages.jsonl", "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in ordered))
    title = manifest["title"].replace("\n", " ")
    plain = [title, f"Source: {args.source_id} | SHA256: {source_sha}",
             "页码为 PDF 物理页码；OCR 结果未经人工核对。\n"]
    markdown = [f"# {title}", f"\n- 来源 ID：`{args.source_id}`\n- 原件 SHA256：`{source_sha}`",
                "- 以下页码为从 1 开始的 PDF 物理页码，不是书内印刷页码。",
                "- OCR 结果尚未人工复核；解析完成不代表史实核验完成。\n"]
    for row in ordered:
        number = row["physical_page"]
        plain += [f"\n=== PDF PAGE {number:04d} | {row['method']} | {row['status']} ===\n", row["text"]]
        markdown += [f"\n## PDF 第 {number} 页\n", f"<!-- source_id={args.source_id}; physical_page={number}; method={row['method']}; status={row['status']} -->\n",
                     row["text"] or f"[本页未提取到文本，状态：{row['status']}；请查看对应原图。]"]
    atomic_write(output / "text.txt", "\n".join(plain) + "\n")
    atomic_write(output / "text.md", "\n".join(markdown) + "\n")
    write_json(output / "image_index.json", {"source_id": args.source_id, **catalog})
    package_images(cache_dir, catalog, output, args.source_id)
    counts = {status: sum(row["status"] == status for row in ordered)
              for status in ("complete", "needs_review", "blank", "needs_ocr", "failed")}
    complete = not counts["failed"] and not counts["needs_ocr"] and not catalog["errors"]
    status = "done" if complete else ("failed" if counts["failed"] or catalog["errors"] else "needs_ocr")
    manifest.update(status=status, parsing_complete=complete, updated_at=utc_now(),
                    page_status_counts=counts, pages_with_text=sum(bool(row["text"].strip()) for row in ordered),
                    text_characters=sum(row["char_count"] for row in ordered),
                    unique_image_count=len(catalog["assets"]),
                    image_occurrence_count=sum(len(row["images"]) for row in ordered),
                    image_errors=catalog["errors"], reused_page_count=reused,
                    method_counts={method: sum(row["method"] == method for row in ordered)
                                   for method in sorted({row["method"] for row in ordered})},
                    quality_review_pages=[row["physical_page"] for row in ordered if row["status"] == "needs_review"],
                    empty_nonblank_pages=[row["physical_page"] for row in ordered
                                          if "ocr_empty_nonblank_page_check_image" in row["warnings"]],
                    checks={"all_pages_present": len(ordered) == len(document),
                            "all_images_extracted": not catalog["errors"], "image_zip_crc_ok": True},
                    outputs={name: {"sha256": sha256_file(output / name), "bytes": (output / name).stat().st_size}
                             for name in ("text.txt", "text.md", "pages.jsonl", "image_index.json", "images.zip")})
    write_json(existing_path, manifest)
    document.close()
    log("finished", source_id=args.source_id, status=status, pages=len(ordered),
        pages_with_text=manifest["pages_with_text"], unique_images=manifest["unique_image_count"],
        review_pages=counts["needs_review"], output=str(output))
    return 0 if complete else 2


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Local source PDF")
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--title")
    parser.add_argument("--original-name")
    parser.add_argument("--source-url")
    parser.add_argument("--drive-file-id")
    parser.add_argument("--output", required=True)
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--ocr-lang", default="chi_sim+eng")
    parser.add_argument("--ocr-engine", choices=("tesseract", "rapidocr"), default="tesseract")
    parser.add_argument("--force-ocr", action="store_true", help="OCR even pages with an existing text layer")
    parser.add_argument("--force-ocr-pages", help="Force OCR on 1-based pages, for example 1-3,8,12-14")
    parser.add_argument("--native-needs-review", action="store_true",
                        help="Mark reused existing text layers as unverified and needing review")
    parser.add_argument("--preserve-native-text", action="store_true",
                        help="Retain the original extracted text layer in each pages.jsonl record")
    parser.add_argument("--tessdata-dir")
    parser.add_argument("--tesseract", default="tesseract")
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--render-always", action="store_true",
                        help="Rasterize even adequate-resolution full-page scan images")
    parser.add_argument("--psm", type=int, default=3, choices=range(0, 14))
    parser.add_argument("--ocr-timeout", type=int, default=180)
    parser.add_argument("--min-native-chars", type=int, default=32)
    parser.add_argument("--min-ocr-confidence", type=float, default=65.0)
    parser.add_argument("--min-line-confidence", type=float, default=80.0,
                        help="Flag RapidOCR lines below this 0-100 engine confidence")
    args = parser.parse_args(argv)
    if args.workers < 1 or not 72 <= args.dpi <= 600 or args.ocr_timeout < 1:
        parser.error("workers >= 1, 72 <= dpi <= 600, and ocr-timeout >= 1 required")
    return args


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    try:
        with directory_lock(output / ".ingest.lock"):
            return ingest(args)
    except BlockingIOError:
        log("error", message="Another ingestion is already writing this output directory")
        return 3
    except Exception as error:
        log("error", message=f"{type(error).__name__}: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
