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
    "绣惠": ("绣惠", "绣惠镇", "绣惠街道", "绣惠乡", "绣惠公社", "章丘城", "旧章丘城", "章丘老城", "老县城"),
    "女郎山": ("女郎山", "女郎山战国墓", "女郎山遗址"),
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
    "东平陵": ("东平陵", "平陵城", "东平陵故城", "东平陵城", "平陵故城", "汉东平陵"),
    "相公庄": ("相公庄", "相公庄镇", "相公庄街道", "相公庄乡", "相公镇"),
    "枣园": ("枣园", "枣园镇", "枣园街道", "枣园乡"),
    "水寨": ("水寨", "水寨镇", "水寨乡", "水寨公社"),
    "辛寨": ("辛寨", "辛寨乡", "辛寨镇", "辛寨村", "辛家寨"),
    "垛庄": ("垛庄", "垛庄镇", "垛庄乡"),
    "官庄": ("官庄", "官庄乡", "官庄镇", "官庄街道"),
    "高官寨": ("高官寨", "高官寨镇", "高官寨街道", "高官寨乡"),
    "白云湖": ("白云湖", "白云湖镇", "白云湖街道", "白云湖乡"),
    "芽庄湖": ("芽庄湖", "浒山泊", "芽庄"),
    "宁家埠": ("宁家埠", "宁家埠镇", "宁家埠街道", "宁家埠乡"),
    "圣井": ("圣井", "圣井镇", "圣井街道", "圣井乡"),
    "双山": ("双山", "双山街道", "双山乡", "双山镇"),
    "曹范": ("曹范", "曹范镇", "曹范街道", "曹范乡", "北曹范", "南曹范"),
    "黄河镇": ("黄河镇", "黄河乡", "黄河街道"),
    "闫家峪": ("闫家峪", "阎家峪", "闫家峪乡", "阎家峪乡"),
    "旭升": ("旭升", "旭升乡"),
    "三德范": ("三德范", "三德范村", "三德范庄"),
    "朱家峪": ("朱家峪", "朱家峪村"),
    "张官村": ("张官村", "张官"),
    "东矾硫": ("东矾硫", "东矾硫村"),
    "青野": ("青野", "青野村"),
    "廉坡": ("廉坡", "廉坡村", "西廉坡", "东廉坡"),
    "绣江河": ("绣江河", "绣江"),
    "齐长城": ("齐长城", "古齐长城", "齐长城遗址"),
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
