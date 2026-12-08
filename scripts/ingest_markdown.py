#!/usr/bin/env python3
"""Normalize broken linebreaks in Chinese/bilingual Markdown sources and package them
directly into standard AI Zhangqiu parsed/<book_slug>/ directories without OCR.

Produces MinerU-compatible full.md (with 1-based <!-- page: N --> logical section markers),
metadata.json, toc.json, content_list.json, and images/ directory so sync_mineru_to_local.py,
merge_entry_shards.py, build_topic_pack.py, serve_local_rag.py, and batch_gpu_ingest.py
audit-images all consume Markdown sources uniformly.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

MEDIAWIKI_HEADING_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$")
MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
HR_RE = re.compile(r"^(?:(?:[-*_]\s*){3,}|={4,}.*={4,}|\.{10,})$")
TOC_LINE_RE = re.compile(r"(?:\.{5,}|…{3,})\s*\d+\s*$")
PAGE_NUM_RE = re.compile(r"^(?:-\s*\d+\s*-|（原\s*PDF\s*第\s*\d+\s*页）|第\s*\d+\s*页|\d{1,4})$")
DYNASTY_YEAR_HEADER_RE = re.compile(
    r"^(?:元|明|清|民国|中华民国|建国前|建国后|初年|建国以来|"
    r"\d{3,4}年(?:\s*[（(][^）)\n]{1,28}[）)])?|"
    r"\d{1,2}月(?:\d{1,2}日)?)$"
)
OFFICIAL_STANDALONE_RE = re.compile(
    r"^(?:济南市章丘区人民政府(?:办公室)?|"
    r"章政字〔\d{4}〕\d+\s*号|"
    r"（此件公开发布）|"
    r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日(?:印发)?|"
    r"［[唐宋元明清民国今]+］.{1,18}|"
    r"《[^》]{1,40}》序|"
    r"目\s+录|说\s+明\s+书|"
    r"表\s*\d+[^\n]{0,30}|续表\s*\d+[^\n]{0,30}|图\s*\d+[^\n]{0,30})$"
)
SHORT_SECTION_TITLE_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百零\d]+[卷篇章类辑节回](?:\s|$|\u3000)[^\n]{0,36}|"
    r"[一二三四五六七八九十百]+、[^、，。！？；：,\.!?;:)）]{1,28}|"
    r"[（(][一二三四五六七八九十百]+[)）][^、，。！？；：,\.!?;:]{1,28}|"
    r"\d{1,2}[、.．]\s*[^、，。！？；：,\.!?;:]{1,24})$"
)
SHORT_ADDRESSEE_RE = re.compile(r"^[\u4e00-\u9fff]{2,14}[：:]$")
BULLET_OR_ORDERED_RE = re.compile(r"^(?:[-*+]\s+|\d+\.\s+)")
ENUM_ITEM_START_RE = re.compile(
    r"^(?:[一二三四五六七八九十百]+、|[（(][一二三四五六七八九十\d]+[)）]|\d{1,2}[、])"
)
CHRONICLE_ENTRY_RE = re.compile(r"^(?:\d{1,2}月(?:\d{1,2}日)?|\d{1,2}日|△|【[^】]{1,24}】)\s+")
NOTE_PREFIX_RE = re.compile(r"^(?:注|附|按|抄送)[：:]")
BIO_START_RE = re.compile(r"^[\u4e00-\u9fff]{2,4}\s*(?:1[789]\d{2}|20\d{2})年")

LEADING_CONT_PUNCT_RE = re.compile(r"^[，。、；：！？）》】”’,.!?;:\)\]]")
TERMINAL_PUNCT_RE = re.compile(r"(?:[。！？…!\?]|(?<!\d)\.)[”’》）】\)\]]*$")
CONT_END_PUNCT_RE = re.compile(r"[，、；—–\-（《“‘(\[]$")
PUA_RE = re.compile(r"[\ue000-\uf8ff]")


def cjk_display_width(text: str) -> int:
    """Estimate terminal/monospaced display width (2 for CJK/fullwidth/PUA, 1 for ASCII)."""
    width = 0
    for ch in text:
        code = ord(ch)
        if (
            0x2E80 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF
            or 0xFE10 <= code <= 0xFE6F
            or 0xFF00 <= code <= 0xFF60
            or 0xFFE0 <= code <= 0xFFE6
            or 0xE000 <= code <= 0xF8FF
            or 0x3000 <= code <= 0x303F
            or ch in "“”‘’—…·～〔〕【】《》"
        ):
            width += 2
        else:
            width += 1
    return width


def has_unclosed_delimiter(text: str) -> bool:
    """Return True if a line has an unmatched opening bracket or quote."""
    pairs = (("《", "》"), ("（", "）"), ("(", ")"), ("【", "】"), ("“", "”"), ("〔", "〕"))
    for left, right in pairs:
        if text.count(left) > text.count(right):
            return True
    return False


def _join_pair(prev: str, curr: str) -> str:
    left = prev.rstrip()
    right = curr.lstrip()
    if not left:
        return right
    if not right:
        return left
    # Insert a space only when joining two ASCII words (never split digits like 196+6 or CJK).
    if re.search(r"[A-Za-z,;]$", left) and re.match(r"^[A-Za-z]", right):
        return f"{left} {right}"
    return f"{left}{right}"


def _classify_line(raw_line: str) -> tuple[str, str]:
    """Classify a single line into a structural kind and return (kind, cleaned_line)."""
    if not raw_line.strip():
        return "BLANK", ""

    had_fullwidth_indent = raw_line.startswith("\u3000\u3000")
    stripped = raw_line.strip()

    m_mw = MEDIAWIKI_HEADING_RE.match(stripped)
    if m_mw:
        level = len(m_mw.group(1))
        return "HEADING_MW", f"{'#' * level} {m_mw.group(2).strip()}"

    if MD_HEADING_RE.match(stripped):
        return "HEADING", stripped
    if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
        return "TABLE", stripped
    if stripped.startswith(">"):
        return "BLOCKQUOTE", stripped
    if HR_RE.match(stripped):
        return "HR", stripped
    if TOC_LINE_RE.search(stripped):
        return "TOC_LINE", stripped
    if PAGE_NUM_RE.match(stripped):
        return "STANDALONE", stripped
    if DYNASTY_YEAR_HEADER_RE.match(stripped):
        return "STANDALONE", stripped
    if OFFICIAL_STANDALONE_RE.match(stripped):
        return "STANDALONE", stripped
    if SHORT_SECTION_TITLE_RE.match(stripped) and not has_unclosed_delimiter(stripped):
        return "STANDALONE", stripped
    if SHORT_ADDRESSEE_RE.match(stripped):
        return "STANDALONE", stripped
    if BULLET_OR_ORDERED_RE.match(stripped):
        # Preserve original indentation for nested markdown bullets
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        return "LIST_ITEM", (" " * indent) + stripped
    if had_fullwidth_indent:
        return "INDENT_PARA", stripped
    if (
        ENUM_ITEM_START_RE.match(stripped)
        or CHRONICLE_ENTRY_RE.match(stripped)
        or NOTE_PREFIX_RE.match(stripped)
        or BIO_START_RE.match(stripped)
    ):
        return "ITEM_START", stripped
    return "PROSE", stripped


def _estimate_section_wrap_width(classified: list[tuple[str, str]]) -> tuple[int, bool]:
    """Estimate the hard-wrap display column width for a section and whether hard wrapping occurs."""
    widths: list[int] = []
    mid_breaks = 0
    for idx, (kind, text) in enumerate(classified):
        if kind in {"PROSE", "ITEM_START", "INDENT_PARA"}:
            w = cjk_display_width(text)
            if 44 <= w <= 96:
                widths.append(w)
            if idx + 1 < len(classified):
                nkind, ntext = classified[idx + 1]
                if nkind == "PROSE" and not TERMINAL_PUNCT_RE.search(text) and w >= 44:
                    mid_breaks += 1
                elif nkind == "PROSE" and LEADING_CONT_PUNCT_RE.match(ntext):
                    mid_breaks += 1
    if len(widths) >= 3 and mid_breaks >= 1:
        widths.sort()
        median = widths[len(widths) // 2]
        return max(50, min(84, median)), True
    if mid_breaks >= 1 and widths:
        return max(50, min(84, min(widths) if len(widths) == 2 else max(widths))), True
    return 68, mid_breaks >= 1


def _should_join(
    prev_kind: str,
    curr_acc: str,
    last_raw: str,
    curr_kind: str,
    curr_text: str,
    wrap_width: int,
    has_hard_wraps: bool,
) -> bool:
    """Decide whether curr_text is a hard-wrapped continuation of the previous block."""
    if prev_kind not in {"PROSE", "ITEM_START", "INDENT_PARA", "LIST_ITEM"}:
        return False

    # Allow joining an ITEM_START only when the previous line clearly broke mid-delimiter or mid-enumeration
    # (e.g. '今属一、二、\n三、六、七村)').
    if curr_kind == "ITEM_START":
        if has_unclosed_delimiter(curr_acc) or has_unclosed_delimiter(last_raw) or last_raw.endswith(("、", "，")):
            return True
        return False

    if curr_kind != "PROSE":
        return False

    # Guard against merging parallel short disambiguation/list entries sharing the same lead prefix
    # (e.g. '垛庄镇 (济南市)，...' followed by '垛庄镇 (蒙阴县)，...').
    if (
        len(last_raw) >= 4
        and len(curr_text) >= 4
        and last_raw[:2] == curr_text[:2]
        and re.match(r"^[\u4e00-\u9fff]{2,8}\s*[（(]", curr_text)
        and not CONT_END_PUNCT_RE.search(last_raw)
        and not has_unclosed_delimiter(curr_acc)
    ):
        return False

    # 1. Next line begins with punctuation -> always continuation.
    if LEADING_CONT_PUNCT_RE.match(curr_text):
        return True

    # 2. Unclosed brackets/quotes in current accumulated line -> continuation.
    if has_unclosed_delimiter(curr_acc) or has_unclosed_delimiter(last_raw):
        return True

    # 3. Split numeric or decimal token across wrap (e.g. '196' + '6年', '104+6' + '44', '2.' + '9米').
    if re.search(r"\d\.?$", last_raw) and re.match(r"^\d", curr_text):
        return True

    last_w = cjk_display_width(last_raw)
    acc_w = cjk_display_width(curr_acc)

    # 4. Previous line ends with explicit continuation punctuation (comma, enumeration comma, etc.).
    if CONT_END_PUNCT_RE.search(last_raw):
        return True

    # 5. Colon at end of line: only join if line was near wrap width (otherwise intro colon).
    if last_raw.endswith(("：", ":")):
        return has_hard_wraps and last_w >= wrap_width - 10

    # 6. Previous line does NOT end with sentence-ending punctuation.
    if not TERMINAL_PUNCT_RE.search(last_raw):
        # If we are already mid-paragraph (multi-line accumulation or already wide), short orphan
        # wrapped fragments like '念，以' or '国' MUST continue joining until sentence ends!
        if acc_w > last_w and acc_w >= wrap_width:
            return True
        # Guard against merging short labels / key-value table cells in pasted forms.
        if last_w >= max(42, wrap_width - 18):
            return True
        # Also join if clearly mid-word/mid-phrase inside a hard-wrapped block.
        if has_hard_wraps and last_w >= 34 and re.search(r"[\u4e00-\u9fff]$", last_raw):
            return True
        return False

    # 7. Previous line DOES end with sentence-ending punctuation (。！？).
    # Only join if this section is hard-wrapped AND last_raw filled the right margin.
    if has_hard_wraps and last_w >= wrap_width - 3:
        # Guard: if curr starts like a new Wikipedia/gazetteer entry or explicit heading-like lead, keep separate.
        if re.match(r"^(?:注|附|按|表|图|续表)[：:\d]", curr_text):
            return False
        return True

    return False


def _flush_section(
    section_lines: list[str],
    stats: dict[str, int],
) -> list[tuple[str, str]]:
    """Reflow one section (between Markdown headings) into normalized (block_kind, text) items."""
    classified: list[tuple[str, str]] = []
    for raw in section_lines:
        kind, text = _classify_line(raw)
        if kind == "HEADING_MW":
            stats["mediawiki_headings_converted"] += 1
            kind = "HEADING"
        if kind == "TABLE":
            stats["table_lines_preserved"] += 1
        classified.append((kind, text))

    wrap_width, has_hard_wraps = _estimate_section_wrap_width(classified)

    blocks: list[tuple[str, str]] = []
    curr_kind: str | None = None
    curr_acc: str = ""
    last_raw: str = ""

    def emit() -> None:
        nonlocal curr_kind, curr_acc, last_raw
        if curr_kind is not None and curr_acc:
            blocks.append((curr_kind, curr_acc))
        curr_kind = None
        curr_acc = ""
        last_raw = ""

    for kind, text in classified:
        if kind == "BLANK":
            emit()
            continue

        if kind in {"HEADING", "TABLE", "BLOCKQUOTE", "HR", "TOC_LINE", "STANDALONE"}:
            emit()
            blocks.append((kind, text))
            continue

        if curr_kind is not None and _should_join(
            curr_kind, curr_acc, last_raw, kind, text, wrap_width, has_hard_wraps
        ):
            curr_acc = _join_pair(curr_acc, text)
            last_raw = text
            stats["joined_hard_wraps"] += 1
            continue

        emit()
        curr_kind = kind
        curr_acc = text
        last_raw = text

    emit()
    return blocks


def normalize_markdown_text(raw_text: str) -> tuple[str, dict[str, int]]:
    """Normalize CRLF, ZWSP, MediaWiki headings, hard-wrapped CJK lines, and paragraph spacing."""
    crlf_count = raw_text.count("\r\n")
    cr_count = raw_text.count("\r") - crlf_count
    text = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    zwsp_count = text.count("\u200b")
    text = text.replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    pua_count = len(PUA_RE.findall(text))

    raw_lines = [ln.rstrip(" \t") for ln in text.split("\n")]
    stats: dict[str, int] = {
        "raw_lines": len(raw_lines),
        "normalized_lines": 0,
        "joined_hard_wraps": 0,
        "mediawiki_headings_converted": 0,
        "zwsp_removed": zwsp_count,
        "crlf_normalized": crlf_count + cr_count,
        "pua_char_count": pua_count,
        "table_lines_preserved": 0,
    }

    # Split into fenced-code segments and regular markdown sections (split on headings for per-section width)
    all_blocks: list[tuple[str, str]] = []
    in_fence = False
    fence_marker = ""
    fence_buf: list[str] = []
    section_buf: list[str] = []

    def flush_sec() -> None:
        nonlocal section_buf
        if section_buf:
            all_blocks.extend(_flush_section(section_buf, stats))
            section_buf = []

    for line in raw_lines:
        stripped = line.strip()
        if not in_fence and (stripped.startswith("```") or stripped.startswith("~~~")):
            flush_sec()
            in_fence = True
            fence_marker = stripped[:3]
            fence_buf = [line]
            continue
        if in_fence:
            fence_buf.append(line)
            if stripped.startswith(fence_marker) and len(stripped) >= 3:
                all_blocks.append(("CODE_FENCE", "\n".join(fence_buf)))
                in_fence = False
                fence_marker = ""
                fence_buf = []
            continue

        if MD_HEADING_RE.match(stripped) or MEDIAWIKI_HEADING_RE.match(stripped):
            flush_sec()
            section_buf.append(line)
            flush_sec()
        else:
            section_buf.append(line)

    if in_fence and fence_buf:
        all_blocks.append(("CODE_FENCE", "\n".join(fence_buf)))
    flush_sec()

    # Render blocks with clean Markdown paragraph spacing.
    out_parts: list[str] = []
    compact_pairs = {
        ("TABLE", "TABLE"),
        ("LIST_ITEM", "LIST_ITEM"),
        ("BLOCKQUOTE", "BLOCKQUOTE"),
        ("TOC_LINE", "TOC_LINE"),
    }
    prev_kind: str | None = None
    for kind, content in all_blocks:
        if prev_kind is None:
            out_parts.append(content)
        elif (prev_kind, kind) in compact_pairs:
            out_parts.append("\n" + content)
        else:
            out_parts.append("\n\n" + content)
        prev_kind = kind

    normalized = "".join(out_parts).strip() + "\n"
    stats["normalized_lines"] = len(normalized.splitlines())
    return normalized, stats


def split_normalized_markdown_into_pages(
    normalized_md: str,
    *,
    split_level: int = 3,
    max_page_chars: int = 18000,
) -> tuple[list[tuple[str, str]], list[dict[str, Any]]]:
    """Split a normalized Markdown document into 1-based logical pages and a TOC list.

    Splits at headings up to `split_level` (e.g., ## / ### / #### when present), merging
    empty container headings into the first child page so every page holds substantive text.
    If an individual page still exceeds `max_page_chars`, splits cleanly on paragraph boundaries.
    """
    lines = normalized_md.splitlines()
    heading_indices: list[tuple[int, int, str]] = []
    for idx, line in enumerate(lines):
        m = MD_HEADING_RE.match(line)
        if m:
            lvl = len(m.group(1))
            if 2 <= lvl <= split_level:
                heading_indices.append((idx, lvl, m.group(2).strip()))

    raw_chunks: list[tuple[str, int, str]] = []  # (title, level, body_text)
    if not heading_indices:
        h1_title = ""
        for ln in lines:
            m = MD_HEADING_RE.match(ln)
            if m:
                h1_title = m.group(2).strip()
                break
        raw_chunks.append((h1_title or "正文", 1, normalized_md.strip()))
    else:
        first_idx = heading_indices[0][0]
        preamble = "\n".join(lines[:first_idx]).strip()
        if preamble:
            h1_title = "概览与目录"
            for ln in lines[:first_idx]:
                m = MD_HEADING_RE.match(ln)
                if m and len(m.group(1)) == 1:
                    h1_title = m.group(2).strip()
                    break
            raw_chunks.append((h1_title, 1, preamble))

        for pos, (start_idx, lvl, title) in enumerate(heading_indices):
            end_idx = heading_indices[pos + 1][0] if pos + 1 < len(heading_indices) else len(lines)
            chunk_text = "\n".join(lines[start_idx:end_idx]).strip()
            raw_chunks.append((title, lvl, chunk_text))

    # Merge container-only headings (just heading line with no body) into the following chunk.
    merged_chunks: list[tuple[str, int, str]] = []
    pending_headers: list[tuple[str, int, str]] = []
    for title, lvl, body in raw_chunks:
        non_heading = [ln for ln in body.splitlines() if ln.strip() and not MD_HEADING_RE.match(ln)]
        if not non_heading:
            pending_headers.append((title, lvl, body))
            continue
        if pending_headers:
            prefix = "\n\n".join(h_body for _, _, h_body in pending_headers)
            body = prefix + "\n\n" + body
            pending_headers = []
        merged_chunks.append((title, lvl, body))
    if pending_headers:
        tail = "\n\n".join(h_body for _, _, h_body in pending_headers)
        if merged_chunks:
            t, l, b = merged_chunks[-1]
            merged_chunks[-1] = (t, l, b + "\n\n" + tail)
        else:
            merged_chunks.append((pending_headers[0][0], pending_headers[0][1], tail))

    # Enforce max_page_chars on paragraph boundaries so RAG and anchor search stay snappy.
    pages: list[tuple[str, str]] = []
    toc: list[dict[str, Any]] = []
    for title, lvl, body in merged_chunks:
        start_page = len(pages) + 1
        toc.append({"title": title, "level": lvl, "page": start_page})
        if len(body) <= max_page_chars:
            pages.append((title, body))
            continue
        paras = body.split("\n\n")
        buf: list[str] = []
        buf_len = 0
        part_no = 1
        for para in paras:
            add_len = len(para) + (2 if buf else 0)
            if buf and buf_len + add_len > max_page_chars:
                pages.append((f"{title}（续{part_no}）" if part_no > 1 else title, "\n\n".join(buf)))
                part_no += 1
                buf = [para]
                buf_len = len(para)
            else:
                buf.append(para)
                buf_len += add_len
        if buf:
            pages.append((f"{title}（续{part_no}）" if part_no > 1 else title, "\n\n".join(buf)))

    return pages, toc


def package_markdown_volume(
    *,
    source_id: str,
    book_slug: str,
    input_files: list[Path],
    output_dir: Path,
    split_level: int = 3,
    max_page_chars: int = 18000,
    one_file_per_page: bool = False,
) -> dict[str, Any]:
    """Normalize one or more Markdown files and write a standard parsed/<book_slug>/ directory."""
    if not input_files:
        raise ValueError("input_files must be non-empty")

    hasher = hashlib.sha256()
    total_size = 0
    agg_stats: dict[str, int] = {
        "raw_lines": 0,
        "normalized_lines": 0,
        "joined_hard_wraps": 0,
        "mediawiki_headings_converted": 0,
        "zwsp_removed": 0,
        "crlf_normalized": 0,
        "pua_char_count": 0,
        "table_lines_preserved": 0,
    }

    pages: list[tuple[str, str]] = []
    toc: list[dict[str, Any]] = []

    for fpath in input_files:
        raw_bytes = fpath.read_bytes()
        hasher.update(raw_bytes)
        total_size += len(raw_bytes)
        raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
        norm_text, fstats = normalize_markdown_text(raw_text)
        for k, v in fstats.items():
            agg_stats[k] = agg_stats.get(k, 0) + v

        if one_file_per_page:
            first_h = fpath.stem
            for ln in norm_text.splitlines():
                m = MD_HEADING_RE.match(ln)
                if m:
                    first_h = m.group(2).strip()
                    break
            page_no = len(pages) + 1
            pages.append((first_h, norm_text.strip()))
            toc.append({"title": first_h, "level": 1, "page": page_no})
        else:
            file_pages, file_toc = split_normalized_markdown_into_pages(
                norm_text, split_level=split_level, max_page_chars=max_page_chars
            )
            offset = len(pages)
            pages.extend(file_pages)
            for item in file_toc:
                toc.append({**item, "page": item["page"] + offset})

    page_count = len(pages)
    if page_count == 0:
        raise ValueError(f"No content extracted for {source_id} ({book_slug})")

    source_file_label = (
        input_files[0].name if len(input_files) == 1 else f"{book_slug}.md ({len(input_files)} files)"
    )

    header_lines = [
        f"# {book_slug}",
        "",
        f"- **Job ID**: `{book_slug}`",
        f"- **Source ID**: `{source_id}`",
        f"- **Source File**: `{source_file_label}`",
        f"- **Logical Pages**: `{page_count}` (direct Markdown, no OCR)",
        "- **Engine**: `markdown-direct-v1` (`tier=native`, `ocr_mode=none`)",
        "",
        f"<!-- pages: 1-{page_count} -->",
    ]

    md_sections = ["\n".join(header_lines)]
    content_list: list[dict[str, Any]] = []
    char_count = 0
    non_empty_pages = 0

    for idx, (title, body) in enumerate(pages, 1):
        clean_body = body.strip()
        if clean_body:
            non_empty_pages += 1
            char_count += len(clean_body)
        md_sections.append(f"<!-- page: {idx} -->\n{clean_body}")
        content_list.append({
            "type": "text",
            "page_idx": idx - 1,
            "physical_page": idx,
            "title": title,
            "char_count": len(clean_body),
        })

    full_md = "\n\n".join(md_sections) + "\n"

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "images").mkdir(parents=True, exist_ok=True)
    (output_dir / "full.md").write_text(full_md, encoding="utf-8", newline="\n")
    (output_dir / "toc.json").write_text(
        json.dumps(toc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (output_dir / "content_list.json").write_text(
        json.dumps(content_list, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    metadata: dict[str, Any] = {
        "schema_version": 1,
        "job_id": book_slug,
        "source_id": source_id,
        "book_slug": book_slug,
        "source_file": source_file_label,
        "source_files": [p.name for p in input_files],
        "source_size_bytes": total_size,
        "source_sha256": hasher.hexdigest(),
        "page_count": page_count,
        "parsed_pages": page_count,
        "pages_spec": "all",
        "char_count": char_count,
        "non_empty_pages": non_empty_pages,
        "image_count": 0,
        "cropped_image_count": 0,
        "filtered_noise_images": 0,
        "cover_image": None,
        "toc_count": len(toc),
        "tier": "native",
        "ocr_mode": "none",
        "engine": "markdown-direct-v1",
        "broken_image_links": 0,
        "linebreak_stats": agg_stats,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    (output_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return metadata


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_norm = sub.add_parser("normalize", help="Normalize linebreaks of a single Markdown file")
    p_norm.add_argument("input", type=Path)
    p_norm.add_argument("-o", "--output", type=Path, required=True)

    p_pkg = sub.add_parser("package", help="Normalize and package Markdown file(s) into parsed/<slug>/")
    p_pkg.add_argument("--source-id", required=True)
    p_pkg.add_argument("--book-slug", required=True)
    p_pkg.add_argument("--output-dir", type=Path, required=True)
    p_pkg.add_argument("--split-level", type=int, default=3)
    p_pkg.add_argument("--max-page-chars", type=int, default=18000)
    p_pkg.add_argument("--one-file-per-page", action="store_true")
    p_pkg.add_argument("inputs", nargs="+", type=Path)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "normalize":
        raw = args.input.read_text(encoding="utf-8-sig", errors="replace")
        norm, stats = normalize_markdown_text(raw)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(norm, encoding="utf-8", newline="\n")
        print(json.dumps({"output": str(args.output), "stats": stats}, ensure_ascii=False))
        return 0
    if args.command == "package":
        meta = package_markdown_volume(
            source_id=args.source_id,
            book_slug=args.book_slug,
            input_files=args.inputs,
            output_dir=args.output_dir,
            split_level=args.split_level,
            max_page_chars=args.max_page_chars,
            one_file_per_page=args.one_file_per_page,
        )
        print(
            f"[MD-PACKAGED] {meta['source_id']} {meta['book_slug']}: "
            f"pages={meta['page_count']}, chars={meta['char_count']}, "
            f"joined={meta['linebreak_stats']['joined_hard_wraps']}, "
            f"mw_h={meta['linebreak_stats']['mediawiki_headings_converted']}, "
            f"zwsp={meta['linebreak_stats']['zwsp_removed']}, "
            f"pua={meta['linebreak_stats']['pua_char_count']}"
        )
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
