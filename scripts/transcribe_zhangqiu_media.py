#!/usr/bin/env python3
"""Zhangqiu-aware Whisper transcription, homophone post-correction, BGM isolation, and media triage."""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from entity_aliases import (  # noqa: E402
    CANONICAL_PLACE_ALIASES,
    ENTITY_IDENTITY_ALIASES,
    TOPIC_CLUSTER_EXPANSIONS,
    canonicalize_places,
)

DEFAULT_MODEL_NAME = "large-v3-turbo"
DEFAULT_MEDIA_ROOT = REPO_ROOT / "data" / "private" / "media"
DEFAULT_DRIVE_MEDIA_REMOTE = "gdrive:AI-Cloud-Hub/datasets/zhangqiu/media"
DEFAULT_DRIVE_INBOX_PROCESSED_REMOTE = "gdrive:AI-Cloud-Hub/inbox-processed"
DEFAULT_LOCAL_ENTRIES = REPO_ROOT / "site" / "data" / "entries.local.json"

AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".opus", ".wma"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".mpeg", ".mpg"}

# Core high-confusion Zhangqiu terms kept compact to fit comfortably inside Whisper's 448-token decoder budget.
CURATED_ASR_HOTWORDS: tuple[str, ...] = (
    "章丘",
    "百脉泉",
    "墨泉",
    "梅花泉",
    "漱玉泉",
    "眼明泉",
    "净明泉",
    "伏鳌泉",
    "西麻湾",
    "黑虎泉",
    "齐长城",
    "锦阳关",
    "城子崖",
    "龙山文化",
    "蛋壳黑陶杯",
    "焦家遗址",
    "东平陵",
    "平陵城",
    "洛庄汉墓",
    "鎏金铜当卢",
    "青铜编钟",
    "危山汉墓",
    "兵马俑",
    "击鼓陶俑",
    "储钱罐",
    "女郎山",
    "绣惠",
    "绣源河",
    "霍格沃茨",
    "赵八洞",
    "摩崖造像",
    "溶洞",
    "芦苇荡",
    "明水小站",
    "泉城书房",
    "肉火烧",
    "黄家烤肉",
    "打铁花",
    "李清照",
    "旧军",
    "孟洛川",
    "朱家峪",
    "三德范",
    "五音戏",
)

# Auditable deterministic post-ASR homophone corrections for Zhangqiu corpus audio.
# Order matters: longer/context-specific phrases come before shorter tokens.
# Each entry is (pattern, replacement, label_from, label_to).
ASR_CORRECTION_RULES: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    (re.compile(r"(?:左边|走边)山东\s*136\s*区[线历县]"), "走遍山东136区县", "左边山东136区线", "走遍山东136区县"),
    (re.compile(r"山东\s*136\s*区[线历]"), "山东136区县", "山东136区线", "山东136区县"),
    (re.compile(r"让我雌雄"), "让我词穷", "让我雌雄", "让我词穷"),
    (re.compile(r"树浴泉|树玉泉|庶玉泉|竖玉泉"), "漱玉泉", "树浴泉", "漱玉泉"),
    (re.compile(r"百卖泉|白脉泉|百买泉"), "百脉泉", "百卖泉", "百脉泉"),
    (re.compile(r"青泉在脚边的青石板上"), "清泉在脚边的青石板上", "青泉", "清泉"),
    (re.compile(r"野鸣泉|野明泉|眼鸣泉|演明泉"), "眼明泉", "野鸣泉", "眼明泉"),
    (re.compile(r"静鸣泉|静明泉|净鸣泉|敬明泉"), "净明泉", "静鸣泉", "净明泉"),
    (re.compile(r"浮熬泉|浮鳌泉|凫鳌泉|福熬泉|福鳌泉"), "伏鳌泉", "浮熬泉", "伏鳌泉"),
    (re.compile(r"齐如两国"), "齐鲁两国", "齐如两国", "齐鲁两国"),
    (re.compile(r"梦江女铺|孟姜女铺|梦姜女哭|孟江女库"), "孟姜女哭", "梦江女铺", "孟姜女哭"),
    (re.compile(r"留下祖祭"), "留下足迹", "留下祖祭", "留下足迹"),
    (re.compile(r"但能走进"), "带你走进", "但能走进", "带你走进"),
    (re.compile(r"城瓷崖|城子涯|成子崖|橙子牙"), "城子崖", "城瓷崖", "城子崖"),
    (re.compile(r"但可黑道碑|蛋壳黑道碑|蛋壳黑陶碑|但可黑陶杯"), "蛋壳黑陶杯", "但可黑道碑", "蛋壳黑陶杯"),
    (re.compile(r"荣山文化|龙山文画"), "龙山文化", "荣山文化", "龙山文化"),
    (re.compile(r"随便一间文物"), "随便一件文物", "随便一间文物", "随便一件文物"),
    (re.compile(r"打破中国文化[系戏]来说"), "打破中国文化西来说", "打破中国文化系来说", "打破中国文化西来说"),
    (re.compile(r"洛庄汉木|落庄汉墓|落庄汉木"), "洛庄汉墓", "洛庄汉木", "洛庄汉墓"),
    (re.compile(r"溜金铜当炉|鎏金铜当炉|流金铜当炉|溜金铜当卢"), "鎏金铜当卢", "溜金铜当炉", "鎏金铜当卢"),
    (re.compile(r"维山汉木|威山汉木|微山汉木|维山汉墓|威山汉墓"), "危山汉墓", "维山汉木", "危山汉墓"),
    (re.compile(r"身后是[威维微]山"), "身后是危山", "身后是威山", "身后是危山"),
    (re.compile(r"在线车马威仪"), "再现车马威仪", "在线车马威仪", "再现车马威仪"),
    (re.compile(r"鸡骨陶涌|鸡骨桃涌|击鼓陶涌|鸡骨陶俑"), "击鼓陶俑", "鸡骨陶涌", "击鼓陶俑"),
    (re.compile(r"打铁画"), "打铁花", "打铁画", "打铁花"),
    (re.compile(r"听拳赏拳|听泉赏拳|听拳赏泉"), "听泉赏泉", "听拳赏拳", "听泉赏泉"),
    (re.compile(r"街头巷围"), "街头巷尾", "街头巷围", "街头巷尾"),
    (re.compile(r"全城书房"), "泉城书房", "全城书房", "泉城书房"),
    (re.compile(r"县大肉活烧|县打肉活烧|现打肉活烧|县大肉火烧"), "现打肉火烧", "县大肉活烧", "现打肉火烧"),
    (re.compile(r"尝一尝入火烧"), "尝一尝肉火烧", "尝一尝入火烧", "尝一尝肉火烧"),
    (re.compile(r"肉活烧"), "肉火烧", "肉活烧", "肉火烧"),
    (re.compile(r"储钱逛"), "储钱罐", "储钱逛", "储钱罐"),
    (re.compile(r"最部署馆|最不属馆"), "最不服管", "最部署馆", "最不服管"),
    (re.compile(r"真的很应和"), "真的很硬核", "真的很应和", "真的很硬核"),
    (re.compile(r"肉眼可见的素脆"), "肉眼可见的酥脆", "肉眼可见的素脆", "肉眼可见的酥脆"),
    (re.compile(r"病麻油|兵麻油|冰马俑"), "兵马俑", "病麻油", "兵马俑"),
    (re.compile(r"青铜编中|青铜边钟"), "青铜编钟", "青铜编中", "青铜编钟"),
    (re.compile(r"穿越千年的名文"), "穿越千年的铭文", "穿越千年的名文", "穿越千年的铭文"),
    (re.compile(r"我经意外地"), "我竟意外地", "我经意外地", "我竟意外地"),
    (re.compile(r"原始物村落|原始不错落"), "原始古村落", "原始物村落", "原始古村落"),
    (re.compile(r"巨型涌动"), "巨型溶洞", "巨型涌动", "巨型溶洞"),
    (re.compile(r"磨牙造像|磨崖造像|魔牙造像"), "摩崖造像", "磨牙造像", "摩崖造像"),
    (re.compile(r"修园河|秀源河|绣园河|修源河"), "绣源河", "修园河", "绣源河"),
    (re.compile(r"厚哥物资城堡|厚格乌兹城堡|厚哥屋子城堡|霍格物资城堡"), "霍格沃茨城堡", "厚哥物资城堡", "霍格沃茨城堡"),
    (re.compile(r"厚哥物资|厚格乌兹"), "霍格沃茨", "厚哥物资", "霍格沃茨"),
    (re.compile(r"刺意生长"), "肆意生长", "刺意生长", "肆意生长"),
    (re.compile(r"卢尾档|芦苇档|卢苇荡"), "芦苇荡", "卢尾档", "芦苇荡"),
    (re.compile(r"大学城堂的美食街"), "大学城旁的美食街", "大学城堂的美食街", "大学城旁的美食街"),
    # Context-guarded Zhangqiu fix: avoid converting real historical Yanggu/Shouzhang "张秋镇".
    (
        re.compile(r"(?<!阳谷)(?<!阳谷县)(?<!寿张)(?<!寿张县)(?<!东阿)张秋(?!镇)"),
        "章丘",
        "张秋",
        "章丘",
    ),
)

_NON_ZHANGQIU_ZHANGQIU_HINTS = ("阳谷", "寿张", "景阳冈", "张秋镇", "运河古镇张秋")
_DLL_HANDLES: list[Any] = []
_NVIDIA_DLL_DIRS: list[str] = []


def _register_nvidia_dlls() -> list[str]:
    """Ensure pip-installed NVIDIA CUDA/cuDNN DLLs are discoverable on Windows."""
    if _NVIDIA_DLL_DIRS:
        return _NVIDIA_DLL_DIRS
    nvidia_root = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not nvidia_root.is_dir():
        return _NVIDIA_DLL_DIRS
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    for bin_dir in sorted(nvidia_root.glob("*/bin")):
        if bin_dir.is_dir():
            s_dir = str(bin_dir)
            _NVIDIA_DLL_DIRS.append(s_dir)
            if hasattr(os, "add_dll_directory"):
                _DLL_HANDLES.append(os.add_dll_directory(s_dir))
            if s_dir not in path_parts:
                path_parts.insert(0, s_dir)
    os.environ["PATH"] = os.pathsep.join(path_parts)
    return _NVIDIA_DLL_DIRS


def default_whisper_model_dir() -> Path:
    win_cache = Path(r"D:\ProgramFile\douyin-video\models")
    if win_cache.is_dir():
        return win_cache
    env_dir = os.environ.get("ZHANGQIU_WHISPER_MODEL_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".cache" / "faster-whisper"


def build_zhangqiu_hotwords(
    extra_terms: Iterable[str] = (),
    *,
    max_terms: int = 38,
    max_chars: int = 160,
) -> str:
    """Build a compact Whisper hotwords string safe for Whisper's 448-token decoder limit."""
    ordered: list[str] = []
    seen: set[str] = set()
    used_chars = 0

    def _add(term: str) -> None:
        nonlocal used_chars
        cleaned = re.sub(r"[#＃@\s,，、。！？!?()（）《》【】\[\]\"'“”‘’]+", "", term.strip())
        if len(cleaned) < 2 or len(cleaned) > 10:
            return
        if cleaned in seen:
            return
        if len(ordered) >= max_terms:
            return
        projected = used_chars + (1 if ordered else 0) + len(cleaned)
        if projected > max_chars:
            return
        seen.add(cleaned)
        ordered.append(cleaned)
        used_chars = projected

    for term in CURATED_ASR_HOTWORDS:
        _add(term)
    for term in extra_terms:
        _add(term)
    for head in CANONICAL_PLACE_ALIASES:
        _add(head)
    for head in ENTITY_IDENTITY_ALIASES:
        _add(head)
    for assocs in TOPIC_CLUSTER_EXPANSIONS.values():
        for term in assocs:
            _add(term)

    return " ".join(ordered)


def build_zhangqiu_initial_prompt(title: str = "", tags: Iterable[str] = ()) -> str:
    """Build a short natural Simplified Chinese prompt (~28-55 chars) that preserves fine segment timing."""
    base = "以下是山东济南章丘区历史文化与风物讲解，请使用简体中文标点。"
    title_hint = re.sub(r"[#＃\s]+", " ", title).strip()[:28]
    if title_hint and "章丘" in title_hint:
        return f"{base}主题：{title_hint}。"
    return base


def classify_audio_narration(
    metadata: dict[str, Any],
    segments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Distinguish valid spoken narration from Douyin image-note BGM/meme tracks or silent clips."""
    is_image_note = bool(metadata.get("is_image_note"))
    duration = float(metadata.get("duration_seconds") or 0.0)
    merged_chars = sum(len(str(seg.get("text") or "").strip()) for seg in segments)

    if is_image_note:
        return {
            "audio_role": "bgm_or_meme_non_narration",
            "has_valid_narration": False,
            "reason": "Douyin image note (is_image_note=true): audio track is background music or meme audio rather than spoken narration.",
            "raw_segment_count": len(segments),
            "raw_char_count": merged_chars,
        }

    if not segments or merged_chars < 15:
        return {
            "audio_role": "bgm_or_silent_video",
            "has_valid_narration": False,
            "reason": "Video contains no usable spoken narration segments (pure BGM montage or silent footage).",
            "raw_segment_count": len(segments),
            "raw_char_count": merged_chars,
        }

    speech_sec = sum(
        max(0.0, float(seg.get("end", 0.0)) - float(seg.get("start", 0.0)))
        for seg in segments
    )
    return {
        "audio_role": "narration",
        "has_valid_narration": True,
        "reason": "Valid spoken narration detected.",
        "duration_seconds": round(duration, 3),
        "speech_seconds": round(speech_sec, 3),
        "raw_segment_count": len(segments),
        "raw_char_count": merged_chars,
    }


def normalize_zhangqiu_transcript_text(
    text: str,
    *,
    context_text: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """Apply auditable Zhangqiu homophone corrections to a transcript string."""
    if not text:
        return text, []

    combined_ctx = f"{context_text}\n{text}"
    skip_zhangqiu = any(hint in combined_ctx for hint in _NON_ZHANGQIU_ZHANGQIU_HINTS)

    updated = text
    applied: list[dict[str, Any]] = []
    for pattern, replacement, label_from, label_to in ASR_CORRECTION_RULES:
        if label_from == "张秋" and skip_zhangqiu:
            continue
        updated, count = pattern.subn(replacement, updated)
        if count > 0:
            applied.append({"from": label_from, "to": label_to, "count": count})
    return updated, applied


def postprocess_segments(
    segments: list[dict[str, Any]],
    *,
    context_text: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply Zhangqiu homophone corrections per segment while preserving raw_text for auditability."""
    processed: list[dict[str, Any]] = []
    totals: Counter[tuple[str, str]] = Counter()
    full_ctx = context_text + "\n" + "\n".join(str(s.get("text") or "") for s in segments)

    for idx, seg in enumerate(segments, start=1):
        raw_text = str(seg.get("raw_text") if seg.get("raw_text") is not None else seg.get("text") or "").strip()
        fixed_text, fixes = normalize_zhangqiu_transcript_text(raw_text, context_text=full_ctx)
        for fix in fixes:
            totals[(fix["from"], fix["to"])] += int(fix["count"])
        item: dict[str, Any] = {
            "id": int(seg.get("id") or idx),
            "start": round(float(seg.get("start") or 0.0), 3),
            "end": round(float(seg.get("end") or 0.0), 3),
            "text": fixed_text,
        }
        if raw_text != fixed_text:
            item["raw_text"] = raw_text
            item["corrections"] = fixes
        processed.append(item)

    summary = [
        {"from": src, "to": dst, "count": cnt}
        for (src, dst), cnt in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0][0]))
    ]
    return processed, summary


def _fmt_srt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def _fmt_line_ts(seconds: float) -> str:
    total = max(0, int(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def format_timestamped_txt(
    segments: list[dict[str, Any]],
    *,
    has_valid_narration: bool = True,
    audio_role: str = "narration",
) -> str:
    if not has_valid_narration or not segments:
        if audio_role == "bgm_or_meme_non_narration":
            return "# [无有效口述语音：原素材为图文轮播，BGM 歌词或热梗配音已隔离至 transcript.json 的 bgm_raw_segments]\n"
        return "# [无有效口述语音：纯配乐或静音视频]\n"
    return "\n".join(f"[{_fmt_line_ts(seg['start'])}] {seg['text']}" for seg in segments) + "\n"


def format_srt(segments: list[dict[str, Any]], *, has_valid_narration: bool = True) -> str:
    if not has_valid_narration or not segments:
        return ""
    blocks = [
        f"{idx}\n{_fmt_srt_ts(seg['start'])} --> {_fmt_srt_ts(seg['end'])}\n{seg['text']}\n"
        for idx, seg in enumerate(segments, start=1)
    ]
    return "\n".join(blocks)


_WHISPER_MODEL_CACHE: dict[tuple[str, str, str, str], Any] = {}


def _has_repetition_or_corrupt_text(segments: list[dict[str, Any]]) -> bool:
    """Detect Whisper decoding repetition loops or broken UTF-8 replacement characters."""
    for seg in segments:
        txt = str(seg.get("text") or "")
        if "\ufffd" in txt:
            return True
        # Catch 3+ repeated 4+ char clauses inside one segment (typical hotwords loop artifact).
        if re.search(r"(.{4,20})(?:[,，\s]*\1){2,}", txt):
            return True
    return False


def run_whisper_gpu_transcribe(
    audio_path: Path,
    *,
    model_name: str = DEFAULT_MODEL_NAME,
    model_dir: Path | None = None,
    device: str = "auto",
    compute_type: str = "auto",
    language: str = "zh",
    hotwords: str = "",
    initial_prompt: str = "",
    use_hotwords: bool = False,
) -> dict[str, Any]:
    """Run local faster-whisper transcription.

    Note: On faster-whisper large-v3-turbo, passing long Chinese `hotwords` biases BPE logits
    and triggers chunk-0 repetition loops / dropped speech. Keep `use_hotwords=False` by default
    and rely on a short natural `initial_prompt` + auditable `postprocess_segments()`.
    """
    _register_nvidia_dlls()
    import ctranslate2
    from faster_whisper import WhisperModel

    resolved_model_dir = model_dir or default_whisper_model_dir()
    resolved_model_dir.mkdir(parents=True, exist_ok=True)
    cuda_count = ctranslate2.get_cuda_device_count()
    chosen_device = "cuda" if (device == "auto" and cuda_count > 0) else ("cpu" if device == "auto" else device)
    chosen_compute = (
        ("float16" if chosen_device == "cuda" else "int8")
        if compute_type == "auto"
        else compute_type
    )
    lang_arg = None if language.lower() == "auto" else language
    effective_hotwords = (hotwords or None) if use_hotwords else None

    def _get_model(dev: str, comp: str) -> Any:
        key = (model_name, str(resolved_model_dir), dev, comp)
        if key not in _WHISPER_MODEL_CACHE:
            _WHISPER_MODEL_CACHE[key] = WhisperModel(
                model_name,
                device=dev,
                compute_type=comp,
                download_root=str(resolved_model_dir),
            )
        return _WHISPER_MODEL_CACHE[key]

    def _run(dev: str, comp: str) -> tuple[list[dict[str, Any]], Any]:
        model = _get_model(dev, comp)
        seg_iter, info = model.transcribe(
            str(audio_path),
            language=lang_arg,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            beam_size=5,
            condition_on_previous_text=True,
            initial_prompt=initial_prompt or None,
            hotwords=effective_hotwords,
        )
        segs: list[dict[str, Any]] = []
        for idx, seg in enumerate(seg_iter, start=1):
            txt = seg.text.strip()
            if txt:
                segs.append(
                    {
                        "id": idx,
                        "start": round(float(seg.start), 3),
                        "end": round(float(seg.end), 3),
                        "text": txt,
                    }
                )
        return segs, info

    t0 = time.perf_counter()
    used_device, used_compute = chosen_device, chosen_compute
    try:
        segs, info = _run(chosen_device, chosen_compute)
    except Exception as exc:
        if device == "auto" and chosen_device == "cuda":
            print(f"[WARN] CUDA failed ({exc}); falling back to CPU int8.", file=sys.stderr)
            used_device, used_compute = "cpu", "int8"
            segs, info = _run("cpu", "int8")
        else:
            raise
    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "segments": segs,
        "language": info.language,
        "language_probability": round(float(info.language_probability), 4),
        "model": model_name,
        "device": used_device,
        "compute_type": used_compute,
        "elapsed_seconds": elapsed,
        "hotwords_used": hotwords,
        "initial_prompt_used": initial_prompt,
    }


def compute_image_dhash(image_path: Path) -> str | None:
    """Compute a 64-bit perceptual difference hash (dHash) via ffmpeg with zero Python imaging deps."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not image_path.is_file():
        return None
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(image_path),
            "-vf",
            "scale=9:8,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        timeout=20,
    )
    if proc.returncode != 0 or len(proc.stdout) < 72:
        return None
    pixels = proc.stdout[:72]
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def normalize_source_url(url: str) -> str:
    """Normalize media URLs for deduplication by stripping volatile tracking parameters."""
    cleaned = url.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    host = parsed.netloc.lower()
    if "douyin.com" in host:
        m = re.search(r"/(?:video|note|slides)/(\d{10,25})", parsed.path)
        if m:
            return f"https://www.douyin.com/video/{m.group(1)}"
        qs = parse_qs(parsed.query)
        for key in ("modal_id", "aweme_id", "vid"):
            if qs.get(key) and qs[key][0].isdigit():
                return f"https://www.douyin.com/video/{qs[key][0]}"
    return f"{parsed.scheme}://{host}{parsed.path}".rstrip("/")


def _extract_captured_year(text: str) -> int | None:
    """Extract plausible photo/event capture year (1900..2026), excluding relative durations like '2000年前'."""
    matches = re.findall(r"(?<!\d)(19\d{2}|20[0-2]\d)\s*年(?!前|多|来|历史|以后)", text)
    if matches:
        return int(matches[0])
    return None


def _discover_matched_places(text: str) -> list[str]:
    found: list[str] = []
    for head, variants in CANONICAL_PLACE_ALIASES.items():
        if head == "章丘":
            continue
        for v in variants:
            # Guard '章丘城' so modern '章丘城市'/'章丘城区' does not falsely map to ancient 绣惠.
            if v == "章丘城":
                if re.search(r"章丘城(?![市区镇])", text):
                    found.append(head)
                    break
            elif v in text:
                found.append(head)
                break
    # Modern Mingshui urban landmarks
    if any(k in text for k in ("龙泉国际广场", "大润发", "汇泉路", "章丘百货大楼", "章丘市体育中心", "章丘市长途汽车总站", "唐人中心")):
        if "明水" not in found:
            found.append("明水")
    # Key Zhangqiu landmarks not yet in CANONICAL_PLACE_ALIASES
    extra_landmarks = (
        "眼明泉",
        "净明泉",
        "伏鳌泉",
        "漱玉泉",
        "墨泉",
        "梅花泉",
        "西麻湾",
        "锦阳关",
        "洛庄汉墓",
        "危山",
        "绣源河",
        "汇泉路",
        "明水古城",
        "唐人中心",
        "万达广场",
        "山大章丘龙山校区",
        "小清河章丘港区",
        "绣江河公园",
        "大站水库",
        "赵八洞",
        "章丘博物馆",
        "明水小站",
        "东山湿地公园",
        "龙盘山",
        "唐王山",
    )
    for lm in extra_landmarks:
        if lm in text and lm not in found:
            found.append(lm)
    canon, _ = canonicalize_places(found)
    return canon


def _match_candidate_entries(
    places: list[str],
    text: str,
    local_entries: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[str]:
    if not local_entries:
        return []
    place_set = set(places)
    scored: list[tuple[int, str]] = []
    for entry in local_entries:
        eid = str(entry.get("entry_id") or "")
        if not eid:
            continue
        score = 0
        e_places = set(entry.get("canonical_places") or []) | set(entry.get("place_names") or [])
        specific_overlap = (place_set & e_places) - {"章丘", "明水"}
        score += len(specific_overlap) * 4
        if "百脉泉" in place_set and "百脉泉" in e_places:
            score += 3
        title = str(entry.get("title") or "")
        for kw in ("百脉泉", "城子崖", "洛庄", "危山", "东平陵", "齐长城", "李清照", "明水", "赵八洞", "铁锅", "肉火烧"):
            if kw in text and kw in title:
                score += 3
        if score >= 4:
            scored.append((score, eid))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [eid for _, eid in scored[:limit]]


def build_media_manifest_record(
    *,
    item_id: str,
    item_dir: Path,
    transcript_payload: dict[str, Any],
    digest_text: str = "",
    local_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a '三查 + 去重 + 预挂接' triage manifest record for one media item."""
    meta = transcript_payload.get("metadata") or {}
    platform = str(meta.get("platform") or "unknown")
    video_id = str(meta.get("video_id") or item_id)
    source_url = normalize_source_url(str(meta.get("source_url") or ""))
    title = str(meta.get("title") or item_id)
    author = str(meta.get("author") or "")
    duration_sec = float(meta.get("duration_seconds") or 0.0)
    is_image_note = bool(meta.get("is_image_note"))

    audio_role = str(transcript_payload.get("audio_role") or "narration")
    has_valid_narration = bool(transcript_payload.get("has_valid_narration", False))
    segments = transcript_payload.get("segments") or []
    transcript_plain = "\n".join(str(s.get("text") or "") for s in segments)
    combined_text = "\n".join([title, digest_text, transcript_plain])

    slides = sorted(item_dir.glob("slide_*.jpg"))
    keyframes = sorted((item_dir / "keyframes").glob("*.jpg")) if (item_dir / "keyframes").is_dir() else []
    visual_files = slides if slides else keyframes
    frame_dhashes = [h for p in visual_files[:12] if (h := compute_image_dhash(p))]

    captured_year = _extract_captured_year(f"{title}\n{digest_text}")
    matched_places = _discover_matched_places(combined_text)
    candidate_entry_ids = _match_candidate_entries(matched_places, combined_text, local_entries or [])

    # Check 1: First-hand source & watermark check
    source_flags: list[str] = []
    if "©baidu" in combined_text.lower() or "百度街景" in combined_text:
        source_flags.append("watermarked_baidu_streetview")
    if "flickr" in combined_text.lower():
        source_flags.append("repost_trace_original_flickr_license")
    if not source_flags:
        source_check = "first_hand_or_unflagged"
    elif "watermarked_baidu_streetview" in source_flags:
        source_check = "repost_watermarked_reference_only"
    else:
        source_check = "repost_trace_original_needed"

    # Check 2: Information density check (>=60s narration OR >=3 dated landmark slides)
    if has_valid_narration and duration_sec >= 60.0 and len(transcript_plain) >= 150:
        density_check = "pass_spoken_narration"
    elif len(slides) >= 3 and captured_year is not None and len(matched_places) >= 1:
        density_check = "pass_dated_landmark_slides"
    else:
        density_check = "low_density_reference_only"

    # Check 3: Copyright / public boundary tier (always default private reference_only)
    license_tier = "copyrighted_reference_only"
    public_status = "not_cleared"
    if platform == "douyin":
        evidence_tier = "social_media_reference"
    else:
        evidence_tier = "field_or_archive_media"

    # Compute content fingerprint
    dedup_key = f"{platform}:{video_id}"
    sha_src = hashlib.sha256(f"{dedup_key}|{source_url}".encode("utf-8")).hexdigest()[:16]

    return {
        "item_id": item_id,
        "dedup_key": dedup_key,
        "fingerprint": sha_src,
        "platform": platform,
        "video_id": video_id,
        "source_url": source_url,
        "title": title,
        "author": author,
        "duration_seconds": round(duration_sec, 3),
        "is_image_note": is_image_note,
        "audio_role": audio_role,
        "has_valid_narration": has_valid_narration,
        "narration_char_count": len(transcript_plain) if has_valid_narration else 0,
        "asr_corrections_count": sum(int(c.get("count", 0)) for c in (transcript_payload.get("asr_corrections") or [])),
        "slide_count": len(slides),
        "keyframe_count": len(keyframes),
        "frame_dhashes": frame_dhashes,
        "captured_year": captured_year,
        "canonical_places": matched_places,
        "candidate_entry_ids": candidate_entry_ids,
        "three_checks": {
            "source_check": source_check,
            "source_flags": source_flags,
            "density_check": density_check,
            "license": license_tier,
            "public_status": public_status,
            "evidence_tier": evidence_tier,
        },
        "updated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
    }


def update_digest_markdown_transcript(
    md_text: str,
    *,
    transcript_txt: str,
    has_valid_narration: bool,
    audio_role: str,
    asr_corrections: list[dict[str, Any]],
) -> tuple[str, bool]:
    """Update the '## 完整带时间戳逐字稿（Full Transcript）' block in a Drive digest Markdown report.

    Preserves rich Vertex visual slide inventories when the original section already documented
    a silent/image-note slideshow (i.e., contains '图文关键帧' or '无有效语音对白' or '暂无语音识别文本').
    """
    heading_re = re.compile(r"(^##\s+完整带时间戳逐字稿（Full Transcript）\s*$)", re.MULTILINE)
    match = heading_re.search(md_text)
    if not match:
        return md_text, False

    body_start = match.end()
    next_heading = re.search(r"^##\s+", md_text[body_start:], re.MULTILINE)
    body_end = body_start + next_heading.start() if next_heading else len(md_text)
    existing_body = md_text[body_start:body_end]

    if not has_valid_narration:
        visual_markers = ("图文关键帧", "无有效语音对白", "暂无语音识别文本", "无语音对白")
        if any(marker in existing_body for marker in visual_markers):
            return md_text, False
        replacement_body = (
            "\n\n> **音频性质核查**：原素材为抖音图文轮播或纯配乐视频（`audio_role="
            f"{audio_role}`"
            "），无有效口述旁白。原 Whisper 误识的背景音乐歌词或网络热梗配音已隔离归档至 "
            "`transcript.json` 的 `bgm_raw_segments`，请以上方「分段要点」与图文关键帧为准。\n\n"
        )
    else:
        fix_count = sum(int(c.get("count", 0)) for c in asr_corrections)
        note_line = (
            f"> **转写校对说明**：已通过章丘专名校对管线（精简领域 `initial_prompt` + 覆盖率校验 + 章丘专名词表）"
            f"完成清洗与同音订正（共订正 {fix_count} 处，原始底层识别文本完整留存于 `transcript.json` 的 `raw_text`）。"
        )
        replacement_body = f"\n\n{note_line}\n\n{transcript_txt.strip()}\n\n"

    updated = md_text[:body_start] + replacement_body + md_text[body_end:]
    return updated, (updated != md_text)


def retranscribe_item_dir(
    item_dir: Path,
    *,
    model_name: str = DEFAULT_MODEL_NAME,
    model_dir: Path | None = None,
    device: str = "auto",
    compute_type: str = "auto",
    skip_whisper: bool = False,
) -> dict[str, Any]:
    """Re-transcribe or clean a single media item directory in place (preserving legacy backup)."""
    transcript_path = item_dir / "transcript.json"
    meta_path = item_dir / "metadata.json"
    backup_path = item_dir / "transcript.legacy_unfixed.json"

    existing: dict[str, Any] = {}
    if transcript_path.is_file():
        existing = json.loads(transcript_path.read_text(encoding="utf-8"))
        if not backup_path.is_file():
            shutil.copy2(transcript_path, backup_path)

    legacy_payload: dict[str, Any] = {}
    if backup_path.is_file():
        legacy_payload = json.loads(backup_path.read_text(encoding="utf-8"))
    legacy_segments: list[dict[str, Any]] = list(legacy_payload.get("segments") or existing.get("segments") or [])
    legacy_chars = sum(len(str(s.get("raw_text") or s.get("text") or "").strip()) for s in legacy_segments)

    metadata: dict[str, Any] = dict(existing.get("metadata") or legacy_payload.get("metadata") or {})
    if not metadata and meta_path.is_file():
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))

    video_id = str(metadata.get("video_id") or item_dir.name)
    safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", video_id).strip("._") or "transcript"
    title = str(metadata.get("title") or "")

    # Locate local audio file (.mp3 preferred)
    audio_candidates = [
        p for p in sorted(item_dir.iterdir())
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS
    ]
    audio_path = audio_candidates[0] if audio_candidates else None

    is_image_note = bool(metadata.get("is_image_note"))
    raw_segments: list[dict[str, Any]] = list(existing.get("bgm_raw_segments") or legacy_segments)
    whisper_info: dict[str, Any] = {}
    decoding_source = "legacy_segments_cleaned"

    if is_image_note:
        # Never re-run Whisper on Douyin photo-gallery BGM music tracks.
        audio_status = classify_audio_narration(metadata, raw_segments)
        clean_segments: list[dict[str, Any]] = []
        asr_corrections: list[dict[str, Any]] = []
        decoding_source = "bgm_isolated"
    else:
        if audio_path and not skip_whisper:
            hotwords = build_zhangqiu_hotwords([title])
            initial_prompt = build_zhangqiu_initial_prompt(title=title)
            whisper_info = run_whisper_gpu_transcribe(
                audio_path,
                model_name=model_name,
                model_dir=model_dir,
                device=device,
                compute_type=compute_type,
                language="zh",
                hotwords=hotwords,
                initial_prompt=initial_prompt,
                use_hotwords=False,
            )
            fresh_segs = whisper_info["segments"]
            fresh_chars = sum(len(str(s.get("text") or "").strip()) for s in fresh_segs)
            if (
                legacy_chars >= 100
                and (
                    _has_repetition_or_corrupt_text(fresh_segs)
                    or fresh_chars < int(legacy_chars * 0.96)
                )
            ):
                # Safeguard: never drop spoken sentences if a fresh pass trims audio compared to legacy baseline.
                raw_segments = [
                    {
                        "id": int(s.get("id") or idx),
                        "start": round(float(s.get("start") or 0.0), 3),
                        "end": round(float(s.get("end") or 0.0), 3),
                        "text": str(s.get("raw_text") or s.get("text") or "").strip(),
                    }
                    for idx, s in enumerate(legacy_segments, start=1)
                ]
                decoding_source = "legacy_baseline_preserved_full_coverage"
            else:
                raw_segments = fresh_segs
                decoding_source = "local_gpu_whisper_retranscribed"

        audio_status = classify_audio_narration(metadata, raw_segments)
        if audio_status["has_valid_narration"]:
            clean_segments, asr_corrections = postprocess_segments(raw_segments, context_text=title)
        else:
            clean_segments = []
            asr_corrections = []

    has_valid_narration = bool(audio_status["has_valid_narration"])
    audio_role = str(audio_status["audio_role"])

    txt_content = format_timestamped_txt(
        clean_segments,
        has_valid_narration=has_valid_narration,
        audio_role=audio_role,
    )
    srt_content = format_srt(clean_segments, has_valid_narration=has_valid_narration)
    merged_text = "\n".join(seg["text"] for seg in clean_segments)

    txt_path = item_dir / f"{safe_stem}.txt"
    srt_path = item_dir / f"{safe_stem}.srt"
    txt_path.write_text(txt_content, encoding="utf-8")
    srt_path.write_text(srt_content, encoding="utf-8")

    payload = dict(existing)
    payload.update(
        {
            "ok": True,
            "blocked": False,
            "metadata": metadata,
            "model": whisper_info.get("model") or existing.get("model") or model_name,
            "device": whisper_info.get("device") or existing.get("device") or "unknown",
            "compute_type": whisper_info.get("compute_type") or existing.get("compute_type") or "unknown",
            "language": whisper_info.get("language") or existing.get("language") or "zh",
            "language_probability": whisper_info.get("language_probability", existing.get("language_probability", 1.0)),
            "elapsed_seconds": whisper_info.get("elapsed_seconds", existing.get("elapsed_seconds", 0.0)),
            "audio_role": audio_role,
            "has_valid_narration": has_valid_narration,
            "audio_classification_reason": audio_status["reason"],
            "segment_count": len(clean_segments),
            "char_count": len(merged_text),
            "asr_postprocessed_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
            "decoding_source": decoding_source,
            "asr_corrections": asr_corrections,
            "segments": clean_segments,
        }
    )
    if whisper_info:
        payload["initial_prompt_applied"] = True
    if not has_valid_narration and raw_segments:
        payload["bgm_raw_segments"] = raw_segments
    else:
        payload.pop("bgm_raw_segments", None)

    transcript_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "item_dir": str(item_dir),
        "stem": safe_stem,
        "txt_path": str(txt_path),
        "srt_path": str(srt_path),
        "transcript_path": str(transcript_path),
        "payload": payload,
        "txt_content": txt_content,
    }


def _run_rclone(args: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    rclone = shutil.which("rclone")
    if not rclone:
        raise RuntimeError("rclone not found on PATH")
    proc = subprocess.run(
        [rclone, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"rclone {' '.join(args[:3])} failed (rc={proc.returncode}): {proc.stderr.strip()[:400]}")
    return proc


def _atomic_write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as fp:
        tmp = Path(fp.name)
        for rec in records:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    tmp.replace(path)


def sync_drive_batch(
    *,
    media_root: Path = DEFAULT_MEDIA_ROOT,
    drive_media_remote: str = DEFAULT_DRIVE_MEDIA_REMOTE,
    drive_inbox_remote: str = DEFAULT_DRIVE_INBOX_PROCESSED_REMOTE,
    entries_path: Path = DEFAULT_LOCAL_ENTRIES,
    model_name: str = DEFAULT_MODEL_NAME,
    model_dir: Path | None = None,
    device: str = "auto",
    compute_type: str = "auto",
    skip_pull: bool = False,
    skip_whisper: bool = False,
    push_drive: bool = False,
) -> dict[str, Any]:
    """Pull Drive Zhangqiu media assets, re-transcribe/clean locally, build manifest, and optionally push back."""
    items_root = media_root / "items"
    reports_root = media_root / "inbox_reports"
    items_root.mkdir(parents=True, exist_ok=True)
    reports_root.mkdir(parents=True, exist_ok=True)

    if not skip_pull:
        # Pull lightweight assets (audio + metadata + transcripts + slides/keyframes), skip heavy .mp4 video.
        _run_rclone(
            [
                "copy",
                drive_media_remote,
                str(items_root),
                "--exclude",
                "*.mp4",
                "--exclude",
                "*.mkv",
                "--exclude",
                "*.mov",
                "--transfers",
                "6",
            ],
            timeout=600,
        )

    local_entries: list[dict[str, Any]] = []
    if entries_path.is_file():
        local_entries = json.loads(entries_path.read_text(encoding="utf-8")).get("entries") or []

    item_dirs = sorted(p for p in items_root.iterdir() if p.is_dir())
    manifest_records: list[dict[str, Any]] = []
    pushed_files: list[str] = []
    report_updates: list[str] = []

    for item_dir in item_dirs:
        item_id = item_dir.name
        res = retranscribe_item_dir(
            item_dir,
            model_name=model_name,
            model_dir=model_dir,
            device=device,
            compute_type=compute_type,
            skip_whisper=skip_whisper,
        )
        payload = res["payload"]

        # Pull & update companion inbox-processed digest report if item_id starts with YYYYMM
        digest_text = ""
        report_remote = ""
        report_local: Path | None = None
        m_ym = re.match(r"^(20\d{2})(\d{2})", item_id)
        if m_ym:
            ym = f"{m_ym.group(1)}-{m_ym.group(2)}"
            report_remote = f"{drive_inbox_remote}/{ym}/{item_id}.md"
            report_local = reports_root / ym / f"{item_id}.md"
            report_local.parent.mkdir(parents=True, exist_ok=True)
            if not skip_pull or not report_local.is_file():
                try:
                    _run_rclone(["copyto", report_remote, str(report_local)], timeout=120)
                except RuntimeError:
                    report_local = None
            if report_local and report_local.is_file():
                backup_md = report_local.with_suffix(".legacy_unfixed.md")
                digest_text = report_local.read_text(encoding="utf-8")
                updated_md, changed = update_digest_markdown_transcript(
                    digest_text,
                    transcript_txt=res["txt_content"],
                    has_valid_narration=bool(payload.get("has_valid_narration")),
                    audio_role=str(payload.get("audio_role") or "narration"),
                    asr_corrections=list(payload.get("asr_corrections") or []),
                )
                if changed:
                    if not backup_md.is_file():
                        shutil.copy2(report_local, backup_md)
                    report_local.write_text(updated_md, encoding="utf-8")
                    digest_text = updated_md
                if changed or backup_md.is_file():
                    report_updates.append(item_id)

        rec = build_media_manifest_record(
            item_id=item_id,
            item_dir=item_dir,
            transcript_payload=payload,
            digest_text=digest_text,
            local_entries=local_entries,
        )
        manifest_records.append(rec)

        if push_drive:
            stem = res["stem"]
            for local_f, remote_name in (
                (Path(res["transcript_path"]), "transcript.json"),
                (Path(res["txt_path"]), f"{stem}.txt"),
                (Path(res["srt_path"]), f"{stem}.srt"),
            ):
                remote_target = f"{drive_media_remote}/{item_id}/{remote_name}"
                _run_rclone(["copyto", str(local_f), remote_target], timeout=120)
                pushed_files.append(f"{item_id}/{remote_name}")
            if report_local and report_local.is_file() and report_remote and item_id in report_updates:
                _run_rclone(["copyto", str(report_local), report_remote], timeout=120)
                pushed_files.append(f"inbox-processed/{item_id}.md")

    # Cross-item duplicate detection (video_id / URL / dHash)
    seen_keys: dict[str, str] = {}
    seen_dhashes: dict[str, str] = {}
    for rec in manifest_records:
        dups: list[str] = []
        dk = rec["dedup_key"]
        if dk in seen_keys:
            dups.append(f"same_video_id:{seen_keys[dk]}")
        else:
            seen_keys[dk] = rec["item_id"]
        for dh in rec.get("frame_dhashes") or []:
            if dh in seen_dhashes and seen_dhashes[dh] != rec["item_id"]:
                dups.append(f"same_frame_dhash:{seen_dhashes[dh]}")
            else:
                seen_dhashes[dh] = rec["item_id"]
        rec["duplicate_matches"] = sorted(set(dups))

    manifest_path = media_root / "media_manifest.jsonl"
    _atomic_write_jsonl(manifest_path, manifest_records)

    return {
        "items_processed": len(manifest_records),
        "manifest_path": str(manifest_path),
        "report_updates": report_updates,
        "pushed_files_count": len(pushed_files),
        "summary": [
            {
                "item_id": r["item_id"],
                "audio_role": r["audio_role"],
                "has_valid_narration": r["has_valid_narration"],
                "narration_char_count": r["narration_char_count"],
                "asr_corrections_count": r["asr_corrections_count"],
                "captured_year": r["captured_year"],
                "canonical_places": r["canonical_places"],
                "candidate_entry_ids": r["candidate_entry_ids"][:5],
                "three_checks": r["three_checks"],
            }
            for r in manifest_records
        ],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_hw = sub.add_parser("show-hotwords", help="Print generated Zhangqiu Whisper hotwords and initial_prompt")
    p_hw.add_argument("--title", default="")

    p_tr = sub.add_parser("transcribe", help="Transcribe a single local media file or media item directory")
    p_tr.add_argument("target", type=Path, help="Local audio/video file or media item directory")
    p_tr.add_argument("--model", default=DEFAULT_MODEL_NAME)
    p_tr.add_argument("--model-dir", type=Path, default=None)
    p_tr.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    p_tr.add_argument("--compute-type", choices=["auto", "float16", "int8", "int8_float16"], default="auto")
    p_tr.add_argument("--skip-whisper", action="store_true", help="Only run BGM isolation and post-correction on existing transcript.json")

    p_sync = sub.add_parser(
        "sync-drive-batch",
        help="Pull Drive Zhangqiu media batch, re-transcribe/clean with Zhangqiu hotwords, build manifest, and optionally push back",
    )
    p_sync.add_argument("--media-root", type=Path, default=DEFAULT_MEDIA_ROOT)
    p_sync.add_argument("--model", default=DEFAULT_MODEL_NAME)
    p_sync.add_argument("--model-dir", type=Path, default=None)
    p_sync.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    p_sync.add_argument("--compute-type", choices=["auto", "float16", "int8", "int8_float16"], default="auto")
    p_sync.add_argument("--skip-pull", action="store_true", help="Reuse already pulled local files in data/private/media/")
    p_sync.add_argument("--skip-whisper", action="store_true", help="Skip GPU Whisper pass; only apply post-correction/BGM isolation")
    p_sync.add_argument("--push-drive", action="store_true", help="Upload repaired transcripts and digest Markdown back to Google Drive")

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    if args.command == "show-hotwords":
        print("HOTWORDS:", build_zhangqiu_hotwords([args.title] if args.title else ()))
        print("INITIAL_PROMPT:", build_zhangqiu_initial_prompt(title=args.title))
        return 0

    if args.command == "transcribe":
        target: Path = args.target
        if target.is_dir():
            res = retranscribe_item_dir(
                target,
                model_name=args.model,
                model_dir=args.model_dir,
                device=args.device,
                compute_type=args.compute_type,
                skip_whisper=args.skip_whisper,
            )
            print(
                json.dumps(
                    {
                        "ok": True,
                        "item_dir": res["item_dir"],
                        "audio_role": res["payload"]["audio_role"],
                        "has_valid_narration": res["payload"]["has_valid_narration"],
                        "segment_count": res["payload"]["segment_count"],
                        "char_count": res["payload"]["char_count"],
                        "asr_corrections": res["payload"]["asr_corrections"],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if target.is_file():
            hotwords = build_zhangqiu_hotwords([target.stem])
            initial_prompt = build_zhangqiu_initial_prompt(title=target.stem)
            w = run_whisper_gpu_transcribe(
                target,
                model_name=args.model,
                model_dir=args.model_dir,
                device=args.device,
                compute_type=args.compute_type,
                hotwords=hotwords,
                initial_prompt=initial_prompt,
            )
            cleaned, fixes = postprocess_segments(w["segments"], context_text=target.stem)
            print(
                json.dumps(
                    {
                        "ok": True,
                        "file": str(target),
                        "device": w["device"],
                        "elapsed_seconds": w["elapsed_seconds"],
                        "segment_count": len(cleaned),
                        "asr_corrections": fixes,
                        "transcript": format_timestamped_txt(cleaned),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        print(f"ERROR: Target not found: {target}", file=sys.stderr)
        return 1

    if args.command == "sync-drive-batch":
        summary = sync_drive_batch(
            media_root=args.media_root,
            model_name=args.model,
            model_dir=args.model_dir,
            device=args.device,
            compute_type=args.compute_type,
            skip_pull=args.skip_pull,
            skip_whisper=args.skip_whisper,
            push_drive=args.push_drive,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
