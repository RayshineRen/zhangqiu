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

from validate_public import validate

BOOK_CATALOG_SPECS: list[dict[str, Any]] = [
    {
        "source_id": "ZQ-S001",
        "book_slug": "02-zhangqiu-xianzhi-1992",
        "title": "章丘县志（1992）",
        "short_title": "章丘县志",
        "subtitle": "章丘县志编纂委员会编 · 1992 年版",
        "category": "地方志书",
        "description": "全面记录章丘历代建制沿革、自然地理、经济农业、手工业（铁匠之乡）、文物名胜、村庄概况与人物传略的核心地方志。",
        "suggested_topics": ["建制沿革", "村庄名录", "泉水河道", "铁匠与物产", "文物古迹"],
    },
    {
        "source_id": "ZQ-S002",
        "book_slug": "06-zhangqiu-dimingzhi",
        "title": "章丘市地名志",
        "short_title": "章丘市地名志",
        "subtitle": "章丘市地名志编纂委员会编",
        "category": "地名沿革",
        "description": "系统梳理章丘乡镇驻地、自然村落、山川河流、古迹名胜地名由来、曾用名与方位沿革，是地图坐标点位校准的核心依据。",
        "suggested_topics": ["村镇地名", "古今地名对照", "山川泉群", "乡镇区划"],
    },
    {
        "source_id": "ZQ-S003",
        "book_slug": "04-zhangqiu-wenwu-huikao",
        "title": "章丘文物汇考",
        "short_title": "章丘文物汇考",
        "subtitle": "章丘市文物保护管理委员会编",
        "category": "文物考古",
        "description": "收录章丘境内城子崖、东平陵、齐长城、女郎山战国墓、西河类型陶器等重点文物与遗址图录考证。",
        "suggested_topics": ["考古图录", "古遗址", "青铜与陶器", "齐长城", "碑刻牌坊"],
    },
    {
        "source_id": "ZQ-S004",
        "book_slug": "03-qiannian-zhangqiu",
        "title": "千年章丘",
        "short_title": "千年章丘",
        "subtitle": "《千年章丘》编委会著",
        "category": "通史与文化",
        "description": "串联章丘从史前文明、春秋齐国、汉唐郡县到明清商帮（旧军孟氏）、清照故里与近现代变迁的文化历史通览。",
        "suggested_topics": ["千年脉络", "李清照", "旧军孟氏", "百脉泉群", "历史名人"],
    },
    {
        "source_id": "ZQ-S005",
        "book_slug": "05-zhangqiu-minjian-gushi-100",
        "title": "章丘民间故事一百篇",
        "short_title": "章丘民间故事一百篇",
        "subtitle": "马威编；章丘市文化局、市民间文学《三集成》办公室编",
        "category": "民间传说",
        "description": "记录章丘各地山水地名传说、风物掌故与民间故事，作为 folklore 类别独立建档并于史料考据明确区分。",
        "suggested_topics": ["民间故事", "地名传说", "风物非遗", "口述传承"],
    },
    {
        "source_id": "ZQ-S006",
        "book_slug": "01-longshan-wenhua",
        "title": "龙山文化与早期文明",
        "short_title": "龙山文化与早期文明",
        "subtitle": "第22届国际历史科学大会章丘卫星会议文集",
        "category": "考古学术",
        "description": "汇集海岱地区与城子崖龙山文化考古新发现、蛋壳黑陶、城址聚落与早期文明演进专题论文。",
        "suggested_topics": ["城子崖遗址", "龙山文化", "海岱考古", "早期城址"],
    },
    {
        "source_id": "ZQ-S007",
        "book_slug": "07-jin-zhangqiu",
        "title": "金章丘",
        "short_title": "金章丘",
        "subtitle": "中共章丘县委宣传部编",
        "category": "地方风物",
        "description": "围绕章丘地理风光、百脉泉群与名胜古迹、民俗风物、特色物产及当代经济文化风貌编纂的地方宣传画册与人文读本。",
        "suggested_topics": ["小泉城明水", "百脉泉群", "风景名胜", "地方特产", "当代章丘"],
    },
    {
        "source_id": "ZQ-S008",
        "book_slug": "08-zhangqiu-wenshi-xuanji",
        "title": "章丘文史资料选辑",
        "short_title": "文史资料选辑",
        "subtitle": "政协章丘市文史资料研究委员会编",
        "category": "文史资料",
        "description": "收录章丘近现代革命史迹、地方抗战人物、工商业往事、文化教育与民俗回忆等第一手口述文史资料。",
        "suggested_topics": ["近现代史", "革命史迹", "人物回忆", "地方工商业", "口述史"],
    },
    {
        "source_id": "ZQ-S009",
        "book_slug": "09-zhangqiu-wenshi-jicui-shang",
        "title": "章丘文史集粹（上）",
        "short_title": "文史集粹 上",
        "subtitle": "政协章丘市文史资料研究委员会编",
        "category": "文史资料",
        "description": "系统汇集章丘政协历年征集的近现代政治风云、党史工运、长白山抗战及乡贤旧闻等珍贵史料（上卷）。",
        "suggested_topics": ["近现代风云", "中共党史", "人物传略", "旧军与绣惠", "乡邦文献"],
    },
    {
        "source_id": "ZQ-S010",
        "book_slug": "10-zhangqiu-wenshi-jicui-xia",
        "title": "章丘文史集粹（下）",
        "short_title": "文史集粹 下",
        "subtitle": "政协章丘市文史资料研究委员会编",
        "category": "文史资料",
        "description": "延续上卷记录章丘戏曲艺术、名优民俗、教育实业、传统工艺与社会生活变迁等口述与史料汇编（下卷）。",
        "suggested_topics": ["地方戏曲", "教育实业", "传统工艺", "民俗风情", "社会变迁"],
    },
    {
        "source_id": "ZQ-S011",
        "book_slug": "11-zhangqiu-fangyanzhi",
        "title": "章丘方言志",
        "short_title": "章丘方言志",
        "subtitle": "高晓虹著；钱曾怡主编",
        "category": "方言民俗",
        "description": "系统描写章丘方言音系、声韵调特点、词汇语法及内部地域差异，是研究章丘地方语言与地名音读的核心专著。",
        "suggested_topics": ["章丘方言", "语音音系", "方言词汇", "地域差异", "民俗语料"],
    },
    {
        "source_id": "ZQ-S012",
        "book_slug": "12-zhangqiu-lishi-jiazu-wenhua",
        "title": "章丘李氏家族文化研究",
        "short_title": "章丘李氏家族",
        "subtitle": "魏青著；王志民主编 · 以李格非、李清照父女为中心",
        "category": "人物与家族",
        "description": "围绕章丘李氏家族世系、里籍、家学渊源及李格非、李清照父女诗文行迹展开专题考论，兼具人物地理与文学史价值。",
        "suggested_topics": ["李清照", "李格非", "章丘李氏", "明水里籍", "宋代文学"],
    },
    {
        "source_id": "ZQ-S013",
        "book_slug": "13-zhangqiu-minjian-yishu",
        "title": "章丘民间艺术",
        "short_title": "章丘民间艺术",
        "subtitle": "苗万红编著",
        "category": "非遗与民俗",
        "description": "集中梳理章丘民间戏曲、曲艺鼓吹、工艺美术、民俗节庆与传统手艺图录，支撑站点非遗风物与图文卡片建设。",
        "suggested_topics": ["民间艺术", "传统曲艺", "手工技艺", "年节民俗", "非遗图录"],
    },
    {
        "source_id": "ZQ-S014",
        "book_slug": "14-zhangqiu-lishi-yu-wenhua",
        "title": "章丘历史与文化",
        "short_title": "章丘历史与文化",
        "subtitle": "陈先运主编",
        "category": "通史与文化",
        "description": "从远古海岱文明、齐鲁建制、科举名士到近代工商业与现代社会变迁，系统梳理章丘历史脉络与地域文化特质。",
        "suggested_topics": ["章丘通史", "建制沿革", "齐鲁文化", "科举名士", "地域精神"],
    },
    {
        "source_id": "ZQ-S015",
        "book_slug": "15-zhangqiu-nvlangshan",
        "title": "章丘女郎山",
        "short_title": "章丘女郎山",
        "subtitle": "李铭主编；济南市考古研究所等编著",
        "category": "文物考古",
        "description": "全面收录章丘女郎山战国大墓及周边遗存考古发掘资料与文物线图，为东周齐国礼乐与丧葬考古提供一手坐标与图像。",
        "suggested_topics": ["女郎山", "战国大墓", "东周齐国", "考古发掘", "文物图录"],
    },
    {
        "source_id": "ZQ-S016",
        "book_slug": "16-cunji-dangan-guanli",
        "title": "村级档案管理",
        "short_title": "村级档案管理",
        "subtitle": "章丘市档案局、章丘市档案馆编",
        "category": "乡土文献",
        "description": "反映章丘市探索基层村级建档立制、乡村治理文书规范与农村档案利用经验的地方档案编研文献。",
        "suggested_topics": ["村级档案", "基层治理", "章丘档案馆", "乡土制度"],
    },
    {
        "source_id": "ZQ-S017",
        "book_slug": "17-diaozhen-zhi-2001",
        "title": "刁镇志（2001）",
        "short_title": "刁镇志",
        "subtitle": "章丘市刁镇《刁镇志》编纂委员会编",
        "category": "乡镇志书",
        "description": "详细记载章丘北部重镇刁镇的建置沿革、自然村落、水利农事、商贸工业与人物民俗，补足乡镇级精细历史地理网格。",
        "suggested_topics": ["刁镇", "乡镇方志", "自然村落", "水利商贸", "人物民俗"],
    },
    {
        "source_id": "ZQ-S018",
        "book_slug": "18-mingshui-jingu-beilan",
        "title": "明水今古备览",
        "short_title": "明水今古备览",
        "subtitle": "章丘市明水镇政协办公室编",
        "category": "乡镇志书",
        "description": "围绕章丘驻地明水的泉群水系、古今名胜、城市变迁、历史人物与掌故传说编纂的地方文史备览。",
        "suggested_topics": ["小泉城明水", "百脉泉群", "古今胜迹", "明水历史", "地方掌故"],
    },
    {
        "source_id": "ZQ-S019",
        "book_slug": "19-zhangguancun-jinshan-xiushui",
        "title": "锦山秀水嵌明珠——张官村",
        "short_title": "章丘张官村",
        "subtitle": "中央政策研究室、农业部农村固定观察点办公室主编",
        "category": "村志与调查",
        "description": "聚焦山东省章丘市张官村的自然环境、农村改革历程、村庄治理与产业转型，提供村落级微观历史实证样本。",
        "suggested_topics": ["张官村", "村志调查", "农村改革", "基层经济", "微观村史"],
    },
]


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


def _load_json_via_rclone(rclone_bin: str, remote_path: str) -> dict[str, Any] | None:
    proc = subprocess.run(
        [rclone_bin, "cat", remote_path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    data = json.loads(proc.stdout)
    return data if isinstance(data, dict) else None


def build_local_catalog(
    metadata_by_slug: dict[str, dict[str, Any]],
    *,
    specs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    specs = specs or BOOK_CATALOG_SPECS
    sources: list[dict[str, Any]] = []
    done_count = 0
    total_pages = 0

    for spec in specs:
        slug = spec["book_slug"]
        meta = metadata_by_slug.get(slug) or {}
        has_meta = bool(meta and meta.get("page_count"))
        page_count = meta.get("page_count") if has_meta else None
        images_count = meta.get("cropped_image_count")
        if images_count is None:
            images_count = meta.get("image_count")

        status = "done" if has_meta and int(meta.get("broken_image_links", 0) or 0) == 0 else "queued"
        if status == "done":
            done_count += 1
        if isinstance(page_count, int) and not isinstance(page_count, bool):
            total_pages += page_count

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
            "publication_year": None,
            "bibliographic_status": "pending_review",
            "description": spec["description"],
            "suggested_topics": list(spec["suggested_topics"]),
            "verification_status": "pending_review",
            "public_fulltext": False,
            "parser_engine": meta.get("engine") or "mineru-4.2.3",
            "parser_tier": meta.get("tier") or "advanced",
        })

    batch_status = "empty" if not sources else ("done" if done_count == len(sources) else "processing")
    return {
        "schema_version": 1,
        "project": "AI 章丘",
        "batch_status": batch_status,
        "updated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
        "total_physical_pages": total_pages,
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parsed-root", type=Path, default=None, help="Local directory containing <book_slug>/metadata.json")
    parser.add_argument("--rclone-remote", default="gdrive:AI-Cloud-Hub/datasets/zhangqiu/parsed")
    parser.add_argument("--draft-entries", type=Path, default=None, help="Optional local draft entries JSON")
    parser.add_argument(
        "--draft-entries-remote",
        default="gdrive:AI-Cloud-Hub/research/zhangqiu/首批知识条目草稿.json",
        help="Optional rclone path to draft entries JSON (pass '' to skip)",
    )
    parser.add_argument("--rclone-bin", default=None)
    parser.add_argument("--site", type=Path, default=Path(__file__).resolve().parents[1] / "site")
    args = parser.parse_args()

    metadata_by_slug: dict[str, dict[str, Any]] = {}
    rclone_bin: str | None = None

    if args.parsed_root is not None:
        for spec in BOOK_CATALOG_SPECS:
            slug = spec["book_slug"]
            meta_file = args.parsed_root / slug / "metadata.json"
            if meta_file.is_file():
                metadata_by_slug[slug] = json.loads(meta_file.read_text(encoding="utf-8"))
    else:
        rclone_bin = _resolve_rclone_bin(args.rclone_bin)
        remote_base = args.rclone_remote.rstrip("/")
        for spec in BOOK_CATALOG_SPECS:
            slug = spec["book_slug"]
            meta = _load_json_via_rclone(rclone_bin, f"{remote_base}/{slug}/metadata.json")
            if meta:
                metadata_by_slug[slug] = meta

    draft_raw: dict[str, Any] | None = None
    if args.draft_entries is not None and args.draft_entries.is_file():
        draft_raw = json.loads(args.draft_entries.read_text(encoding="utf-8"))
    elif args.draft_entries_remote and args.parsed_root is None:
        rclone_bin = rclone_bin or _resolve_rclone_bin(args.rclone_bin)
        draft_raw = _load_json_via_rclone(rclone_bin, args.draft_entries_remote)

    catalog = build_local_catalog(metadata_by_slug)
    entries = normalize_entries_payload(draft_raw)

    errors = validate(catalog, entries)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    _atomic_write_json(args.site / "data" / "catalog.local.json", catalog)
    _atomic_write_json(args.site / "data" / "entries.local.json", entries)
    done = sum(1 for s in catalog["sources"] if s["status"] == "done")
    print(
        f"Synced local preview data: {done}/{len(catalog['sources'])} sources done, "
        f"{catalog['total_physical_pages']} pages, {len(entries['entries'])} draft entries."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
