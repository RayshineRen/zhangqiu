#!/usr/bin/env python3
"""Loopback-only cited RAG Q&A and static preview server for AI 章丘 (pure Python stdlib)."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re
import socket
import sqlite3
import sys
import threading
from typing import Any
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_topic_pack import select_relevant_collations  # noqa: E402
from catalog_specs import BOOK_CATALOG_SPECS, CANONICAL_BOOK_SLUGS  # noqa: E402
from check_repo_boundary import FORBIDDEN_TEXT_PATTERNS  # noqa: E402
from entity_aliases import (  # noqa: E402
    CANONICAL_PLACE_ALIASES,
    ENTITY_IDENTITY_ALIASES,
    TOPIC_CLUSTER_EXPANSIONS,
    expand_topic_terms,
    normalize_place_name,
)
from merge_entry_shards import (  # noqa: E402
    FORBIDDEN_SUBSTRINGS,
    build_collation_index,
    discover_default_collation_jsonl,
    load_full_md_pages,
)
from validate_collation_checklist import DRIVE_ID_RE  # noqa: E402

SERVICE_NAME = "zhangqiu-local-rag"
ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_ASK_BODY_BYTES = 8 * 1024
MAX_EXCERPT_CHARS = 160
MAX_MATCHED_ENTRIES = 8
MAX_PAGE_EVIDENCES = 6
MAX_COLLATION_WARNINGS = 8
ABSTENTION_TEXT = "现有已入库章丘文献中未检索到与该问题直接对应的页级证据，暂不作无依据推断。"

ALLOWED_BOOK_SLUGS = frozenset(CANONICAL_BOOK_SLUGS.values())
SLUG_TO_SOURCE_ID: dict[str, str] = {slug: sid for sid, slug in CANONICAL_BOOK_SLUGS.items()}
DEFAULT_SPEC_TITLES: dict[str, str] = {
    spec["source_id"]: str(spec.get("title") or spec["source_id"]) for spec in BOOK_CATALOG_SPECS
}

# Fallback chronological eras used only when site/data/eras.json is absent.
DEFAULT_ERA_RANGES: dict[str, tuple[int, int]] = {
    "prehistoric": (-6500, -1600),
    "shang-zhou": (-1599, -222),
    "qin-han": (-221, 220),
    "weijin-suitang": (221, 907),
    "song-jin-yuan": (908, 1367),
    "ming": (1368, 1643),
    "qing": (1644, 1911),
    "republic": (1912, 1949),
    "prc-1949-1985": (1950, 1985),
    "contemporary": (1986, 2026),
}

MACRO_TERMS = frozenset({"章丘", "章丘县", "章丘市", "章丘区", "济南", "山东"})
TOWNSHIP_BROAD_TERMS = frozenset(
    {
        "明水", "双山", "枣园", "龙山", "埠村", "圣井", "普集", "绣惠", "相公庄",
        "文祖", "官庄", "高官寨", "白云湖", "宁家埠", "曹范", "刁镇", "黄河镇", "垛庄",
    }
)
FOLKLORE_ONLY_SOURCES = frozenset({"ZQ-S005"})

# Natural-language question intent synonyms (strictly bounded historical/cultural terminology).
QUERY_INTENT_STRICT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "县治": ("县治", "治所", "迁治", "移治"),
    "治所": ("治所", "县治", "迁治", "移治"),
    "迁治": ("迁治", "移治", "县治", "治所", "迁徙"),
    "移治": ("移治", "迁治", "县治", "治所", "迁徙"),
    "迁徙": ("迁徙", "迁治", "移治", "徙治", "迁驻"),
    "故迹": ("故迹", "故里", "故居", "里籍"),
    "故里": ("故里", "故居", "里籍", "故迹"),
    "故居": ("故居", "故里", "里籍", "故迹"),
    "名泉": ("名泉", "泉群"),
    "发掘": ("发掘", "考古发掘"),
    "面积": ("面积", "占地面积", "占面积"),
    "画宅子": ("画宅子", "相宅子"),
    "相宅子": ("相宅子", "画宅子"),
    "开皇十六年": ("开皇十六年", "596年"),
    "开皇十八年": ("开皇十八年", "598年"),
}
DOMAIN_VOCAB_TERMS: frozenset[str] = frozenset(
    {
        "遗址", "墓地", "汉墓", "兵马俑", "黑陶", "蛋壳黑陶",
        "牌匾", "宗祠", "石窟", "壁画", "煤矿", "铁匠", "商帮",
    }
)
QUERY_INTENT_CLUSTER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "县治": ("旧章丘城", "高唐", "建置沿革", "县城"),
    "治所": ("旧章丘城", "高唐", "建置沿革"),
    "迁治": ("旧章丘城", "高唐", "建置沿革"),
    "移治": ("旧章丘城", "高唐", "建置沿革"),
    "迁徙": ("旧章丘城", "高唐", "建置沿革"),
}

STOP_PHRASES: tuple[str, ...] = (
    "是什么意思",
    "是什么关系",
    "有什么关系",
    "是怎么回事",
    "是什么时候",
    "什么时候",
    "是什么原因",
    "怎么起家",
    "一共开了",
    "是不是",
    "一回事",
    "的意思",
    "有哪些",
    "有什么",
    "有多少",
    "多少钱",
    "哪几个",
    "哪一年",
    "多少年",
    "出土过",
    "建成的",
    "是什么",
    "什么是",
    "在哪里",
    "在哪儿",
    "怎么样",
    "为什么",
    "是如何",
    "有多长",
    "有多高",
    "有多大",
    "有没有",
    "意思",
    "各在",
    "哪个",
    "朝代",
    "做过",
    "到底",
    "究竟",
    "听说",
    "据说",
    "旁边",
    "那边",
    "几家",
    "亿元",
    "是在",
    "哪年",
    "何时",
    "几年",
    "怎么",
    "如何",
    "为何",
    "哪里",
    "哪儿",
    "哪些",
    "几个",
    "什么",
    "地方",
    "关系",
    "情况",
    "关于",
    "请问",
    "介绍",
    "一下",
    "告诉",
    "可以",
    "能否",
    "帮我",
    "查询",
    "检索",
    "以及",
    "还是",
    "或者",
    "这个",
    "那个",
    "这些",
    "那些",
    "多少",
    "怎样",
    "时候",
    "资料",
    "历史",
    "记载",
)
STOP_CHARS = frozenset("的了吗呢啊吧呀与和及跟同在从到向被把将对为是有过着之于么啥哪谁几都也还就很最更请问查看里中上下各个每曾")
GENERIC_NOISE_TERMS = frozenset(
    {
        "中国",
        "国家",
        "发展",
        "建设",
        "建成",
        "出土",
        "工作",
        "文化",
        "历史",
        "地区",
        "地方",
        "年代",
        "时期",
        "传统",
        "文献",
        "沿革",
        "历代",
        "古代",
        "近代",
        "现代",
        "当代",
        "兴起",
        "起源",
        "由来",
        "变迁",
        "海拔",
        "高度",
        "长度",
    }
)

_TRAD_TO_SIMP_PAIRS = (
    ("發", "发"), ("積", "积"), ("歷", "历"), ("歴", "历"), ("縣", "县"), ("龍", "龙"),
    ("譚", "谭"), ("遺", "遗"), ("廣", "广"), ("漢", "汉"), ("齊", "齐"), ("魯", "鲁"),
    ("舊", "旧"), ("繡", "绣"), ("鐵", "铁"), ("窯", "窑"), ("鑄", "铸"), ("銅", "铜"),
    ("鐘", "钟"), ("衛", "卫"), ("國", "国"), ("鄉", "乡"), ("鎮", "镇"), ("區", "区"),
    ("莊", "庄"), ("臺", "台"), ("廟", "庙"), ("橋", "桥"), ("關", "关"), ("嶺", "岭"),
    ("劉", "刘"), ("張", "张"), ("趙", "赵"), ("孫", "孙"), ("陳", "陈"), ("陽", "阳"),
    ("陰", "阴"), ("華", "华"), ("東", "东"), ("濟", "济"), ("萊", "莱"), ("蕪", "芜"),
    ("鄒", "邹"), ("佔", "占"), ("畝", "亩"), ("層", "层"), ("牆", "墙"), ("獸", "兽"),
    ("處", "处"), ("號", "号"), ("萬", "万"), ("餘", "余"), ("學", "学"), ("報", "报"),
    ("圖", "图"), ("錄", "录"), ("誌", "志"), ("門", "门"), ("開", "开"), ("閉", "闭"),
    ("間", "间"), ("時", "时"), ("實", "实"), ("體", "体"), ("點", "点"), ("數", "数"),
    ("變", "变"), ("遷", "迁"), ("築", "筑"), ("蹟", "迹"), ("跡", "迹"), ("據", "据"),
    ("墳", "坟"), ("營", "营"), ("寫", "写"), ("畫", "画"), ("歲", "岁"), ("義", "义"),
    ("禮", "礼"), ("樂", "乐"), ("麵", "面"), ("經", "经"), ("紀", "纪"), ("傳", "传"),
)
_TRAD_TO_SIMP_TABLE = str.maketrans({t: s for t, s in _TRAD_TO_SIMP_PAIRS})
_THOUSAND_SEP_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_ORDINAL_PREFIX_RE = re.compile(r"第[一二三四五六七八九十百千万两\d]+[次批期代届卷章回年座处层]?")
_DETAILS_BLOCK_RE = re.compile(r"<details\b[^>]*>.*?</details>", re.IGNORECASE | re.DOTALL)
_TOC_HEADING_RE = re.compile(r"(?:^|\n)\s*#+\s*目\s*录\b|^\s*目\s*录\s*(?:$|\n)")
_TOC_DOT_ROW_RE = re.compile(r"[….·\.]{3,}\s*[（(]?\d+[）)]?")

_STOP_PHRASES_RE = re.compile("|".join(re.escape(p) for p in sorted(STOP_PHRASES, key=len, reverse=True)))
_PUNCT_RE = re.compile(r"[^\u3400-\u4dbf\u4e00-\u9fffA-Za-z0-9]+")
_CJK_OR_ASCII_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+|[A-Za-z0-9]+")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_SYNTAX_RE = re.compile(r"[#*_`~>|]+")
_WHITESPACE_RE = re.compile(r"\s+")
_FORBIDDEN_SUBSTR_RE = re.compile("|".join(re.escape(s) for s in FORBIDDEN_SUBSTRINGS), re.IGNORECASE)
_SENTENCE_BREAK_CHARS = frozenset("。！？；!?;")
_CLAUSE_BREAK_CHARS = frozenset("。！？；，、,!?;:： ")


def fold_for_matching(text: str) -> str:
    """Fold thousand-separator commas and historical Traditional Chinese chars for matching."""
    if not text:
        return ""
    return _THOUSAND_SEP_RE.sub("", text).translate(_TRAD_TO_SIMP_TABLE)


def _is_toc_page(raw_page: str, clean_text: str) -> bool:
    if _TOC_HEADING_RE.search(raw_page):
        return True
    if len(_TOC_DOT_ROW_RE.findall(raw_page)) >= 4:
        return True
    if clean_text.startswith("目录 ") and len(re.findall(r"[（(]\d+[）)]", clean_text)) >= 5:
        return True
    return False


@dataclass(frozen=True)
class PageRecord:
    doc_id: int
    source_id: str
    physical_page: int
    clean_text: str
    folded_text: str = ""
    is_toc: bool = False


@dataclass(frozen=True)
class QueryPlan:
    question: str
    primary_terms: list[str]
    alias_terms: list[str]
    cluster_terms: list[str]
    macro_terms: list[str]
    expanded_terms: list[str]
    focal_groups: list[set[str]]
    has_recognized_domain_term: bool
    recognized_group_indices: frozenset[int] = frozenset()


def validate_loopback_host(host: str) -> str:
    """Enforce loopback-only binding; raise ValueError for any non-loopback host."""
    cleaned = (host or "").strip().lower()
    if cleaned not in ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing to bind non-loopback host {host!r}; allowed hosts are {sorted(ALLOWED_LOOPBACK_HOSTS)}"
        )
    return cleaned


def sanitize_page_text(raw_text: str) -> str:
    """Strip <details> VLM captions, markdown image refs, HTML tags, forbidden markers, and collapse whitespace."""
    if not raw_text:
        return ""
    text = _DETAILS_BLOCK_RE.sub(" ", raw_text)
    text = _MD_IMAGE_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _HTML_COMMENT_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    for _label, pattern in FORBIDDEN_TEXT_PATTERNS:
        text = pattern.sub(" ", text)
    text = _FORBIDDEN_SUBSTR_RE.sub(" ", text)

    def _scrub_drive_id(match: re.Match[str]) -> str:
        tok = match.group(0)
        return tok if tok in ALLOWED_BOOK_SLUGS else " "

    text = DRIVE_ID_RE.sub(_scrub_drive_id, text)
    text = _MD_SYNTAX_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def tokenize_cjk_bigrams(text: str) -> list[str]:
    """Tokenize folded mixed Chinese/ASCII text into CJK bigrams and lowercase ASCII words."""
    folded = fold_for_matching(text)
    tokens: list[str] = []
    for match in _CJK_OR_ASCII_RE.finditer(folded):
        span = match.group(0)
        if span[0] < "\u0080":
            if len(span) >= 2:
                tokens.append(span.lower())
        else:
            n = len(span)
            if n == 1:
                tokens.append(span)
            else:
                tokens.extend(span[i : i + 2] for i in range(n - 1))
    return tokens


def _term_to_fts_phrase(term: str) -> str | None:
    toks = tokenize_cjk_bigrams(term)
    if not toks:
        return None
    safe = [t.replace('"', "") for t in toks if t]
    if not safe:
        return None
    return '"' + " ".join(safe) + '"'


def _collect_known_lexicon() -> tuple[list[str], set[str]]:
    """Build longest-first known place/entity/cluster lexicon from entity_aliases."""
    terms: set[str] = set(DOMAIN_VOCAB_TERMS)
    for head, variants in CANONICAL_PLACE_ALIASES.items():
        if len(head) >= 2:
            terms.add(head)
        for v in variants:
            if len(v) >= 2:
                terms.add(v)
    for head, variants in ENTITY_IDENTITY_ALIASES.items():
        if len(head) >= 2:
            terms.add(head)
        for v in variants:
            if len(v) >= 2:
                terms.add(v)
    for head, assocs in TOPIC_CLUSTER_EXPANSIONS.items():
        if len(head) >= 2:
            terms.add(head)
        for a in assocs:
            if len(a) >= 2:
                terms.add(a)
    for head, syns in QUERY_INTENT_STRICT_SYNONYMS.items():
        if len(head) >= 2:
            terms.add(head)
        for s in syns:
            if len(s) >= 2:
                terms.add(s)
    ordered = sorted(terms, key=lambda s: (-len(s), s))
    return ordered, terms


def _strip_macro_edges(chunk: str) -> str:
    cur = chunk
    changed = True
    while changed and len(cur) > 2:
        changed = False
        for macro in sorted(MACRO_TERMS, key=len, reverse=True):
            if cur.startswith(macro) and len(cur) - len(macro) >= 2:
                cur = cur[len(macro) :]
                changed = True
            elif cur.endswith(macro) and len(cur) - len(macro) >= 2:
                cur = cur[: -len(macro)]
                changed = True
    return cur


def _extract_cjk_keywords_from_span(
    span: str,
    known_in_span: list[str],
    known_lexicon: set[str] | None = None,
) -> list[str]:
    """Extract clean 2-4 char CJK keywords from a stop-word-stripped Chinese span."""
    span = _strip_macro_edges(span)
    if len(span) < 2 or span in MACRO_TERMS:
        return []
    out: list[str] = []
    seen: set[str] = set()
    lex = known_lexicon or set()

    def _add(tok: str) -> None:
        if 2 <= len(tok) <= 4 and tok not in MACRO_TERMS and tok not in seen:
            seen.add(tok)
            out.append(tok)

    # Always subtract recognized entities first (even on 3-4 char spans, e.g., 叫净明泉 -> skip 叫)
    # and strip ordinal prefixes (e.g., 第二次发掘面积 -> 发掘面积).
    residual = span
    for ent in sorted(known_in_span, key=len, reverse=True):
        if ent in residual:
            residual = residual.replace(ent, " ")
    residual = _ORDINAL_PREFIX_RE.sub(" ", residual)

    for piece in residual.split():
        piece = _strip_macro_edges(piece)
        n = len(piece)
        if n < 2 or piece in MACRO_TERMS:
            continue
        if n <= 4:
            if n == 4 and piece not in known_in_span and (piece[:2] in lex or piece[2:] in lex):
                _add(piece[:2])
                _add(piece[2:])
            else:
                _add(piece)
        else:
            # Segment longer unrecognized CJK spans into non-overlapping 2-char chunks (no overlapping tail duplicate).
            for i in range(0, n - 1, 2):
                _add(piece[i : i + 2])
    return out


def analyze_query(question: str) -> QueryPlan:
    """Expand query terms via entity_aliases and extract natural-language CJK 2-4 char keywords."""
    q = fold_for_matching(question.strip())
    known_ordered, known_set = _collect_known_lexicon()

    primary_terms: list[str] = []
    alias_terms: list[str] = []
    cluster_terms: list[str] = []
    macro_terms: list[str] = []
    focal_groups: list[set[str]] = []
    recognized_group_indices: set[int] = set()
    has_recognized = False

    def _append_unique(target: list[str], value: str) -> None:
        v = value.strip()
        if v and v not in target:
            target.append(v)

    # 1. Direct entity_aliases expansion on the question.
    direct_all = expand_topic_terms(q, include_thematic_cluster=True)
    direct_strict = expand_topic_terms(q, include_thematic_cluster=False)
    for t in direct_strict:
        if t == q:
            continue
        if t in MACRO_TERMS:
            _append_unique(macro_terms, t)
        else:
            _append_unique(alias_terms, t)
            has_recognized = True
    for t in direct_all:
        if t == q or t in direct_strict or t in MACRO_TERMS:
            continue
        _append_unique(cluster_terms, t)
        has_recognized = True

    # 2. Scan recognized places/entities/clusters embedded inside natural-language question.
    recognized_hits: list[str] = []
    for term in known_ordered:
        if term not in q:
            continue
        if term in MACRO_TERMS:
            _append_unique(macro_terms, term)
            continue
        if any(term in longer and len(longer) > len(term) for longer in recognized_hits):
            continue
        recognized_hits.append(term)
        has_recognized = True

    for hit in recognized_hits:
        group: set[str] = set()
        strict = expand_topic_terms(hit, include_thematic_cluster=False)
        broad = expand_topic_terms(hit, include_thematic_cluster=True)
        canon = normalize_place_name(hit)
        for t in (hit, canon):
            if t and t not in MACRO_TERMS:
                _append_unique(primary_terms, t)
                group.add(t)
        for t in strict:
            if t and t not in MACRO_TERMS:
                if t not in primary_terms:
                    _append_unique(alias_terms, t)
                group.add(t)
        for t in broad:
            if t and t not in MACRO_TERMS and t not in primary_terms and t not in alias_terms:
                _append_unique(cluster_terms, t)
        if hit in QUERY_INTENT_STRICT_SYNONYMS:
            for syn in QUERY_INTENT_STRICT_SYNONYMS[hit]:
                if syn not in primary_terms:
                    _append_unique(alias_terms, syn)
                group.add(syn)
            for cl in QUERY_INTENT_CLUSTER_SYNONYMS.get(hit, ()):
                if cl not in primary_terms and cl not in alias_terms:
                    _append_unique(cluster_terms, cl)
        if group:
            recognized_group_indices.add(len(focal_groups))
            focal_groups.append(group)

    # 3. Extract natural-language 2-4 char CJK keywords & ASCII tokens after stripping stop words.
    stripped = _STOP_PHRASES_RE.sub(" ", q)
    stripped = _PUNCT_RE.sub(" ", stripped)
    segments: list[str] = []
    for raw_seg in stripped.split():
        buf: list[str] = []
        for ch in raw_seg:
            if ch in STOP_CHARS:
                if buf:
                    segments.append("".join(buf))
                    buf = []
            else:
                buf.append(ch)
        if buf:
            segments.append("".join(buf))

    for seg in segments:
        for match in _CJK_OR_ASCII_RE.finditer(seg):
            token = match.group(0)
            if token[0] < "\u0080":
                if len(token) >= 2:
                    _append_unique(primary_terms, token)
                    focal_groups.append({token, token.lower()})
                continue
            if token in MACRO_TERMS:
                _append_unique(macro_terms, token)
                continue
            extracted = _extract_cjk_keywords_from_span(token, recognized_hits, known_set)
            for kw in extracted:
                if kw in primary_terms or kw in alias_terms:
                    continue
                _append_unique(primary_terms, kw)
                kw_group = {kw}
                is_rec_kw = False
                if kw in QUERY_INTENT_STRICT_SYNONYMS:
                    has_recognized = True
                    is_rec_kw = True
                    for syn in QUERY_INTENT_STRICT_SYNONYMS[kw]:
                        if syn not in primary_terms:
                            _append_unique(alias_terms, syn)
                        kw_group.add(syn)
                    for cl in QUERY_INTENT_CLUSTER_SYNONYMS.get(kw, ()):
                        if cl not in primary_terms and cl not in alias_terms:
                            _append_unique(cluster_terms, cl)
                else:
                    kw_strict = expand_topic_terms(kw, include_thematic_cluster=False)
                    kw_broad = expand_topic_terms(kw, include_thematic_cluster=True)
                    if len(kw_strict) > 1 or len(kw_broad) > 1 or kw in known_set:
                        has_recognized = True
                        is_rec_kw = True
                    for t in kw_strict:
                        if t != kw and t not in MACRO_TERMS:
                            _append_unique(alias_terms, t)
                            kw_group.add(t)
                    for t in kw_broad:
                        if t != kw and t not in MACRO_TERMS and t not in primary_terms and t not in alias_terms:
                            _append_unique(cluster_terms, t)
                if is_rec_kw:
                    recognized_group_indices.add(len(focal_groups))
                focal_groups.append(kw_group)

    # 4. If user ONLY queried a macro term (e.g., "章丘"), promote macro_terms into primary_terms.
    if not primary_terms and macro_terms:
        for m in macro_terms:
            _append_unique(primary_terms, m)
            for v in expand_topic_terms(m, include_thematic_cluster=False):
                if v not in primary_terms:
                    _append_unique(alias_terms, v)
        recognized_group_indices.add(len(focal_groups))
        focal_groups.append(set(primary_terms) | set(alias_terms))
        has_recognized = True

    primary_set = set(primary_terms)
    alias_terms = [t for t in alias_terms if t not in primary_set]
    strict_set = primary_set | set(alias_terms)
    cluster_terms = [t for t in cluster_terms if t not in strict_set]

    expanded_terms: list[str] = []
    for bucket in (primary_terms, alias_terms, cluster_terms, macro_terms):
        for term in bucket:
            if term not in expanded_terms:
                expanded_terms.append(term)
            if len(expanded_terms) >= 32:
                break
        if len(expanded_terms) >= 32:
            break

    return QueryPlan(
        question=question.strip(),
        primary_terms=primary_terms,
        alias_terms=alias_terms,
        cluster_terms=cluster_terms,
        macro_terms=macro_terms,
        expanded_terms=expanded_terms,
        focal_groups=focal_groups,
        has_recognized_domain_term=has_recognized,
        recognized_group_indices=frozenset(recognized_group_indices),
    )


def build_bounded_excerpt(clean_text: str, highlight_terms: list[str], max_chars: int = MAX_EXCERPT_CHARS) -> str:
    """Extract a concise, <= max_chars excerpt centered around the best matched term."""
    if not clean_text:
        return ""
    if len(clean_text) <= max_chars:
        return clean_text

    lower_text = clean_text.lower()
    trad_folded = clean_text.translate(_TRAD_TO_SIMP_TABLE)
    hit_pos = -1
    hit_len = 0
    for term in highlight_terms:
        if not term:
            continue
        pos = clean_text.find(term)
        if pos == -1:
            folded_term = fold_for_matching(term)
            pos = trad_folded.find(folded_term)
        if pos == -1 and term.isascii():
            pos = lower_text.find(term.lower())
        if pos == -1 and term.isdigit() and len(term) >= 4:
            # Match thousand-separated numbers like 15,208 for query 15208.
            pat = ",".join(term[max(0, i - 3) : i] for i in range(len(term) % 3 or 3, len(term) + 1, 3))
            pos = clean_text.find(pat)
            if pos != -1:
                hit_pos = pos
                hit_len = len(pat)
                break
        if pos != -1:
            hit_pos = pos
            hit_len = len(term)
            break

    if hit_pos == -1:
        hit_pos = 0

    budget = max_chars - 2
    pre = min(44, budget // 3)
    start = max(0, hit_pos - pre)
    if start > 0:
        for idx in range(start, min(hit_pos, start + 18)):
            if clean_text[idx] in _SENTENCE_BREAK_CHARS:
                start = idx + 1
                break

    end = min(len(clean_text), start + budget)
    if end < len(clean_text) and end - hit_pos > hit_len + 12:
        for idx in range(end, max(hit_pos + hit_len, end - 20), -1):
            if clean_text[idx - 1] in _CLAUSE_BREAK_CHARS:
                end = idx
                break

    snippet = clean_text[start:end].strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(clean_text) else ""
    combined = f"{prefix}{snippet}{suffix}"
    if len(combined) > max_chars:
        allowed = max_chars - len(prefix) - 1
        combined = f"{prefix}{snippet[: max(1, allowed)].rstrip()}…"
    return combined[:max_chars]


def excluded_pages(source: dict) -> set[int]:
    pages = source.get("excluded_from_knowledge_pages", [])
    if not isinstance(pages, list) or any(type(p) is not int or p < 1 for p in pages):
        raise ValueError("excluded_from_knowledge_pages must contain positive physical page numbers")
    return set(pages)


class PageSearchIndex:
    """In-memory SQLite FTS5 page index with automatic pure-Python Okapi BM25 fallback."""

    def __init__(self, *, use_fts: bool = True) -> None:
        self.pages: list[PageRecord] = []
        self.indexed_book_ids: set[str] = set()
        self.backend: str = "bm25_fallback"
        self._conn: sqlite3.Connection | None = None
        self._db_lock = threading.Lock()
        self._postings: dict[str, list[tuple[int, int]]] = {}
        self._doc_lengths: list[int] = []
        self._avgdl: float = 0.0
        self._doc_freq: Counter[str] = Counter()

        if use_fts:
            conn = None
            try:
                conn = sqlite3.connect(":memory:", check_same_thread=False)
                conn.execute("CREATE VIRTUAL TABLE pages_fts USING fts5(tokens, tokenize='unicode61')")
                self._conn = conn
                self.backend = "sqlite_fts5"
            except sqlite3.OperationalError:
                if conn is not None:
                    conn.close()

    def close(self) -> None:
        with self._db_lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def build_from_parsed_root(
        self,
        parsed_root: Path | None,
        *,
        excluded_pages_by_source: dict[str, set[int]],
        page_counts: dict[str, int],
    ) -> None:
        if parsed_root is None or not parsed_root.is_dir():
            return
        fts_rows: list[tuple[int, str]] = []
        seen_sources: set[str] = set()

        for book_dir in sorted(p for p in parsed_root.iterdir() if p.is_dir()):
            md_path = book_dir / "full.md"
            if not md_path.is_file():
                continue
            source_id, extra_excluded = self._resolve_book_meta(book_dir)
            if not source_id:
                continue
            if source_id in seen_sources:
                raise ValueError(f"Multiple parsed directories for {source_id}")
            seen_sources.add(source_id)
            excluded_pages = excluded_pages_by_source.setdefault(source_id, set())
            excluded_pages.update(extra_excluded)
            raw_pages = load_full_md_pages(md_path)
            book_added = False

            for page_no in sorted(raw_pages):
                if page_no < 1 or page_no in excluded_pages or page_no > page_counts.get(source_id, page_no):
                    continue
                raw_page = raw_pages[page_no]
                cleaned = sanitize_page_text(raw_page)
                if len(cleaned) < 6:
                    continue
                folded = fold_for_matching(cleaned)
                tokens = tokenize_cjk_bigrams(folded)
                if not tokens:
                    continue
                doc_id = len(self.pages) + 1
                self.pages.append(
                    PageRecord(
                        doc_id=doc_id,
                        source_id=source_id,
                        physical_page=page_no,
                        clean_text=cleaned,
                        folded_text=folded,
                        is_toc=_is_toc_page(raw_page, cleaned),
                    )
                )
                book_added = True

                # Track token frequencies for IDF confidence & fallback BM25.
                counts = Counter(tokens)
                self._doc_freq.update(counts.keys())
                if self._conn is not None:
                    fts_rows.append((doc_id, " ".join(tokens)))
                else:
                    self._doc_lengths.append(len(tokens))
                    for tok, tf in counts.items():
                        self._postings.setdefault(tok, []).append((doc_id, tf))

            if book_added:
                self.indexed_book_ids.add(source_id)

        if self._conn is not None and fts_rows:
            with self._db_lock:
                self._conn.executemany(
                    "INSERT INTO pages_fts(rowid, tokens) VALUES (?, ?)",
                    fts_rows,
                )
        elif self._doc_lengths:
            self._avgdl = sum(self._doc_lengths) / len(self._doc_lengths)

    @staticmethod
    def _resolve_book_meta(book_dir: Path) -> tuple[str | None, set[int]]:
        meta_path = book_dir / "metadata.json"
        source_id = SLUG_TO_SOURCE_ID.get(book_dir.name)
        extra_excluded: set[int] = set()
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                raise ValueError(f"{book_dir.name}: invalid page metadata")
            meta_sid = meta.get("source_id")
            if isinstance(meta_sid, str) and meta_sid.strip():
                if source_id and source_id != meta_sid.strip():
                    raise ValueError(f"{book_dir.name}: inconsistent metadata source_id")
                source_id = meta_sid.strip()
            extra_excluded = excluded_pages(meta)
        return source_id, extra_excluded

    def _term_idf(self, term: str) -> float:
        n_docs = max(len(self.pages), 1)
        toks = tokenize_cjk_bigrams(term)
        if not toks:
            return 0.0
        min_df = min(self._doc_freq.get(t, 0) for t in toks)
        return math.log(1.0 + (n_docs - min_df + 0.5) / (min_df + 0.5))

    def search(
        self,
        plan: QueryPlan,
        *,
        place_variants: set[str] | None = None,
        limit: int = MAX_PAGE_EVIDENCES,
        cited_pages: set[tuple[str, int]] | None = None,
        exclude_sources: set[str] | None = None,
    ) -> list[tuple[PageRecord, float, list[str]]]:
        """Return high-confidence ranked (PageRecord, positive_score, matched_terms) hits."""
        if not self.pages:
            return []
        strict_terms = [t for t in (plan.primary_terms + plan.alias_terms) if len(t) >= 2]
        if not strict_terms:
            return []
        cluster_terms = [t for t in plan.cluster_terms if len(t) >= 2]
        search_terms = strict_terms[:16] + cluster_terms[:8]

        raw_candidates: list[tuple[int, float]]
        if cited_pages is not None:
            raw_candidates = [(p.doc_id, 0.0) for p in self.pages if (p.source_id, p.physical_page) in cited_pages]
        elif self._conn is not None:
            raw_candidates = self._search_fts5(search_terms, limit=max(80, limit * 16))
            if len(plan.focal_groups) >= 2:
                seen_ids = {doc_id for doc_id, _ in raw_candidates}
                for grp in plan.focal_groups:
                    grp_terms = [t for t in grp if len(t) >= 2 and t not in GENERIC_NOISE_TERMS][:4]
                    if not grp_terms:
                        continue
                    for doc_id, sc in self._search_fts5(grp_terms, limit=12):
                        if doc_id not in seen_ids:
                            seen_ids.add(doc_id)
                            raw_candidates.append((doc_id, sc))
        else:
            raw_candidates = self._search_bm25_fallback(search_terms, limit=max(80, limit * 16))
            if len(plan.focal_groups) >= 2:
                seen_ids = {doc_id for doc_id, _ in raw_candidates}
                for grp in plan.focal_groups:
                    grp_terms = [t for t in grp if len(t) >= 2 and t not in GENERIC_NOISE_TERMS][:4]
                    if not grp_terms:
                        continue
                    for doc_id, sc in self._search_bm25_fallback(grp_terms, limit=12):
                        if doc_id not in seen_ids:
                            seen_ids.add(doc_id)
                            raw_candidates.append((doc_id, sc))

        if not raw_candidates:
            return []

        n_docs = len(self.pages)
        non_generic_primaries = [t for t in plan.primary_terms if len(t) >= 2 and t not in GENERIC_NOISE_TERMS]
        if not non_generic_primaries:
            non_generic_primaries = [t for t in plan.primary_terms if len(t) >= 2]

        scored_hits: list[tuple[float, PageRecord, list[str]]] = []
        for doc_id, base_bm25 in raw_candidates:
            page = self.pages[doc_id - 1]
            if exclude_sources and page.source_id in exclude_sources:
                continue
            text = page.folded_text or fold_for_matching(page.clean_text)
            text_lower = text.lower()

            def _contains(term: str) -> bool:
                ft = fold_for_matching(term)
                if ft in text:
                    return True
                return ft.isascii() and ft.lower() in text_lower

            matched_primary = [t for t in plan.primary_terms if len(t) >= 2 and _contains(t)]
            matched_alias = [t for t in plan.alias_terms if len(t) >= 2 and _contains(t)]
            matched_cluster = [t for t in cluster_terms if _contains(t)]
            strict_hits = matched_primary + [t for t in matched_alias if t not in matched_primary]
            if not strict_hits:
                continue

            if place_variants and not any(_contains(pv) for pv in place_variants):
                continue

            groups_hit = sum(1 for grp in plan.focal_groups if any(_contains(t) for t in grp))
            if not plan.has_recognized_domain_term:
                non_generic_hits = [t for t in matched_primary if t in non_generic_primaries]
                if not non_generic_hits:
                    continue
                total_needed = len(non_generic_primaries)
                coverage = len(non_generic_hits) / max(total_needed, 1)
                best_hit_len = max(len(t) for t in non_generic_hits)
                best_idf = max(self._term_idf(t) for t in non_generic_hits)
                if total_needed >= 2 and len(non_generic_hits) < 2:
                    min_idf = 4.0 if n_docs >= 100 else 0.5
                    if best_hit_len < 4 or best_idf < min_idf or coverage < 0.4:
                        continue
                elif coverage < 0.5 and best_hit_len < 4:
                    continue

            specific_primary_hits = [t for t in matched_primary if t not in GENERIC_NOISE_TERMS]
            generic_primary_hits = [t for t in matched_primary if t in GENERIC_NOISE_TERMS]
            if not specific_primary_hits and not matched_alias:
                continue

            score = (
                max(0.0, base_bm25)
                + len(specific_primary_hits) * 4.5
                + len(generic_primary_hits) * 1.0
                + len(matched_alias) * 3.2
                + min(len(matched_cluster), 4) * 1.2
                + groups_hit * 5.0
            )
            if place_variants and any(_contains(pv) for pv in place_variants):
                score += 6.0
            if page.is_toc:
                score *= 0.25

            highlight_order = specific_primary_hits + matched_alias + matched_cluster + generic_primary_hits
            scored_hits.append((score, page, highlight_order))

        if any(not p.is_toc for _, p, _ in scored_hits):
            scored_hits = [item for item in scored_hits if not item[1].is_toc]

        scored_hits.sort(key=lambda tup: (-tup[0], tup[1].source_id, tup[1].physical_page))

        # Diversify across focal groups (round-robin quota) and sources.
        unique_books = {p.source_id for _, p, _ in scored_hits}
        per_book_cap = 2 if len(unique_books) >= 3 else limit
        per_book_counts: Counter[str] = Counter()
        results: list[tuple[PageRecord, float, list[str]]] = []
        selected_doc_ids: set[int] = set()

        def _try_add(score: float, page: PageRecord, highlights: list[str]) -> bool:
            if page.doc_id in selected_doc_ids or per_book_counts[page.source_id] >= per_book_cap:
                return False
            selected_doc_ids.add(page.doc_id)
            per_book_counts[page.source_id] += 1
            results.append((page, score, highlights))
            return True

        specific_groups = [g for g in plan.focal_groups if g - GENERIC_NOISE_TERMS]
        if len(specific_groups) >= 2 and len(scored_hits) > 1:
            # First ensure every uncovered focal group gets at least one strong page if available.
            for grp in specific_groups:
                if len(results) >= limit:
                    break
                folded_grp = [fold_for_matching(t).lower() for t in grp]
                for score, page, highlights in scored_hits:
                    ft = (page.folded_text or fold_for_matching(page.clean_text)).lower()
                    if any(t in ft for t in folded_grp):
                        if _try_add(score, page, highlights):
                            break

        for score, page, highlights in scored_hits:
            if len(results) >= limit:
                break
            _try_add(score, page, highlights)
        return results

    def _search_fts5(self, terms: list[str], *, limit: int) -> list[tuple[int, float]]:
        phrases: list[str] = []
        seen: set[str] = set()
        for term in terms:
            phrase = _term_to_fts_phrase(term)
            if phrase and phrase not in seen:
                seen.add(phrase)
                phrases.append(phrase)
        if not phrases:
            return []
        match_expr = " OR ".join(phrases)
        with self._db_lock:
            if self._conn is None:
                return []
            try:
                cur = self._conn.execute(
                    "SELECT rowid, bm25(pages_fts) FROM pages_fts "
                    "WHERE pages_fts MATCH ? ORDER BY bm25(pages_fts) LIMIT ?",
                    (match_expr, limit),
                )
                rows = cur.fetchall()
            except sqlite3.OperationalError:
                return []
        return [(int(rowid), max(0.01, -float(raw_bm25))) for rowid, raw_bm25 in rows]

    def _search_bm25_fallback(self, terms: list[str], *, limit: int) -> list[tuple[int, float]]:
        n_docs = len(self.pages)
        if n_docs == 0:
            return []
        k1 = 1.5
        b = 0.75
        avgdl = self._avgdl or 1.0
        scores: dict[int, float] = {}

        for term in terms:
            folded_term = fold_for_matching(term)
            toks = tokenize_cjk_bigrams(folded_term)
            if not toks:
                continue
            posting_maps: list[dict[int, int]] = []
            missing = False
            for tok in toks:
                plist = self._postings.get(tok)
                if not plist:
                    missing = True
                    break
                posting_maps.append(dict(plist))
            if missing or not posting_maps:
                continue
            common_docs = set(posting_maps[0].keys())
            for pmap in posting_maps[1:]:
                common_docs &= pmap.keys()
            if not common_docs:
                continue

            matched_docs: list[tuple[int, int]] = []
            term_lower = folded_term.lower()
            is_ascii = folded_term.isascii()
            for doc_id in common_docs:
                txt = self.pages[doc_id - 1].folded_text or fold_for_matching(self.pages[doc_id - 1].clean_text)
                if folded_term in txt or (is_ascii and term_lower in txt.lower()):
                    tf = min(pmap[doc_id] for pmap in posting_maps)
                    matched_docs.append((doc_id, tf))
            if not matched_docs:
                continue

            df = len(matched_docs)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            for doc_id, tf in matched_docs:
                dl = self._doc_lengths[doc_id - 1]
                denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
                bm25 = idf * ((tf * (k1 + 1.0)) / max(denom, 1e-6))
                scores[doc_id] = scores.get(doc_id, 0.0) + max(0.01, bm25)

        ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
        return ranked[:limit]


class LocalRagEngine:
    """In-memory cited RAG engine over entries, parsed pages, eras, and collation guardrails."""

    def __init__(
        self,
        *,
        site_dir: Path,
        parsed_root: Path | None = None,
        collation_path: Path | None = None,
        entries_path: Path | None = None,
        catalog_path: Path | None = None,
        eras_path: Path | None = None,
        use_fts: bool = True,
    ) -> None:
        self.site_dir = site_dir.resolve()
        self.parsed_root = parsed_root.resolve() if parsed_root is not None else None
        self.collation_path = collation_path.resolve() if collation_path is not None else None
        self._catalog_arg = catalog_path.resolve() if catalog_path is not None else None
        self._entries_arg = entries_path.resolve() if entries_path is not None else None
        self._eras_arg = eras_path.resolve() if eras_path is not None else None
        self._use_fts = use_fts
        self._lock = threading.RLock()

        self.catalog: dict[str, Any] = {"sources": []}
        self.source_titles: dict[str, str] = dict(DEFAULT_SPEC_TITLES)
        self.excluded_pages_by_source: dict[str, set[int]] = {}
        self.page_counts: dict[str, int] = {}
        self.entries: list[dict[str, Any]] = []
        self.eras: dict[str, tuple[int, int]] = {}
        self.collation_index: dict[str, Any] = {"items": [], "by_page": {}}
        self.page_index = PageSearchIndex(use_fts=use_fts)

        self._meta_sig: tuple[Any, ...] = ()
        self._parsed_sig: tuple[Any, ...] = ()
        self._reload_locked(force=True)

    @staticmethod
    def _file_sig(path: Path | None) -> tuple[str, int, int] | None:
        if path is None:
            return None
        try:
            st = path.stat()
            return (str(path), st.st_mtime_ns, st.st_size)
        except OSError:
            return (str(path), -1, -1)

    def _compute_meta_signature(self) -> tuple[Any, ...]:
        cat_paths = (
            (self._catalog_arg,)
            if self._catalog_arg is not None
            else (self.site_dir / "data" / "catalog.local.json", self.site_dir / "data" / "catalog.json")
        )
        ent_paths = (
            (self._entries_arg,)
            if self._entries_arg is not None
            else (self.site_dir / "data" / "entries.local.json", self.site_dir / "data" / "entries.json")
        )
        era_path = self._eras_arg if self._eras_arg is not None else (self.site_dir / "data" / "eras.json")
        return (
            tuple(self._file_sig(p) for p in cat_paths),
            tuple(self._file_sig(p) for p in ent_paths),
            self._file_sig(era_path),
            self._file_sig(self.collation_path),
        )

    def _compute_parsed_signature(self) -> tuple[Any, ...]:
        if self.parsed_root is None or not self.parsed_root.is_dir():
            return ()
        items: list[tuple[str, int, int]] = []
        try:
            for sub in sorted(self.parsed_root.iterdir(), key=lambda p: p.name):
                if not sub.is_dir() or sub.name not in ALLOWED_BOOK_SLUGS:
                    continue
                md_file = sub / "full.md"
                try:
                    st = md_file.stat()
                    items.append((sub.name, st.st_mtime_ns, st.st_size))
                except OSError:
                    continue
        except OSError:
            return ()
        return tuple(items)

    def _reload_locked(self, *, force: bool = False) -> bool:
        new_meta_sig = self._compute_meta_signature()
        new_parsed_sig = self._compute_parsed_signature()
        reloaded = False
        meta_changed = force or new_meta_sig != self._meta_sig
        prev_excluded = {k: set(v) for k, v in self.excluded_pages_by_source.items()}
        prev_page_counts = dict(self.page_counts)
        raw_entries: list[dict[str, Any]] | None = None

        if meta_changed:
            self.catalog = self._load_catalog(self._catalog_arg)
            self.source_titles = dict(DEFAULT_SPEC_TITLES)
            new_excluded: dict[str, set[int]] = {}
            new_page_counts: dict[str, int] = {}
            for src in self.catalog.get("sources", []):
                if not isinstance(src, dict):
                    continue
                sid = src.get("source_id")
                if not isinstance(sid, str) or not sid.strip():
                    continue
                sid = sid.strip()
                if src.get("title"):
                    self.source_titles[sid] = str(src["title"])
                if type(src.get("page_count")) is int:
                    new_page_counts[sid] = src["page_count"]
                new_excluded.setdefault(sid, set()).update(excluded_pages(src))
            self.excluded_pages_by_source = new_excluded
            self.page_counts = new_page_counts
            self.eras = self._load_eras(self._eras_arg)
            self.collation_index = build_collation_index(self.collation_path)
            raw_entries = self._load_entries(self._entries_arg)
            self._meta_sig = new_meta_sig
            reloaded = True

        need_index_rebuild = (
            force
            or new_parsed_sig != self._parsed_sig
            or self.excluded_pages_by_source != prev_excluded
            or self.page_counts != prev_page_counts
        )
        if need_index_rebuild:
            new_index = PageSearchIndex(use_fts=self._use_fts)
            try:
                new_index.build_from_parsed_root(
                    self.parsed_root,
                    excluded_pages_by_source=self.excluded_pages_by_source,
                    page_counts=self.page_counts,
                )
            except (OSError, ValueError, sqlite3.Error):
                new_index.close()
                raise
            old_index = self.page_index
            self.page_index = new_index
            old_index.close()
            self._parsed_sig = new_parsed_sig
            reloaded = True

        if raw_entries is None and need_index_rebuild:
            raw_entries = self._load_entries(self._entries_arg)
        if raw_entries is not None:
            self.entries = [
                entry
                for entry in raw_entries
                if entry.get("citations") and all(self._valid_citation(c) for c in entry["citations"])
            ]

        return reloaded

    def maybe_reload(self) -> bool:
        """Hot-reload entries, catalog, collation checklist, or parsed books when disk files change."""
        with self._lock:
            return self._reload_locked(force=False)

    def close(self) -> None:
        with self._lock:
            self.page_index.close()

    def _site_data_path(self, name: str) -> Path:
        path = self.site_dir / "data" / name
        if path.resolve() != path:
            raise ValueError(f"Linked site data path: {name}")
        return path

    def _load_json_with_fallback(self, explicit: Path | None, local_name: str, public_name: str) -> Any:
        candidates: list[Path] = []
        if explicit is not None:
            candidates.append(explicit)
        else:
            candidates.extend(self._site_data_path(name) for name in (local_name, public_name))
        for path in candidates:
            if path.is_file():
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ValueError(f"Cannot read {path.name}") from exc
        return None

    def _load_catalog(self, catalog_path: Path | None) -> dict[str, Any]:
        payload = self._load_json_with_fallback(catalog_path, "catalog.local.json", "catalog.json")
        if payload is None:
            return {"sources": []}
        if not isinstance(payload, dict) or not isinstance(payload.get("sources"), list):
            raise ValueError("catalog must contain a sources list")
        return payload

    def _load_entries(self, entries_path: Path | None) -> list[dict[str, Any]]:
        payload = self._load_json_with_fallback(entries_path, "entries.local.json", "entries.json")
        if isinstance(payload, dict) and isinstance(payload.get("entries"), list):
            return [e for e in payload["entries"] if isinstance(e, dict)]
        return []

    def _load_eras(self, eras_path: Path | None) -> dict[str, tuple[int, int]]:
        target = eras_path if eras_path is not None else self._site_data_path("eras.json")
        eras_map: dict[str, tuple[int, int]] = {}
        if target.is_file():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                items = raw.get("eras", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    eid = item.get("era_id")
                    sy = item.get("start_year")
                    ey = item.get("end_year")
                    if (
                        isinstance(eid, str)
                        and eid.strip()
                        and isinstance(sy, int)
                        and not isinstance(sy, bool)
                        and isinstance(ey, int)
                        and not isinstance(ey, bool)
                        and sy != 0 and ey != 0 and sy <= ey
                    ):
                        eras_map[eid.strip()] = (sy, ey)
            except (OSError, json.JSONDecodeError):
                pass
        if not eras_map:
            return dict(DEFAULT_ERA_RANGES)
        return eras_map

    def _valid_citation(self, citation: Any) -> bool:
        if not isinstance(citation, dict):
            return False
        sid = citation.get("source_id")
        page = citation.get("physical_page", citation.get("pdf_page"))
        return (isinstance(sid, str) and (sid in self.source_titles or sid in self.page_index.indexed_book_ids)
                and type(page) is int and 1 <= page <= self.page_counts.get(sid, page)
                and page not in self.excluded_pages_by_source.get(sid, ()))

    def health(self) -> dict[str, Any]:
        with self._lock:
            self._reload_locked(force=False)
            return {
                "ok": True,
                "service": SERVICE_NAME,
                "loopback_only": True,
                "indexed_books": len(self.page_index.indexed_book_ids),
                "indexed_pages": len(self.page_index.pages),
                "loaded_entries": len(self.entries),
                "collation_items": len(self.collation_index["items"]),
            }

    def _entry_matches_era(self, entry: dict[str, Any], era_id: str | None) -> bool:
        start, end = entry.get("start_year"), entry.get("end_year")
        if any(year is not None and (type(year) is not int or year == 0) for year in (start, end)):
            return False
        if start is not None and end is not None and start > end:
            return False
        if not era_id or era_id == "all":
            return True
        bounds = self.eras.get(era_id)
        if bounds is None or (start is None and end is None):
            return False
        first, last = (start if start is not None else end), (end if end is not None else start)
        return first <= bounds[1] and last >= bounds[0]

    @staticmethod
    def _entry_matches_place(entry: dict[str, Any], place_variants: set[str]) -> bool:
        if not place_variants:
            return True
        candidates: set[str] = set()
        for key in ("place_names", "canonical_places", "search_aliases"):
            for p in entry.get(key) or []:
                if isinstance(p, str) and p.strip():
                    candidates.add(p.strip())
                    candidates.add(normalize_place_name(p.strip()))
        for place_obj in entry.get("places") or []:
            if isinstance(place_obj, dict) and place_obj.get("name"):
                nm = str(place_obj["name"]).strip()
                candidates.add(nm)
                candidates.add(normalize_place_name(nm))
        if candidates & place_variants:
            return True
        title_summary = f"{entry.get('title', '')} {entry.get('summary', '')}"
        return any(pv in title_summary for pv in place_variants)

    def _score_entry(
        self,
        entry: dict[str, Any],
        plan: QueryPlan,
        place_variants: set[str],
    ) -> float:
        title = fold_for_matching(str(entry.get("title") or ""))
        summary = fold_for_matching(str(entry.get("summary") or ""))
        body = fold_for_matching(str(entry.get("body") or ""))
        tags = fold_for_matching(" ".join(str(t) for t in (entry.get("tags") or [])))
        places = [fold_for_matching(str(p).strip()) for p in (entry.get("place_names") or []) if str(p).strip()] + [
            fold_for_matching(str(p).strip()) for p in (entry.get("canonical_places") or []) if str(p).strip()
        ]
        places_set = set(places)
        place_blob = " ".join(places)
        full_blob = f"{title} {place_blob} {summary} {tags} {body}"
        full_lower = full_blob.lower()

        def _hit_in(term: str, haystack: str) -> bool:
            ft = fold_for_matching(term)
            if ft in haystack:
                return True
            return ft.isascii() and ft.lower() in haystack.lower()

        strict_terms = plan.primary_terms + plan.alias_terms
        primary_set = set(plan.primary_terms)
        has_specific_strict = any(t not in GENERIC_NOISE_TERMS for t in strict_terms if len(t) >= 2)
        score = 0.0
        matched_strict: list[str] = []
        matched_specific_strict: list[str] = []

        for term in strict_terms:
            if len(term) < 2:
                continue
            is_generic = has_specific_strict and term in GENERIC_NOISE_TERMS
            weight_scale = 0.2 if is_generic else (1.0 if term in primary_set else 0.78)
            term_score = 0.0
            if term in places_set:
                term_score += 14.0
            elif len(term) >= 3 and _hit_in(term, place_blob):
                term_score += 8.0
            if _hit_in(term, title):
                term_score += 11.0
            if _hit_in(term, summary) or _hit_in(term, tags):
                if (
                    term == "龙山"
                    and "龙山文化" in summary
                    and "龙山" not in places_set
                    and "龙山镇" not in places_set
                ):
                    term_score += 2.0
                else:
                    term_score += 5.5
            elif len(term) >= 3 and _hit_in(term, body):
                term_score += 3.0
            if term_score > 0:
                matched_strict.append(term)
                if not is_generic:
                    matched_specific_strict.append(term)
                score += term_score * weight_scale

        if not matched_specific_strict:
            # Allow pure cluster matches ONLY if query contained a recognized cluster entity
            # (e.g. 百脉泉 -> 墨泉/漱玉泉 cards).
            score = 0.0
            if plan.has_recognized_domain_term and plan.cluster_terms:
                for term in plan.cluster_terms:
                    if term in places_set or _hit_in(term, title):
                        score += 5.0
                    elif len(term) >= 3 and (_hit_in(term, summary) or _hit_in(term, body)):
                        score += 2.5
                    elif len(term) == 2 and _hit_in(term, summary):
                        score += 2.0
            if score < 5.0:
                return 0.0
        else:
            # Guard against OOD single-generic-word coincidence on entries too.
            if not plan.has_recognized_domain_term:
                non_generic_primaries = [
                    t for t in plan.primary_terms if len(t) >= 2 and t not in GENERIC_NOISE_TERMS
                ]
                non_generic_hits = [t for t in matched_specific_strict if t in non_generic_primaries]
                if not non_generic_hits:
                    return 0.0
                if len(non_generic_primaries) >= 2 and len(non_generic_hits) < 2:
                    if max(len(t) for t in non_generic_hits) < 4 or score < 12.0:
                        return 0.0

            # Multi-concept diversity bonus when query asks about two topics (e.g. 城子崖 & 东平陵).
            groups_hit = sum(
                1
                for grp in plan.focal_groups
                if any((t in full_blob) or (t.isascii() and t.lower() in full_lower) for t in grp)
            )
            if groups_hit >= 2:
                score += groups_hit * 12.0

            for term in plan.cluster_terms:
                if term in places_set or _hit_in(term, title):
                    score += 2.0
                elif _hit_in(term, summary):
                    score += 1.0

            if any(m in places_set or m in title for m in plan.macro_terms):
                score += 1.0

        if place_variants and (places_set & place_variants):
            score += 6.0

        return score if score >= 4.5 else 0.0

    def _serialize_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        citations_out: list[dict[str, Any]] = []
        for cit in entry.get("citations") or []:
            if not isinstance(cit, dict):
                continue
            sid = str(cit.get("source_id") or "")
            cleaned_cit = {k: cit[k] for k in ("source_id", "printed_page", "section", "public_url") if k in cit}
            cleaned_cit["physical_page"] = cit.get("physical_page", cit.get("pdf_page"))
            cleaned_cit["source_title"] = self.source_titles.get(sid, sid)
            citations_out.append(cleaned_cit)
        return {
            "entry_id": str(entry.get("entry_id") or ""),
            "title": str(entry.get("title") or ""),
            "summary": str(entry.get("summary") or ""),
            "type": str(entry.get("type") or ""),
            "record_type": str(entry.get("record_type") or "historical_record"),
            "status": str(entry.get("status") or "draft"),
            "verification_status": str(entry.get("verification_status") or "pending_review"),
            "time_label": str(entry.get("time_label") or ""),
            "start_year": entry.get("start_year"),
            "end_year": entry.get("end_year"),
            "place_names": [str(p) for p in (entry.get("place_names") or []) if str(p).strip()],
            "citations": citations_out,
        }

    @staticmethod
    def _format_collation_warning(item: dict[str, Any]) -> dict[str, str]:
        principle = str(item.get("principle") or "")
        topic = str(item.get("topic") or "")
        vm = item.get("visible_mark_spec")
        warning = ""
        if principle == "P1" and isinstance(vm, dict):
            err = str(vm.get("erroneous_reading") or "").strip()
            prop = str(vm.get("proposed_reading") or "").strip()
            target_sid = str(vm.get("target_source_id") or "").strip()
            target_locus = str(vm.get("target_locus") or "").strip()
            locus = " ".join(x for x in (target_sid, target_locus) if x)
            if err or prop:
                warning = f"P1 纠错留痕：{err} -> {prop}" + (f"（{locus}）" if locus else "")
        if not warning:
            action = str(item.get("proposed_action") or "").strip()
            if not action:
                labels = [
                    str(v.get("label") or "").strip()
                    for v in (item.get("variants") or [])[:2]
                    if isinstance(v, dict) and v.get("label")
                ]
                action = "；".join(labels) if labels else topic
            prefix = (
                "P1 纠错留痕："
                if principle == "P1"
                else ("P2 歧说并存：" if principle == "P2" else "P3 同源线索：")
            )
            compact = _WHITESPACE_RE.sub(" ", action)
            if len(compact) > 160:
                compact = compact[:159] + "…"
            warning = f"{prefix}{compact}" if not compact.startswith(principle) else compact
        if (item.get("verification_status") == "model_conclusion_unverified"
                or item.get("resolution_status") == "pending_image_check"):
            warning += "（待核原书影像）"
        return {
            "id": str(item.get("id") or ""),
            "principle": principle,
            "topic": topic,
            "warning": warning,
        }

    @staticmethod
    def _format_citation_tag(cit: dict[str, Any]) -> str:
        sid = cit.get("source_id") or ""
        pg = cit.get("physical_page")
        if sid and isinstance(pg, int):
            return f"[{sid} · 物理第 {pg} 页]"
        return f"[{sid}]" if sid else ""

    def _synthesize_answer(
        self,
        *,
        matched_entries: list[dict[str, Any]],
        page_evidences: list[dict[str, Any]],
        collation_warnings: list[dict[str, str]],
    ) -> tuple[list[dict[str, str]], str, str]:
        blocks: list[dict[str, str]] = []

        hist = [e for e in matched_entries if e["record_type"] == "historical_record"]
        oral = [e for e in matched_entries if e["record_type"] == "oral_history"]
        folk = [e for e in matched_entries if e["record_type"] == "folklore"]

        def _entry_line(entry: dict[str, Any]) -> str:
            cits = " ".join(
                self._format_citation_tag(c)
                for c in (entry.get("citations") or [])[:2]
                if isinstance(c, dict)
            )
            time_part = f"（{entry['time_label']}）" if entry.get("time_label") else ""
            return f"· {entry['title']}{time_part}：{entry['summary']} {cits}".strip()

        if hist:
            blocks.append(
                {
                    "heading": f"史料记载（historical_record · {len(hist)} 条）",
                    "text": "\n".join(_entry_line(e) for e in hist[:5]),
                }
            )
        if oral:
            blocks.append(
                {
                    "heading": f"口述回忆（oral_history · {len(oral)} 条）",
                    "text": "\n".join(_entry_line(e) for e in oral[:4]),
                }
            )
        if folk:
            blocks.append(
                {
                    "heading": f"民间传说与风物掌故（folklore · 非信史 · {len(folk)} 条）",
                    "text": "以下内容属民间传说，仅供文化掌故参考，不作信史定论：\n"
                    + "\n".join(_entry_line(e) for e in folk[:4]),
                }
            )
        if not blocks and page_evidences:
            ev_lines = [
                f"· 《{ev['source_title']}》[{ev['source_id']} · 物理第 {ev['physical_page']} 页]：{ev['excerpt']}"
                for ev in page_evidences[:4]
            ]
            blocks.append(
                {
                    "heading": f"原书页级直接证据（{len(page_evidences)} 处）",
                    "text": "\n".join(ev_lines),
                }
            )

        answer_text = "\n\n".join(f"【{b['heading']}】\n{b['text']}" for b in blocks)

        notices: list[str] = []
        if folk:
            notices.append("包含民间传说（folklore）条目，仅供风物掌故参考，不作信史定论。")
        if oral:
            notices.append("包含口述回忆（oral_history）条目，阅读时建议与方志或档案文献互证。")
        has_draft_or_unreviewed = any(
            e.get("status") != "published" or e.get("verification_status") != "reviewed"
            for e in matched_entries
        )
        if has_draft_or_unreviewed or page_evidences:
            notices.append("当前结果含本地整理草稿或待复核原书页切片（尚未核对原书影像公开发布），请核对物理页码出处。")
        record_type_notice = " ".join(notices)
        return blocks, answer_text, record_type_notice

    def ask(
        self,
        *,
        question: str,
        era_id: str | None = None,
        place_name: str | None = None,
        record_type: str | None = None,
        max_citations: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._reload_locked(force=False)
            return self._ask_locked(
                question=question,
                era_id=era_id,
                place_name=place_name,
                record_type=record_type,
                max_citations=max_citations,
            )

    def _ask_locked(
        self,
        *,
        question: str,
        era_id: str | None = None,
        place_name: str | None = None,
        record_type: str | None = None,
        max_citations: int | None = None,
    ) -> dict[str, Any]:
        q = question.strip()
        era_clean = era_id.strip() if isinstance(era_id, str) and era_id.strip() else None
        place_clean = place_name.strip() if isinstance(place_name, str) and place_name.strip() else None
        rtype_clean = record_type.strip() if isinstance(record_type, str) and record_type.strip() else None
        if rtype_clean == "all":
            rtype_clean = None
        if era_clean == "all":
            era_clean = None

        page_limit = MAX_PAGE_EVIDENCES
        if isinstance(max_citations, int) and not isinstance(max_citations, bool):
            page_limit = max(1, min(max_citations, MAX_PAGE_EVIDENCES))

        plan = analyze_query(q)
        place_variants: set[str] = set()
        if place_clean:
            place_variants = set(expand_topic_terms(place_clean, include_thematic_cluster=False))
            place_variants.add(normalize_place_name(place_clean))

        # Score and filter knowledge entries.
        scored_entries: list[tuple[float, dict[str, Any]]] = []
        for entry in self.entries:
            if rtype_clean and (entry.get("record_type") or "historical_record") != rtype_clean:
                continue
            if not self._entry_matches_era(entry, era_clean):
                continue
            if place_variants and not self._entry_matches_place(entry, place_variants):
                continue
            sc = self._score_entry(entry, plan, place_variants)
            if sc > 0:
                scored_entries.append((sc, entry))

        scored_entries.sort(
            key=lambda pair: (
                -pair[0],
                0 if isinstance(pair[1].get("start_year"), int) else 1,
                pair[1].get("start_year") if isinstance(pair[1].get("start_year"), int) else 99999,
                str(pair[1].get("entry_id") or ""),
            )
        )

        # Ensure multi-concept questions (e.g., 城子崖 & 东平陵) surface cards for each focal group if available.
        selected_raw_entries: list[dict[str, Any]] = []
        if len(plan.focal_groups) >= 2 and len(scored_entries) > 1:
            selected_ids: set[str] = set()
            for _, entry in scored_entries[:4]:
                eid = str(entry.get("entry_id") or "")
                if eid not in selected_ids:
                    selected_ids.add(eid)
                    selected_raw_entries.append(entry)
            for grp in plan.focal_groups:
                if len(selected_raw_entries) >= MAX_MATCHED_ENTRIES:
                    break
                already = any(
                    any(t in f"{e.get('title', '')} {e.get('summary', '')} {' '.join(e.get('place_names') or [])}" for t in grp)
                    for e in selected_raw_entries
                )
                if not already:
                    for _, entry in scored_entries:
                        eid = str(entry.get("entry_id") or "")
                        if eid in selected_ids:
                            continue
                        blob = f"{entry.get('title', '')} {entry.get('summary', '')} {' '.join(entry.get('place_names') or [])}"
                        if any(t in blob for t in grp):
                            selected_ids.add(eid)
                            selected_raw_entries.append(entry)
                            break
            for _, entry in scored_entries:
                if len(selected_raw_entries) >= MAX_MATCHED_ENTRIES:
                    break
                eid = str(entry.get("entry_id") or "")
                if eid not in selected_ids:
                    selected_ids.add(eid)
                    selected_raw_entries.append(entry)
        else:
            selected_raw_entries = [entry for _, entry in scored_entries[:MAX_MATCHED_ENTRIES]]

        matched_entries = [self._serialize_entry(e) for e in selected_raw_entries]

        # Retrieve high-confidence page evidences from FTS5 / BM25 index.
        cited_pages = {(c["source_id"], c["physical_page"]) for e in matched_entries for c in e["citations"]}
        exclude_sources = set(FOLKLORE_ONLY_SOURCES) if rtype_clean == "historical_record" else None
        raw_page_hits = self.page_index.search(
            plan,
            place_variants=place_variants,
            limit=page_limit,
            cited_pages=cited_pages if era_clean or rtype_clean else None,
            exclude_sources=exclude_sources,
        )
        page_evidences: list[dict[str, Any]] = []
        for page, score, highlights in raw_page_hits:
            excerpt = build_bounded_excerpt(page.clean_text, highlights, max_chars=MAX_EXCERPT_CHARS)
            ev_obj: dict[str, Any] = {
                "source_id": page.source_id,
                "source_title": self.source_titles.get(page.source_id, page.source_id),
                "physical_page": page.physical_page,
                "excerpt": excerpt,
                "score": round(score, 4),
            }
            page_cl_items = self.collation_index["by_page"].get((page.source_id, page.physical_page), [])
            p1_items = [it for it in page_cl_items if str(it.get("principle") or "").upper() == "P1"]
            if p1_items:
                ev_obj["p1_warning"] = self._format_collation_warning(p1_items[0])["warning"]
            page_evidences.append(ev_obj)

        # Strict abstention: global group coverage + per-document co-occurrence for unrecognized constraints.
        entry_folded_docs = [
            fold_for_matching(
                " ".join(
                    [str(e.get(k) or "") for k in ("title", "summary", "body")]
                    + list(e.get("place_names") or [])
                    + list(e.get("canonical_places") or [])
                )
            ).lower()
            for e in selected_raw_entries
        ]
        page_folded_docs = [
            fold_for_matching(
                f"{self.source_titles.get(page.source_id, '')} {page.clean_text}"
            ).lower()
            for page, _, _ in raw_page_hits
        ]
        supporting_text = " ".join(page_folded_docs + entry_folded_docs)

        def _group_in_doc(grp: set[str], doc: str) -> bool:
            return any(fold_for_matching(term).lower() in doc for term in grp)

        specific_groups = [
            (idx, g) for idx, g in enumerate(plan.focal_groups) if g - GENERIC_NOISE_TERMS
        ]
        covered = all(_group_in_doc(grp, supporting_text) for _, grp in specific_groups)

        # Block stitched cross-document false positives (e.g., 龙山 on page A + 2025 on page B + GDP on page C).
        if covered:
            rec_groups = [grp for idx, grp in specific_groups if idx in plan.recognized_group_indices]
            unrec_groups = [grp for idx, grp in specific_groups if idx not in plan.recognized_group_indices]
            if rec_groups and unrec_groups:
                all_docs = entry_folded_docs + page_folded_docs
                co_occurs = any(
                    any(_group_in_doc(rg, doc) for rg in rec_groups)
                    and all(_group_in_doc(ug, doc) for ug in unrec_groups)
                    for doc in all_docs
                )
                if not co_occurs:
                    covered = False

        if (not matched_entries and not page_evidences) or not covered:
            return {
                "ok": True,
                "question": q,
                "abstained": True,
                "expanded_terms": plan.expanded_terms,
                "answer_blocks": [],
                "answer_text": ABSTENTION_TEXT,
                "matched_entries": [],
                "page_evidences": [],
                "collation_warnings": [],
                "record_type_notice": "",
            }

        # Select relevant cross-volume collation warnings (P1/P2/P3) without township-broad noise.
        raw_cl_terms = [
            t for t in plan.primary_terms + plan.alias_terms
            if t not in MACRO_TERMS and t not in GENERIC_NOISE_TERMS
        ]
        narrow_cl_terms = [t for t in raw_cl_terms if t not in TOWNSHIP_BROAD_TERMS]
        collation_terms = narrow_cl_terms if narrow_cl_terms else raw_cl_terms
        evidence_pages = cited_pages | {(p["source_id"], p["physical_page"]) for p in page_evidences}
        source_ids = {sid for sid, _ in evidence_pages}
        related = select_relevant_collations(self.collation_index["items"], selected_raw_entries, collation_terms)
        warnings = {
            it["id"]: self._format_collation_warning(it)
            for it in related
            if source_ids.intersection(it.get("volumes_involved", []))
        }
        direct_ids = set()
        for entry in selected_raw_entries:
            for note in entry.get("collation_notes", []):
                if note.get("id") and note.get("principle") in {"P1", "P2", "P3"}:
                    direct_ids.add(note["id"])
                    if note["id"] not in warnings:
                        linked = {k: str(note.get(k) or "") for k in ("id", "principle", "topic", "warning")}
                        if note.get("resolution_status") == "pending_image_check":
                            linked["warning"] += "（待核原书影像）"
                        warnings[note["id"]] = linked
        for key in evidence_pages:
            for item in self.collation_index["by_page"].get(key, []):
                direct_ids.add(item["id"])
                warnings[item["id"]] = self._format_collation_warning(item)
        collation_warnings = sorted(warnings.values(), key=lambda w: (
            w["id"] not in direct_ids, w["principle"], w["id"]
        ))[:MAX_COLLATION_WARNINGS]

        answer_blocks, answer_text, record_type_notice = self._synthesize_answer(
            matched_entries=matched_entries,
            page_evidences=page_evidences,
            collation_warnings=collation_warnings,
        )

        return {
            "ok": True,
            "question": q,
            "abstained": False,
            "expanded_terms": plan.expanded_terms,
            "answer_blocks": answer_blocks,
            "answer_text": answer_text,
            "matched_entries": matched_entries,
            "page_evidences": page_evidences,
            "collation_warnings": collation_warnings,
            "record_type_notice": record_type_notice,
        }


class LoopbackHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = False  # server_close waits for request readers before SQLite is closed


class LoopbackHTTPServerV6(LoopbackHTTPServer):
    address_family = socket.AF_INET6


def make_request_handler(
    *,
    engine: LocalRagEngine,
    site_dir: Path,
    quiet: bool = False,
) -> type[SimpleHTTPRequestHandler]:
    site_root = site_dir.resolve()

    class LocalRagRequestHandler(SimpleHTTPRequestHandler):
        timeout = 10
        extensions_map = {
            **SimpleHTTPRequestHandler.extensions_map,
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".mjs": "text/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".geojson": "application/geo+json; charset=utf-8",
            ".svg": "image/svg+xml",
            ".webp": "image/webp",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
        }

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=str(site_root), **kwargs)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            if not quiet:
                super().log_message(format, *args)

        def parse_request(self) -> bool:
            if not super().parse_request():
                return False
            port = self.server.server_port
            names = {"127.0.0.1", "localhost", "[::1]"}
            hosts = names | {f"{name}:{port}" for name in names}
            host_fields = self.headers.get_all("Host", [])
            host = host_fields[0].lower() if len(host_fields) == 1 else ""
            origins = self.headers.get_all("Origin", [])
            if host not in hosts or (origins and origins != [f"http://{host}"]):
                self.send_error(HTTPStatus.FORBIDDEN, "Loopback origin required")
                return False
            return True

        def send_head(self):
            # SimpleHTTPRequestHandler also follows index files when serving directories.
            path = Path(self.translate_path(self.path))
            if path.is_dir():
                path = next((path / name for name in ("index.html", "index.htm") if (path / name).is_file()), path)
            try:
                safe = path.resolve(strict=True) == path and path.is_relative_to(site_root) and path.is_file()
            except (ValueError, OSError, RuntimeError):
                safe = False
            if not safe:
                self.send_error(HTTPStatus.NOT_FOUND)
                return None
            return super().send_head()

        def end_headers(self) -> None:
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/health":
                self._send_json(HTTPStatus.OK, engine.health())
                return
            if path == "/api/ask":
                self._send_json(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    {"ok": False, "error": "Use POST /api/ask with JSON payload."},
                )
                return
            if path.startswith("/api/"):
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})
                return
            super().do_GET()

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/health":
                self._send_json(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    {"ok": False, "error": "Use GET /api/health."},
                )
                return
            if path != "/api/ask":
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})
                return

            if self.headers.get("Transfer-Encoding") is not None or len(self.headers.get_all("Content-Length", [])) > 1:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Ambiguous body framing."})
                return
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                self._send_json(
                    HTTPStatus.LENGTH_REQUIRED,
                    {"ok": False, "error": "Content-Length header is required."},
                )
                return
            if not re.fullmatch(r"[0-9]+", raw_len):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Invalid Content-Length header."},
                )
                return
            digits = raw_len.lstrip("0") or "0"
            if len(digits) > len(str(MAX_ASK_BODY_BYTES)) or int(digits) > MAX_ASK_BODY_BYTES:
                self._send_json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"ok": False, "error": f"Request body exceeds {MAX_ASK_BODY_BYTES} bytes limit."},
                )
                return

            if self.headers.get_content_type() != "application/json":
                self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"ok": False, "error": "Expected application/json."})
                return
            content_length = int(digits)
            try:
                raw_body = self.rfile.read(content_length)
            except TimeoutError:
                self._send_json(HTTPStatus.REQUEST_TIMEOUT, {"ok": False, "error": "Body read timed out."})
                return
            if len(raw_body) != content_length:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Incomplete request body."})
                return

            try:
                req = json.loads(raw_body.decode("utf-8"))
            except (ValueError, RecursionError) as exc:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": f"Invalid UTF-8 JSON body: {exc}"},
                )
                return

            if not isinstance(req, dict):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Request body must be a JSON object."},
                )
                return

            question = req.get("question")
            if not isinstance(question, str) or not question.strip():
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Field 'question' must be a non-empty string."},
                )
                return

            era_id = req.get("era_id")
            if era_id is not None and not isinstance(era_id, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Field 'era_id' must be a string or null."},
                )
                return

            place_name = req.get("place_name")
            if place_name is not None and not isinstance(place_name, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Field 'place_name' must be a string or null."},
                )
                return

            record_type = req.get("record_type")
            if record_type is not None and not isinstance(record_type, str):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Field 'record_type' must be a string or null."},
                )
                return

            max_citations = req.get("max_citations")
            if max_citations is not None and (
                not isinstance(max_citations, int) or isinstance(max_citations, bool) or max_citations < 1
            ):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Field 'max_citations' must be a positive integer or null."},
                )
                return

            response = engine.ask(
                question=question,
                era_id=era_id,
                place_name=place_name,
                record_type=record_type,
                max_citations=max_citations,
            )
            self._send_json(HTTPStatus.OK, response)

    return LocalRagRequestHandler


def create_server(
    *,
    engine: LocalRagEngine,
    site_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8080,
    quiet: bool = False,
) -> LoopbackHTTPServer:
    """Create a loopback-enforced ThreadingHTTPServer serving static site + cited RAG API."""
    safe_host = validate_loopback_host(host)
    handler_cls = make_request_handler(engine=engine, site_dir=site_dir, quiet=quiet)
    server_cls = LoopbackHTTPServerV6 if safe_host == "::1" else LoopbackHTTPServer
    bind_address = "127.0.0.1" if safe_host == "localhost" else safe_host
    return server_cls((bind_address, port), handler_cls)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind host (only 127.0.0.1, localhost, ::1 allowed; default: 127.0.0.1)",
    )
    parser.add_argument("--port", type=int, default=8080, help="Port to bind (default: 8080)")
    parser.add_argument("--site", type=Path, default=ROOT / "site", help="Static site directory")
    parser.add_argument(
        "--parsed-root",
        type=Path,
        default=ROOT / "data" / "private" / "drive_mirror" / "parsed",
        help="Private MinerU parsed/<slug>/full.md directory",
    )
    parser.add_argument(
        "--collation",
        type=Path,
        default=None,
        help="Collation checklist JSONL (auto-discovered canonical path when omitted)",
    )
    parser.add_argument(
        "--entries",
        type=Path,
        default=None,
        help="Optional override path for entries JSON (default: site/data/entries.local.json -> entries.json)",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=None,
        help="Optional override path for catalog JSON (default: site/data/catalog.local.json -> catalog.json)",
    )
    parser.add_argument(
        "--no-fts",
        action="store_true",
        help="Disable SQLite FTS5 and force pure-Python BM25 fallback index",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress per-request access logs")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args(argv)
    try:
        safe_host = validate_loopback_host(args.host)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if not args.site.is_dir():
        print(f"ERROR: Site directory not found: {args.site}", file=sys.stderr)
        return 1

    collation_path = args.collation or discover_default_collation_jsonl(ROOT)
    engine = LocalRagEngine(
        site_dir=args.site,
        parsed_root=args.parsed_root,
        collation_path=collation_path,
        entries_path=args.entries,
        catalog_path=args.catalog,
        use_fts=not args.no_fts,
    )
    health = engine.health()
    server = create_server(
        engine=engine,
        site_dir=args.site,
        host=safe_host,
        port=args.port,
        quiet=args.quiet,
    )
    bound_host, bound_port = server.server_address[:2]
    url_host = f"[{bound_host}]" if ":" in str(bound_host) else str(bound_host)
    print(
        f"[{SERVICE_NAME}] Listening on http://{url_host}:{bound_port}/?local=1 "
        f"(backend={engine.page_index.backend}, books={health['indexed_books']}, "
        f"pages={health['indexed_pages']}, entries={health['loaded_entries']}, "
        f"collations={health['collation_items']})"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down loopback RAG server.")
    finally:
        server.server_close()
        engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
