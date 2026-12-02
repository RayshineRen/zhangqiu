#!/usr/bin/env python3
"""Canonical place and historical entity alias tables for Zhangqiu corpus normalization and retrieval."""
from __future__ import annotations

import re

# Strict identity equivalence: administrative suffix shifts (乡/公社/镇/街道) and historical/alternate names
# denoting the exact same settlement, site, or geographic feature.
CANONICAL_PLACE_ALIASES: dict[str, tuple[str, ...]] = {
    "章丘": ("章丘", "章丘县", "章丘市", "章丘区"),
    "明水": ("明水", "明水镇", "明水街道", "明水乡", "明水公社", "小泉城", "小泉城明水"),
    "百脉泉": ("百脉泉", "百脉泉群", "百脉泉公园"),
    "绣惠": ("绣惠", "绣惠镇", "绣惠街道", "绣惠乡", "绣惠公社", "章丘城", "旧章丘城", "章丘老城", "老县城", "旧县城", "章丘县城"),
    "女郎山": ("女郎山", "女郎山战国墓", "女郎山遗址", "章丘山"),
    "旧军": ("旧军", "旧军镇", "旧军乡", "旧军公社", "旧军庄"),
    "刁镇": ("刁镇", "刁镇街道", "刁镇公社", "刁家镇"),
    "埠村": ("埠村", "埠村镇", "埠村街道", "埠村乡", "埠村公社"),
    "文祖": ("文祖", "文祖镇", "文祖街道", "文祖乡", "文祖公社"),
    "普集": ("普集", "普集镇", "普集街道", "普集乡", "普集公社"),
    "龙山": ("龙山", "龙山镇", "龙山街道", "龙山乡", "龙山公社", "历城县龙山镇"),
    "城子崖": ("城子崖", "城子崖遗址", "城子崖城址"),
    "焦家遗址": ("焦家遗址", "焦家", "焦家村遗址"),
    "西河遗址": ("西河遗址", "西河类型遗址"),
    "小荆山遗址": ("小荆山遗址", "小荆山"),
    "东平陵": ("东平陵", "平陵城", "东平陵故城", "东平陵城", "平陵故城", "汉东平陵", "平陵"),
    "相公庄": ("相公庄", "相公庄镇", "相公庄街道", "相公庄乡", "相公镇"),
    "枣园": ("枣园", "枣园镇", "枣园街道", "枣园乡"),
    "水寨": ("水寨", "水寨镇", "水寨乡", "水寨公社"),
    "辛寨": ("辛寨", "辛寨乡", "辛寨镇", "辛寨村", "辛家寨"),
    "垛庄": ("垛庄", "垛庄镇", "垛庄乡", "南垛庄"),
    "官庄": ("官庄", "官庄乡", "官庄镇", "官庄街道"),
    "高官寨": ("高官寨", "高官寨镇", "高官寨街道", "高官寨乡"),
    "白云湖": ("白云湖", "白云湖镇", "白云湖街道", "白云湖乡"),
    "芽庄湖": ("芽庄湖", "浒山泊", "芽庄"),
    "宁家埠": ("宁家埠", "宁家埠镇", "宁家埠街道", "宁家埠乡"),
    "圣井": ("圣井", "圣井镇", "圣井街道", "圣井乡"),
    "张乙郎庄": ("张乙郎庄", "张乙郎村", "张乙郎"),
    "大圣寺": ("大圣寺", "章丘大圣寺", "大圣寺遗址", "圣井大圣寺"),
    "双山": ("双山", "双山街道", "双山乡", "双山镇"),
    "曹范": ("曹范", "曹范镇", "曹范街道", "曹范乡", "北曹范", "南曹范"),
    "黄河镇": ("黄河镇", "黄河乡", "黄河街道"),
    "闫家峪": ("闫家峪", "阎家峪", "闫家峪乡", "阎家峪乡"),
    "旭升": ("旭升", "旭升乡"),
    "三德范": ("三德范", "三德范村", "三德范庄"),
    "朱家峪": ("朱家峪", "朱家峪村"),
    "张官村": ("张官村", "张官"),
    "东矾硫": ("东矾硫", "东矾硫村"),
    "青野": ("青野", "青野村", "东青野村", "西青野村"),
    "廉坡": ("廉坡", "廉坡村", "西廉坡", "东廉坡"),
    "绣江河": ("绣江河", "绣江"),
    "齐长城": ("齐长城", "古齐长城", "齐长城遗址"),
    # Expanded Zhangqiu mountains, ancient seats, sites, villages, springs, rivers, and passes
    "长白山": ("长白山", "长白山脉"),
    "锦阳关": ("锦阳关", "锦阳关遗址", "齐长城锦阳关"),
    "胡山": ("胡山", "胡山森林公园"),
    "危山": ("危山", "危山汉墓", "危山兵马俑", "危山风景区"),
    "洛庄": ("洛庄", "洛庄村", "洛庄汉墓", "洛庄汉王陵", "洛庄汉墓遗址"),
    "埠西": ("埠西", "埠西村"),
    "宁家埠遗址": ("宁家埠遗址", "宁家埠商周遗址"),
    "于家埠": ("于家埠", "于家埠村"),
    "马安": ("马安", "马安村"),
    "北毕": ("北毕", "北毕村"),
    "东姚庄": ("东姚庄", "东姚庄村", "东姚"),
    "三涧溪": ("三涧溪", "三涧溪村"),
    "七星台": ("七星台", "七星台景区", "七星台风景区"),
    "石门": ("石门", "石门村", "石门关"),
    "鸡爪顶": ("鸡爪顶", "鸡爪顶齐长城"),
    "三王峪": ("三王峪", "三王峪山水风景园"),
    "大寨": ("大寨", "南大寨", "南大寨村", "大寨村"),
    "石匣": ("石匣", "石匣村"),
    "高唐": ("高唐", "高唐城", "高唐故城", "高唐县故城", "汉高唐"),
    "朝阳": ("朝阳", "朝阳故城", "朝阳县故城", "汉朝阳"),
    "亭山": ("亭山", "亭山故城", "亭山县故城", "邢亭山"),
    "博平": ("博平", "博平村", "博平城", "博平故城"),
    "阳丘": ("阳丘", "阳丘故城", "阳丘城", "汉阳丘"),
    "东麻湾": ("东麻湾", "东麻湾泉群"),
    "西麻湾": ("西麻湾", "西麻湾泉群"),
    "墨泉": ("墨泉", "明水墨泉"),
    "梅花泉": ("梅花泉", "明水梅花泉"),
    "漱玉泉": ("漱玉泉", "明水漱玉泉"),
    "眼明泉": ("眼明泉", "眼明泉公园"),
    "净明泉": ("净明泉", "净明泉群"),
    "龙泉寺": ("龙泉寺", "明水龙泉寺"),
    "小清河": ("小清河", "小清河章丘段"),
    "巨野河": ("巨野河", "巨野河水系"),
    "绣源河": ("绣源河", "西巴漏河", "绣源河风景区"),
    "黄河": ("黄河", "黄河章丘段", "黄河故道"),
    "回村": ("回村", "绣惠镇回村", "回北村", "回南村", "回东村", "回西村"),
    "锦屏山": ("锦屏山", "锦屏山风景区", "锦屏山泰山行宫"),
    "武原河": ("武原河", "武源河"),
    "大冶": ("大冶", "大冶村", "大冶汉炉"),
    "天尊院": ("天尊院", "天尊院煤矿"),
    "东鹅庄": ("东鹅庄", "东鹅庄村", "鹅庄", "西鹅庄"),
    "黄石关": ("黄石关", "黄石关遗址"),
    "王白庄": ("王白庄", "王白庄村"),
    "柴家村": ("柴家村", "柴家"),
    "梭庄": ("梭庄", "梭庄村"),
    "山后寨": ("山后寨", "山后寨村", "山后寨乡"),
    "北门关": ("北门关", "北门关遗址"),
    "绣水村": ("绣水村", "绣水"),
    "西王黑": ("西王黑", "西王黑村"),
    "长城岭": ("长城岭", "齐长城岭"),
    "天门关": ("天门关", "天门关遗址"),
    "青石关": ("青石关", "青石关遗址"),
    "漯河": ("漯河", "獭水", "獭河"),
    "赭山": ("赭山", "赭山古村"),
    "金盘桥": ("金盘桥", "绣惠金盘桥"),
    "土鼓城": ("土鼓城", "土鼓故城", "土鼓城遗址"),
    "赵八洞": ("赵八洞", "赵八洞村", "赵八洞石窟"),
    "兴国寺": ("兴国寺", "曹范兴国寺", "三亭山兴国寺"),
    "朱公泉": ("朱公泉", "朱公泉村"),
    "小峨嵋山": ("小峨嵋山", "小峨眉山"),
    "东巴漏河": ("东巴漏河", "巴漏河"),
    "山头店": ("山头店", "山头店村"),
    "祖营坞": ("祖营坞", "祖营坞村"),
    "万山村": ("万山村", "万山"),
    "宋上庄": ("宋上庄", "宋上庄村"),
    "龙藏洞": ("龙藏洞", "龙藏洞遗址"),
    "永清寺": ("永清寺", "绣惠永清寺"),
    "徘徊村": ("徘徊村", "大徘徊", "小徘徊"),
    "茂李村": ("茂李村", "茂李庄"),
    "四界首": ("四界首", "四界首村"),
    "绿原村": ("绿原村", "绿原"),
    "王官庄遗址": ("王官庄遗址", "王官庄村", "王官庄"),
    "石峪寺": ("石峪寺", "石峪村"),
    "月宫村": ("月宫村", "月宫"),
    "查牙山": ("查牙山", "插牙山"),
    "明水湖": ("明水湖", "明水古城湖"),
}

# Person, lineage, firm, and cultural entity aliases (courtesy names, variant characters, shop brands).
ENTITY_IDENTITY_ALIASES: dict[str, tuple[str, ...]] = {
    "孟洛川": ("孟洛川", "孟雒川", "孟继笙"),
    "孟传珊": ("孟传珊", "矜恕堂"),
    "祥字号": ("祥字号", "旧军孟", "旧军孟氏", "瑞蚨祥", "谦祥益", "泉祥", "隆祥", "庆祥", "鸿记"),
    "高亦吾": ("高亦吾", "高盘之"),
    "李清照": ("李清照", "易安居士", "漱玉词"),
    "李格非": ("李格非", "李文叔"),
    "李开先": ("李开先", "中麓山人", "李中麓", "词山曲海"),
    "辛弃疾": ("辛弃疾", "辛幼安", "稼轩", "四风闸"),
    "辛氏三代": ("辛氏三代", "辛铸九", "辛葭舟", "辛锐", "辛曙明", "辛树声"),
    "三和堂": ("三和堂", "三合堂"),
    "太和堂": ("太和堂", "东矾硫太和堂"),
    "五音戏": ("五音戏", "肘鼓子", "章丘五音戏", "周姑子戏"),
    "芯子": ("芯子", "三德范芯子", "三德范扮玩", "抬芯子"),
    "章丘铁匠": ("章丘铁匠", "万盛炉", "铁匠之乡"),
}

# Thematic sub-feature expansions used ONLY when assembling topic packs (broader recall).
TOPIC_CLUSTER_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "明水": ("百脉泉", "东麻湾", "西麻湾", "墨泉", "梅花泉", "漱玉泉", "龙泉寺", "眼明泉", "净明泉", "金镜泉"),
    "百脉泉": ("东麻湾", "西麻湾", "墨泉", "梅花泉", "漱玉泉", "龙泉寺", "眼明泉", "净明泉", "明水"),
    "旧军": ("孟洛川", "孟雒川", "祥字号", "瑞蚨祥", "谦祥益", "矜恕堂", "进修堂", "旧东村", "旧西村", "万盛炉"),
    "绣惠": ("女郎山", "绣江河", "金盘桥", "大成殿", "三和堂", "半积堂", "绿原村"),
    "龙山": ("城子崖", "龙山文化", "黑陶", "蛋壳黑陶", "焦家遗址", "东平陵", "西河遗址"),
    "城子崖": ("龙山文化", "蛋壳黑陶", "吴金鼎", "李济", "梁思永", "傅斯年", "谭国", "谭子国", "岳石文化"),
    "齐长城": ("锦阳关", "青野", "石门", "鸡爪顶", "三王峪", "文祖", "垛庄", "闫家峪"),
    "煤矿": ("埠村煤矿", "文祖煤矿", "天尊院", "旭华", "利达煤矿", "炭矿", "郭恒祥"),
    "老字号": ("瑞蚨祥", "谦祥益", "太和堂", "三和堂", "半积堂", "德和栈", "黄家烤肉", "史家盐务", "金丰当"),
    "圣井": ("大圣寺", "张乙郎庄", "危山", "东姚庄"),
    "大圣寺": ("张乙郎庄", "圣井", "九龙灌沐", "西游取经壁画"),
}

_PLACE_TO_CANONICAL: dict[str, str] = {}
for _canon, _variants in CANONICAL_PLACE_ALIASES.items():
    for _v in _variants:
        _PLACE_TO_CANONICAL[_v] = _canon

_VILLAGE_SUFFIX_RE = re.compile(r"^(.{2,6}?)(?:街道办事处|街道|公社)$")


def normalize_place_name(raw_name: str) -> str:
    """Map an attested place string to its canonical Zhangqiu settlement/site identifier."""
    cleaned = raw_name.strip()
    if not cleaned:
        return cleaned
    if cleaned in _PLACE_TO_CANONICAL:
        return _PLACE_TO_CANONICAL[cleaned]
    m = _VILLAGE_SUFFIX_RE.match(cleaned)
    if m and m.group(1) in _PLACE_TO_CANONICAL:
        return _PLACE_TO_CANONICAL[m.group(1)]
    return cleaned


def canonicalize_places(place_names: list[str]) -> tuple[list[str], list[str]]:
    """Return (canonical_places, extra_search_aliases) preserving first-seen order."""
    canonical: list[str] = []
    seen_canon: set[str] = set()
    aliases: list[str] = []
    seen_alias: set[str] = set()
    raw_set = {p.strip() for p in place_names if isinstance(p, str) and p.strip()}

    for raw in place_names:
        if not isinstance(raw, str) or not raw.strip():
            continue
        canon = normalize_place_name(raw)
        if canon not in seen_canon:
            seen_canon.add(canon)
            canonical.append(canon)
        for variant in CANONICAL_PLACE_ALIASES.get(canon, ()):
            if variant not in raw_set and variant != canon and variant not in seen_alias:
                seen_alias.add(variant)
                aliases.append(variant)
    return canonical, aliases


def expand_topic_terms(query: str, *, include_thematic_cluster: bool = True) -> list[str]:
    """Expand a user topic string into canonical + historical/orthographic alias terms."""
    q = query.strip()
    if not q:
        return []
    expanded: list[str] = [q]
    seen: set[str] = {q}

    def _add(term: str) -> None:
        t = term.strip()
        if t and t not in seen:
            seen.add(t)
            expanded.append(t)

    canon_place = normalize_place_name(q)
    _add(canon_place)
    for v in CANONICAL_PLACE_ALIASES.get(canon_place, ()):
        _add(v)

    for group_head, variants in ENTITY_IDENTITY_ALIASES.items():
        if q == group_head or q in variants or any(v in q for v in variants if len(v) >= 2):
            _add(group_head)
            for v in variants:
                _add(v)

    if include_thematic_cluster:
        for cluster_key in (q, canon_place):
            for assoc in TOPIC_CLUSTER_EXPANSIONS.get(cluster_key, ()):
                _add(assoc)
        for cluster_key, assocs in TOPIC_CLUSTER_EXPANSIONS.items():
            if len(cluster_key) >= 2 and cluster_key in q:
                _add(cluster_key)
                for assoc in assocs:
                    _add(assoc)

    return expanded
