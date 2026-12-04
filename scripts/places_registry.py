#!/usr/bin/env python3
"""Canonical WGS84 places registry and gazetteer resolution for AI Zhangqiu."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from entity_aliases import CANONICAL_PLACE_ALIASES, normalize_place_name  # noqa: E402

ZHANGQIU_WGS84_BOUNDS = (117.15, 117.75, 36.35, 37.20)
ALLOWED_PRECISIONS = {"exact_site", "village_center", "township_center", "approximate_area"}
MACRO_UNPINNED_PLACES = frozenset({"章丘", "章丘县", "章丘市", "章丘区"})

_DEFAULT_EVIDENCE = "《章丘市地名志》（ZQ-S002）方位记述与公开行政区划/文保空间参考（WGS84）"
_ARCH_EVIDENCE = "《章丘文物汇考》（ZQ-S003）与《章丘市地名志》（ZQ-S002）遗址方位记述（WGS84）"
_SEAT_EVIDENCE = "《章丘县志（1992）》（ZQ-S001）建置沿革与《章丘市地名志》（ZQ-S002）故城方位（WGS84）"
_WATER_EVIDENCE = "《章丘市地名志》（ZQ-S002）自然地理实体与泉群水系记述（WGS84）"
_WALL_EVIDENCE = "《章丘文物汇考》（ZQ-S003）与《风雨齐长城》（ZQ-S042）齐长城章丘段关隘方位（WGS84）"


def _make_place(
    slug: str,
    name: str,
    category: str,
    township: str,
    lon: float,
    lat: float,
    precision: str,
    location_note: str,
    *,
    evidence: str = _DEFAULT_EVIDENCE,
    extra_aliases: tuple[str, ...] = (),
) -> tuple[str, dict[str, Any]]:
    aliases: list[str] = []
    seen: set[str] = set()
    for term in (name, *CANONICAL_PLACE_ALIASES.get(name, ()), *extra_aliases):
        cleaned = term.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            aliases.append(cleaned)
    record: dict[str, Any] = {
        "place_id": f"zq-place-{slug}",
        "name": name,
        "aliases": aliases,
        "category": category,
        "township": township,
        "coordinates": [round(float(lon), 5), round(float(lat), 5)],
        "crs": "WGS84",
        "precision": precision,
        "evidence": evidence,
        "location_note": location_note,
        "verification_status": "source_checked",
    }
    return name, record


_PLACE_SPECS: tuple[tuple[str, dict[str, Any]], ...] = (
    # --- 18 Modern Subdistricts & Towns (17 街道 + 1 镇) ---
    _make_place(
        "mingshui", "明水", "township", "明水街道", 117.5230, 36.7160, "township_center",
        "1958年起为章丘县（市、区）治所驻地，百脉泉群发源于此，素称“小泉城”。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "shuangshan", "双山", "township", "双山街道", 117.5080, 36.6660, "township_center",
        "位于明水主城南侧，21世纪后发展为章丘新政务中心与高校园区所在街道。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "zaoyuan", "枣园", "township", "枣园街道", 117.4200, 36.7460, "township_center",
        "位于明水西、龙山东之间，济青交通干道横贯，辖洛庄汉王陵等重要遗址。",
    ),
    _make_place(
        "longshan", "龙山", "township", "龙山街道", 117.3160, 36.7300, "township_center",
        "章丘西部历史文化重镇，历史上曾隶历城县，辖城子崖、东平陵、西河、焦家等大遗址群。",
    ),
    _make_place(
        "bucun", "埠村", "township", "埠村街道", 117.4580, 36.6150, "township_center",
        "章丘南部工矿与文化重镇，因九村合埠得名，素以近代煤矿及李开先故里东鹅庄著称。",
    ),
    _make_place(
        "shengjing", "圣井", "township", "圣井街道", 117.3620, 36.6740, "township_center",
        "位于章丘西南部、经十东路走廊，辖危山汉墓兵马俑及大圣寺、张乙郎庄等史迹。",
    ),
    _make_place(
        "puji", "普集", "township", "普集街道", 117.6120, 36.6850, "township_center",
        "位于章丘东部，东邻淄博周村，传统商贸与煤矿产区，辖天尊院、柴家、万山等村落。",
    ),
    _make_place(
        "xiuhui", "绣惠", "township", "绣惠街道", 117.4680, 36.7970, "township_center",
        "唐至1958年历时逾千年的章丘老县城驻地，紧邻女郎山与绣江河。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "xianggongzhuang", "相公庄", "township", "相公庄街道", 117.5960, 36.7560, "township_center",
        "章丘中东部重镇，古称崖镇，因元代名臣张养浩得名，辖梭庄、祖营坞等历史村落。",
    ),
    _make_place(
        "wenzu", "文祖", "township", "文祖街道", 117.5420, 36.6000, "township_center",
        "章丘东南部山丘重镇，南倚齐长城与锦屏山，辖三德范古村及东西青野等村。",
    ),
    _make_place(
        "guanzhuang", "官庄", "township", "官庄街道", 117.6380, 36.6180, "township_center",
        "章丘最东南端街道，东接淄博博山，辖朱家峪古村、胡山、东矾硫及原闫家峪片区。",
    ),
    _make_place(
        "gaoguanzhai", "高官寨", "township", "高官寨街道", 117.3050, 36.9920, "township_center",
        "章丘西北部黄河冲积平原农业街道，北临黄河，以高官寨甜瓜及沿黄聚落闻名。",
    ),
    _make_place(
        "baiyunhu", "白云湖", "township", "白云湖街道", 117.3340, 36.8750, "township_center",
        "章丘西北部湿地水乡，辖华北名湖白云湖（古刘郎中泊），绣江河汇流于此。",
    ),
    _make_place(
        "ningjiabu", "宁家埠", "township", "宁家埠街道", 117.4360, 36.8900, "township_center",
        "章丘北部平原街道，绣江河下游过境，辖宁家埠商周遗址及西王黑等村。",
    ),
    _make_place(
        "caofan", "曹范", "township", "曹范街道", 117.3460, 36.5780, "township_center",
        "章丘西南部山区街道，南依齐长城余脉，辖南北曹范及三亭山兴国寺古迹。",
    ),
    _make_place(
        "diaozhen", "刁镇", "township", "刁镇街道", 117.5350, 36.8650, "township_center",
        "章丘东北部工业与商贸大镇，由焦家、刁家合镇得名，今统筹旧军、辛寨等片区。",
    ),
    _make_place(
        "huanghezhen", "黄河镇", "township", "黄河街道", 117.4480, 37.0580, "township_center",
        "章丘最北端沿黄街道（原黄河乡/黄河镇），古高唐县故地与沿黄渡口分布带。",
    ),
    _make_place(
        "duozhuang", "垛庄", "township", "垛庄镇", 117.4550, 36.4950, "township_center",
        "章丘南部山区唯一建制镇，紧扼齐长城锦阳关、七星台及原旭升乡山地走廊。",
    ),

    # --- 5 Historic Merged Towns / Townships ---
    _make_place(
        "jiujun", "旧军", "historic_town", "刁镇街道", 117.5800, 36.8260, "village_center",
        "宋代清平军故治所在，明清至民国章丘商贸重镇、孟氏“祥字号”商帮发祥地（后并入刁镇）。",
    ),
    _make_place(
        "xinzhai", "辛寨", "historic_town", "刁镇街道", 117.6120, 36.8880, "village_center",
        "章丘东北部原辛寨镇驻地，近小清河与长白山北麓（后并入刁镇街道）。",
    ),
    _make_place(
        "shuizhai", "水寨", "historic_town", "黄河街道", 117.4920, 36.9600, "village_center",
        "章丘北部原水寨镇驻地，近绣江下游与城子庄“黄巾固”故址（后并入黄河街道）。",
    ),
    _make_place(
        "yanjiayu", "闫家峪", "historic_town", "官庄街道", 117.6120, 36.5400, "village_center",
        "章丘东南部原闫家峪乡驻地，毗邻齐长城北门关与赵八洞石窟（后并入官庄街道）。",
    ),
    _make_place(
        "xusheng", "旭升", "historic_town", "垛庄镇", 117.5200, 36.5120, "village_center",
        "章丘南部山区原旭升乡驻地，位于垛庄东侧山谷地带（后并入垛庄镇）。",
    ),

    # --- Ancient County / Kingdom Seats ---
    _make_place(
        "chengziya", "城子崖", "ancient_seat", "龙山街道", 117.3580, 36.7360, "exact_site",
        "武原河东岸台地，龙山文化命名遗址、岳石文化与周代谭国故城叠压所在地。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "dongpingling", "东平陵", "ancient_seat", "龙山街道", 117.3690, 36.7310, "exact_site",
        "战国齐平陵邑及西汉至晋济南国（郡）治所东平陵故城，汉代大型冶铁作坊遗址所在。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "gaotang", "高唐", "ancient_seat", "黄河街道", 117.4400, 37.0320, "approximate_area",
        "南北朝侨置及隋初高唐县故治片区，开皇十六年（596）改高唐县为章丘县。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "chaoyang", "朝阳", "ancient_seat", "刁镇街道", 117.5880, 36.9060, "approximate_area",
        "西汉至北朝朝阳县故城片区，位于章丘东北部小清河南岸一带。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "tingshan", "亭山", "ancient_seat", "宁家埠街道", 117.4020, 36.8350, "approximate_area",
        "隋唐亭山县（原平陵县析置）故城及邢亭山片区，唐元和年间省入章丘。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "nvlangshan", "女郎山", "ancient_seat", "绣惠街道", 117.4880, 36.7920, "exact_site",
        "古称章丘山，隋开皇十六年章丘县名所由及早期县治山麓，山巅存战国乐舞陶俑大墓。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "yangqiu", "阳丘", "ancient_seat", "宁家埠街道", 117.4560, 36.8580, "approximate_area",
        "西汉阳丘侯国及阳丘县故城片区，位于绣惠以北、宁家埠附近。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "boping", "博平", "ancient_seat", "普集街道", 117.6380, 36.7250, "village_center",
        "古代博平城/镇故址与今博平村一带，位于相公庄与普集东部交界处。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "tugucheng", "土鼓城", "ancient_seat", "龙山街道", 117.3380, 36.7060, "approximate_area",
        "西汉土鼓县故城遗址片区，位于今龙山与圣井交界附近。",
        evidence=_ARCH_EVIDENCE,
    ),

    # --- Major Archaeological Sites, Historic Villages, Mountains & Landmarks (>=55) ---
    _make_place(
        "jiaojia", "焦家遗址", "archaeological_site", "龙山街道", 117.3450, 36.7680, "exact_site",
        "龙山街道焦家村北，大汶口文化中晚期夯土城址、大型玉礼器墓葬与夯土祭祀遗存。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "xihe", "西河遗址", "archaeological_site", "龙山街道", 117.3350, 36.7400, "exact_site",
        "龙山街道西河村一带，距今约8400—7700年后李文化（西河类型）大型聚落遗址。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "xiaojingshan", "小荆山遗址", "archaeological_site", "刁镇街道", 117.5580, 36.8920, "exact_site",
        "刁镇小荆山南麓，后李文化半地穴房址与氏族公共墓地遗址。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "ningjiabu-site", "宁家埠遗址", "archaeological_site", "宁家埠街道", 117.4460, 36.8960, "exact_site",
        "宁家埠东北部商周时期大型城址/聚落与青铜器窖藏遗址。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "luozhuang", "洛庄", "archaeological_site", "枣园街道", 117.4160, 36.7180, "exact_site",
        "枣园街道洛庄村西，西汉吕王（或济北王）大型陪葬坑与乐器车马坑汉王陵遗址。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "weishan", "危山", "archaeological_site", "圣井街道", 117.3860, 36.6930, "exact_site",
        "圣井街道危山风景区，2002年发掘西汉彩绘兵马俑陪葬坑及汉墓群。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "sandefan", "三德范", "historic_village", "文祖街道", 117.5350, 36.6160, "village_center",
        "文祖街道中国传统村落，元明以来以“三德范芯子”扮玩及玄帝阁古建筑著称。",
    ),
    _make_place(
        "zhujiayu", "朱家峪", "historic_village", "官庄街道", 117.6120, 36.6320, "village_center",
        "官庄街道齐鲁第一古村，明洪武年间朱氏迁居建村，保存完整石屋古道与文昌阁。",
    ),
    _make_place(
        "zhangguancun", "张官村", "historic_village", "刁镇街道", 117.5560, 36.8420, "village_center",
        "刁镇南部传统名村，邻近旧军，有专志《锦山秀水嵌明珠——张官村》记述村史。",
    ),
    _make_place(
        "dongfanliu", "东矾硫", "historic_village", "官庄街道", 117.6550, 36.5880, "village_center",
        "官庄街道历史商村，明清以采煤冶铁及中医药老字号“太和堂”闻名。",
    ),
    _make_place(
        "qingye", "青野", "historic_village", "文祖街道", 117.5620, 36.5650, "village_center",
        "文祖街道东西青野村片区，紧邻齐长城古关隘，传统五音戏与农耕古村。",
    ),
    _make_place(
        "lianpo", "廉坡", "historic_village", "明水街道", 117.5030, 36.7420, "village_center",
        "明水与绣惠交界传统村落（含东西廉坡），近绣江河西岸。",
    ),
    _make_place(
        "buxi", "埠西", "historic_village", "埠村街道", 117.4450, 36.6180, "village_center",
        "埠村街道核心聚落之一，传统煤炭开采与矿工聚居村。",
    ),
    _make_place(
        "yujiabu", "于家埠", "historic_village", "明水街道", 117.5140, 36.7040, "village_center",
        "明水街道历史村落，毗邻明水老镇区与百脉泉下游。",
    ),
    _make_place(
        "maan", "马安", "historic_village", "埠村街道", 117.4360, 36.6050, "village_center",
        "埠村街道西南村落，近煤田采掘区与埠村古道。",
    ),
    _make_place(
        "beibi", "北毕", "historic_village", "绣惠街道", 117.4600, 36.8200, "village_center",
        "绣惠街道北部历史村落，地近绣惠老县城北郊。",
    ),
    _make_place(
        "dongyaozhuang", "东姚庄", "historic_village", "圣井街道", 117.3820, 36.6780, "village_center",
        "圣井街道东部村落，邻近危山与经十东路沿线。",
    ),
    _make_place(
        "sanjianxi", "三涧溪", "historic_village", "双山街道", 117.5320, 36.6780, "village_center",
        "双山街道代表性古村，由三溪交汇得名，明清古街与当代乡村振兴示范村。",
    ),
    _make_place(
        "zhangyilangzhuang", "张乙郎庄", "historic_village", "圣井街道", 117.3720, 36.6680, "village_center",
        "圣井街道传统村落，紧邻大圣寺古刹遗址。",
    ),
    _make_place(
        "dashengsi", "大圣寺", "heritage_site", "圣井街道", 117.3740, 36.6690, "exact_site",
        "圣井街道张乙郎庄大圣寺遗址，以壁画与明清佛教碑刻遗存著称。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "changbaishan", "长白山", "landmark", "相公庄街道", 117.6850, 36.7950, "approximate_area",
        "章丘东境与邹平交界名山，宋代范仲淹读书处与章丘东缘自然屏障。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "hushan", "胡山", "landmark", "官庄街道", 117.6520, 36.6350, "approximate_area",
        "官庄街道东部名山，山势雄奇，毗邻朱家峪与东矾硫。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "jinpingshan", "锦屏山", "landmark", "文祖街道", 117.5300, 36.6050, "exact_site",
        "文祖街道三德范西南名山，山巅建明清泰山行宫古建筑群。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "qixingtai", "七星台", "landmark", "垛庄镇", 117.4120, 36.4450, "exact_site",
        "垛庄镇南部齐长城主脊制高点，古齐国军事瞭望与历代星象观景名胜。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "sanwangyu", "三王峪", "landmark", "曹范街道", 117.3620, 36.5120, "approximate_area",
        "曹范与垛庄交界深山峡谷景区，多山泉溪流与齐长城支脉遗址。",
    ),
    _make_place(
        "dazhai", "大寨", "historic_village", "文祖街道", 117.5520, 36.5820, "village_center",
        "文祖街道南大寨村一带，山区传统聚落与梯田村落。",
    ),
    _make_place(
        "shixia", "石匣", "historic_village", "垛庄镇", 117.5150, 36.5020, "village_center",
        "垛庄镇东部石匣古村，以古戏台、传统章丘梆子民俗与山谷民居著称。",
    ),
    _make_place(
        "huicun", "回村", "historic_village", "绣惠街道", 117.4560, 36.7980, "village_center",
        "绣惠老城紧邻大村群（回东/西/南/北村），明清书院与士绅宗族聚居地。",
    ),
    _make_place(
        "daye", "大冶", "historic_village", "埠村街道", 117.4720, 36.6120, "village_center",
        "埠村街道大冶村，相传沿袭汉代冶铁炉址得名，近代矿冶手工业活跃。",
    ),
    _make_place(
        "tianzunyuan", "天尊院", "heritage_site", "普集街道", 117.5880, 36.6520, "exact_site",
        "普集与埠村交界天尊院古煤田与旭华煤矿核心区，近代章丘煤矿史重要节点。",
    ),
    _make_place(
        "dongezhuang", "东鹅庄", "historic_village", "埠村街道", 117.4520, 36.6360, "village_center",
        "埠村街道东鹅庄（明代号绿原），明代戏曲家李开先（中麓山人）故里及墓园所在。",
    ),
    _make_place(
        "wangbaizhuang", "王白庄", "historic_village", "绣惠街道", 117.4760, 36.8120, "village_center",
        "绣惠街道老城东北传统大村，章丘文史资料高频记载的农业与手工业村落。",
    ),
    _make_place(
        "chaijiacun", "柴家村", "historic_village", "普集街道", 117.6020, 36.6780, "village_center",
        "普集街道历史村落，邻近普集驻地与胶济铁路沿线。",
    ),
    _make_place(
        "suozhuang", "梭庄", "historic_village", "相公庄街道", 117.5840, 36.7480, "village_center",
        "相公庄街道历史村落，以手工纺织与传统乡绅文化闻名。",
    ),
    _make_place(
        "shanhouzhai", "山后寨", "historic_village", "圣井街道", 117.3460, 36.6450, "village_center",
        "圣井南部原山后寨乡驻地，邻近黄土崖汉画像石墓群。",
    ),
    _make_place(
        "xiushuicun", "绣水村", "historic_village", "明水街道", 117.5280, 36.7220, "village_center",
        "明水街道紧邻百脉泉与绣江河源头的古村落。",
    ),
    _make_place(
        "xiwanghei", "西王黑", "historic_village", "宁家埠街道", 117.4240, 36.8980, "village_center",
        "宁家埠街道传统大村，农业水利与乡土史料高频出现。",
    ),
    _make_place(
        "shantoudian", "山头店", "historic_village", "普集街道", 117.6180, 36.6620, "village_center",
        "普集街道南部古道驿店聚落。",
    ),
    _make_place(
        "zuyingwu", "祖营坞", "historic_village", "相公庄街道", 117.6240, 36.7680, "village_center",
        "相公庄街道东部近长白山古村，明清山乡坞堡形制聚落。",
    ),
    _make_place(
        "zheshan", "赭山", "landmark", "明水街道", 117.5080, 36.7580, "exact_site",
        "明水与绣惠交界赭石色孤峰，古章丘八景之一“锦川烟雨/赭山晴岚”相关地标。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "jinpanqiao", "金盘桥", "heritage_site", "绣惠街道", 117.4720, 36.7940, "exact_site",
        "绣惠老县城绣江河古桥，历代章丘城厢交通要冲。",
    ),
    _make_place(
        "yongqingsi", "永清寺", "heritage_site", "绣惠街道", 117.4700, 36.8010, "exact_site",
        "绣惠老城传统古刹，章丘地方志与民间掌故常见地标。",
    ),
    _make_place(
        "longzangdong", "龙藏洞", "heritage_site", "官庄街道", 117.6480, 36.5660, "exact_site",
        "官庄南部山崖溶洞摩崖遗迹，章丘南部宗教与避兵掌故地标。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "songshangzhuang", "宋上庄", "historic_village", "普集街道", 117.6220, 36.6950, "village_center",
        "普集街道历史村落，邻近胶济铁路与博平古道。",
    ),
    _make_place(
        "wanshancun", "万山村", "historic_village", "普集街道", 117.6060, 36.7050, "village_center",
        "普集街道北部传统村落，相传与古商道及民间工艺相关。",
    ),
    _make_place(
        "zhaobadong", "赵八洞", "heritage_site", "官庄街道", 117.6060, 36.5480, "exact_site",
        "官庄（原闫家峪）赵八洞村石窟摩崖造像群，明代以前宗教石刻遗存。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "xingguosi", "兴国寺", "heritage_site", "曹范街道", 117.3400, 36.5560, "exact_site",
        "曹范街道三亭山兴国寺古建筑与碑刻群。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "xiaoemeishan", "小峨嵋山", "archaeological_site", "明水街道", 117.5020, 36.7740, "exact_site",
        "明水北、绣惠南小峨嵋山，曾出土春秋时期青铜祭祀礼乐器群。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "paihuaicun", "徘徊村", "historic_village", "埠村街道", 117.4680, 36.5980, "village_center",
        "埠村街道大、小徘徊村，因山谷地形与民间掌故得名。",
    ),
    _make_place(
        "maolicun", "茂李村", "historic_village", "绣惠街道", 117.4820, 36.7840, "village_center",
        "绣惠街道茂李庄，以明清李氏宗祠建筑著称。",
    ),
    _make_place(
        "lvyuancun", "绿原村", "historic_village", "绣惠街道", 117.4740, 36.7860, "village_center",
        "章丘李开先“绿原”题咏与绣惠/埠村同名历史聚落地标。",
    ),
    _make_place(
        "wangguanzhuang-site", "王官庄遗址", "archaeological_site", "刁镇街道", 117.5220, 36.8760, "exact_site",
        "刁镇王官庄遗址，出土大汶口陶器及东魏畦蛮寺背光三尊石造像。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "shiyusi", "石峪寺", "heritage_site", "垛庄镇", 117.4420, 36.4780, "exact_site",
        "垛庄镇石峪村古刹遗址，南部山区古寺与抗战史迹交汇点。",
    ),
    _make_place(
        "yuegongcun", "月宫村", "historic_village", "埠村街道", 117.4820, 36.6060, "village_center",
        "埠村街道东南部传统村落，紧邻煤炭与陶瓷手工业带。",
    ),
    _make_place(
        "sijieshou", "四界首", "landmark", "垛庄镇", 117.4020, 36.4380, "exact_site",
        "垛庄南部齐长城沿线四县交界关隘，毗邻七星台。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "chayashan", "查牙山", "landmark", "埠村街道", 117.4920, 36.5880, "approximate_area",
        "埠村与文祖交界石灰岩奇峰，山麓多泉洞古迹。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "longquansi", "龙泉寺", "heritage_site", "明水街道", 117.5355, 36.7195, "exact_site",
        "明水百脉泉公园内始建于明代的古刹，与百脉泉、墨泉相映。",
    ),

    # --- Springs, Rivers, Lakes & Qi Great Wall Passes (>=25) ---
    _make_place(
        "baimaiquan", "百脉泉", "spring", "明水街道", 117.5360, 36.7190, "exact_site",
        "明水百脉泉群主泉，北魏《水经注》已有记载，与趵突泉齐名。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "dongmawan", "东麻湾", "spring", "明水街道", 117.5390, 36.7165, "exact_site",
        "明水城东大型泉池，绣江河重要源头泉群之一。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "ximawan", "西麻湾", "spring", "明水街道", 117.5260, 36.7175, "exact_site",
        "明水城西大型泉池，与东麻湾共构明水“家家泉水”格局。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "moquan", "墨泉", "spring", "明水街道", 117.5352, 36.7185, "exact_site",
        "百脉泉公园龙泉寺西南侧涌泉，泉水喷涌如墨玉，涌水量居明水诸泉前列。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "meihuaquan", "梅花泉", "spring", "明水街道", 117.5372, 36.7198, "exact_site",
        "百脉泉公园内五股泉眼呈梅花状喷涌的名泉。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "shuyuquan", "漱玉泉", "spring", "明水街道", 117.5365, 36.7182, "exact_site",
        "明水百脉泉群内纪念宋代词人李清照的漱玉泉景观节点。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "yanmingquan", "眼明泉", "spring", "明水街道", 117.5150, 36.7260, "exact_site",
        "明水西麻湾北侧眼明泉群，泉水清冽汇入绣江河西支。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "jingmingquan", "净明泉", "spring", "明水街道", 117.5210, 36.7225, "exact_site",
        "明水城区西部净明泉群，明水四大泉群之一。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "zhugongquan", "朱公泉", "spring", "文祖街道", 117.5480, 36.6120, "exact_site",
        "文祖街道东侧山麓名泉及朱公泉村，古为章丘南部饮水与景观名泉。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "xiujianghe", "绣江河", "river", "绣惠街道", 117.4820, 36.8150, "approximate_area",
        "发源于明水百脉泉群、北流经绣惠老城注入白云湖与小清河的章丘母亲河。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "xiaoqinghe", "小清河", "river", "高官寨街道", 117.4600, 36.9350, "approximate_area",
        "横贯章丘北部的古代漕运与排涝干河，承接绣江河、白云湖与巨野河来水东流入海。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "juyehe", "巨野河", "river", "龙山街道", 117.2720, 36.7750, "approximate_area",
        "章丘西部与历城交界南北向主干河道，发源于南部山区北入小清河。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "xiuyuanhe", "绣源河", "river", "双山街道", 117.4850, 36.6950, "approximate_area",
        "古称西巴漏河，发源于垛庄山区，北流经埠村、双山、枣园汇入白云湖。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "huanghe", "黄河", "river", "黄河街道", 117.3900, 37.0750, "approximate_area",
        "流经章丘最北界（高官寨、黄河街道北缘）的母亲河，清咸丰五年夺大清河道北徙形成现河段。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "wuyuanhe", "武原河", "river", "龙山街道", 117.3520, 36.7380, "approximate_area",
        "城子崖西侧南北向古河道，滋养西河、城子崖、焦家等史前至汉代遗址带。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "tahe", "漯河", "river", "刁镇街道", 117.5650, 36.8550, "approximate_area",
        "古称獭水，流经相公庄、旧军、刁镇北入小清河的东部干流。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "dongbalouhe", "东巴漏河", "river", "文祖街道", 117.5550, 36.6550, "approximate_area",
        "发源于文祖与垛庄南部山区、北流经普集西部汇入绣江水系的山溪河道。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "yazhuanghu", "芽庄湖", "lake", "宁家埠街道", 117.4120, 36.8720, "approximate_area",
        "古称浒山泊（亦作芽庄泊），位于白云湖东侧、宁家埠西部的历史湖泊洼地。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "mingshuihu", "明水湖", "lake", "明水街道", 117.5290, 36.7235, "exact_site",
        "明水百脉泉与绣江河交汇形成的水面景观区。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "qichangcheng", "齐长城", "fortification", "垛庄镇", 117.4650, 36.4450, "approximate_area",
        "始建于春秋战国时期的齐国南疆长城章丘段，西起黄石关、经锦阳关东达北门关。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "jinyangguan", "锦阳关", "pass", "垛庄镇", 117.4480, 36.4320, "exact_site",
        "齐长城章丘段最著名雄关，位于垛庄镇南缘，扼济莱南北古道咽喉。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "huangshiguan", "黄石关", "pass", "垛庄镇", 117.3650, 36.4450, "exact_site",
        "齐长城章丘西段重要关隘，位于垛庄西南山脊。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "beimenguan", "北门关", "pass", "官庄街道", 117.5650, 36.4760, "exact_site",
        "齐长城章丘东段要隘，位于文祖与官庄南部交界山脊。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "shimen", "石门", "pass", "文祖街道", 117.5350, 36.5250, "village_center",
        "文祖东南部石门关/石门村，扼齐长城北侧山区通道。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "jizhuading", "鸡爪顶", "pass", "垛庄镇", 117.5150, 36.4620, "exact_site",
        "文祖与垛庄南部齐长城主脊险峰，保留干垒石墙与烽燧遗存。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "changchengling", "长城岭", "pass", "垛庄镇", 117.4100, 36.4400, "exact_site",
        "垛庄镇南部七星台至锦阳关间齐长城主脊段。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "tianmenguan", "天门关", "pass", "垛庄镇", 117.3900, 36.4420, "exact_site",
        "齐长城垛庄西段关隘，紧邻七星台与长城岭。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "qingshiguan", "青石关", "pass", "官庄街道", 117.7350, 36.4700, "exact_site",
        "齐长城东延紧邻章丘官庄东南之莱芜—博山古道要隘，章丘长城文献常并叙。",
        evidence=_WALL_EVIDENCE,
    ),
    # --- Expanded Villages, Historic Towns & Landmarks from ZQ-S046..ZQ-S053 ---
    _make_place(
        "dangjia", "党家", "township", "枣园街道", 117.3950, 36.8050, "township_center",
        "原党家乡（1995年10月撤乡设镇，后并入枣园街道）驻地，章丘西北部交通与农业重镇。",
    ),
    _make_place(
        "xibajing", "西八井", "historic_village", "官庄街道", 117.6280, 36.5780, "village_center",
        "原阎家峪乡、今官庄街道深山石头古村，存清康熙龙王庙碑与1911年修井筑桥碑。",
    ),
    _make_place(
        "guojiazhuang", "郭家庄", "historic_village", "文祖街道", 117.5180, 36.5520, "village_center",
        "文祖街道传统古村，以清道光十二年（1832年）郭云修张氏巨石牌坊著称。",
    ),
    _make_place(
        "zhaizi", "寨子", "historic_village", "相公庄街道", 117.5620, 36.7720, "village_center",
        "相公庄街道古村，章丘末代进士、近代金融商界名流张肇全故居所在。",
    ),
    _make_place(
        "sangyuan", "桑园", "historic_village", "相公庄街道", 117.5480, 36.7660, "village_center",
        "相公庄街道古村，存高18.2米千年宋槐及清代翟中策、翟登峨父子双进士故居。",
    ),
    _make_place(
        "yangguanzhuang", "杨官庄", "historic_village", "普集街道", 117.6480, 36.7020, "village_center",
        "普集街道历史古村（旧称杨廓庄/颜郭庄），清嘉庆袭家大院与袭氏族约所在。",
    ),
    _make_place(
        "liutangkou", "柳塘口", "historic_village", "刁镇街道", 117.5950, 36.8920, "village_center",
        "原辛寨镇、今刁镇街道古村（旧称九江口），存纪氏宗祠及嘉庆十年纪昀题“九两之一”牌匾。",
    ),
    _make_place(
        "mingshancun", "明山村", "historic_village", "普集街道", 117.6320, 36.6620, "village_center",
        "原名孙官庄/孙官店村，1928年中共章丘早期建党活动及抗战清算租地史迹村。",
    ),
    _make_place(
        "muchangjian", "木厂涧", "landmark", "普集街道", 117.6050, 36.6480, "approximate_area",
        "普集南部煤炭产区，1928年天源公司靴筒地煤井（章丘炭矿工会）早期工运旧址。",
    ),
    _make_place(
        "changdaoguan", "常道观", "heritage_site", "埠村街道", 117.4530, 36.6310, "exact_site",
        "埠村东鹅庄始建于元代的“倒坐观”（坐南朝北老君殿），省级重点文物保护单位。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "mohuding", "沫湖顶", "landmark", "相公庄街道", 117.6350, 36.7850, "exact_site",
        "长白山主峰（摩诃峰，海拔826.8米），章丘东北与邹平交界制高点。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "hujiaan", "胡家岸", "landmark", "黄河街道", 117.3450, 37.0420, "exact_site",
        "章丘北部黄河干流胡家岸引黄闸与胡杨浮桥所在，系北境引黄灌溉与跨河通道枢纽。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "huangtuya", "黄土崖", "archaeological_site", "圣井街道", 117.3520, 36.6380, "exact_site",
        "圣井街道南部黄土崖汉画像石墓群遗址，紧邻山后寨与危山汉墓走廊。",
        evidence=_ARCH_EVIDENCE,
    ),
)

PLACES_REGISTRY: dict[str, dict[str, Any]] = dict(_PLACE_SPECS)
PLACES_BY_ID: dict[str, dict[str, Any]] = {rec["place_id"]: rec for rec in PLACES_REGISTRY.values()}

_ALIAS_TO_CANONICAL_NAME: dict[str, str] = {}
for _name, _rec in PLACES_REGISTRY.items():
    _ALIAS_TO_CANONICAL_NAME[_name] = _name
    for _al in _rec.get("aliases", ()):
        _ALIAS_TO_CANONICAL_NAME.setdefault(_al, _name)


def _clone_place(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "place_id": record["place_id"],
        "name": record["name"],
        "aliases": list(record.get("aliases") or [record["name"]]),
        "category": record.get("category") or "landmark",
        "township": record.get("township") or "",
        "coordinates": list(record["coordinates"]) if record.get("coordinates") is not None else None,
        "crs": record.get("crs"),
        "precision": record.get("precision"),
        "evidence": record.get("evidence"),
        "location_note": record.get("location_note") or "",
        "verification_status": record.get("verification_status") or "source_checked",
    }


def load_gazetteer_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    """Load overrides with the same checks as the programmatic merge entry point."""
    if not path.is_file():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return _normalize_overrides(records)


def _normalize_overrides(
    gazetteer_overrides: dict[str, dict[str, Any]] | list[dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    if not gazetteer_overrides:
        return indexed
    items = gazetteer_overrides.values() if isinstance(gazetteer_overrides, dict) else gazetteer_overrides
    for record in items:
        if not isinstance(record, dict) or not all(isinstance(record.get(k), str) and record[k].strip()
                                                   for k in ("name", "place_id")):
            raise ValueError("gazetteer record requires a name and place_id")
        name, pid = record["name"], record["place_id"]
        if pid in PLACES_BY_ID and normalize_place_name(name) != PLACES_BY_ID[pid]["name"]:
            raise ValueError(f"gazetteer place_id belongs to another place: {pid}")
        if pid in by_id and by_id[pid] != record:
            raise ValueError(f"conflicting gazetteer place_id: {pid}")
        by_id[pid] = record
        coords = record.get("coordinates")
        if coords is not None:
            west, east, south, north = ZHANGQIU_WGS84_BOUNDS
            if (not isinstance(coords, list) or len(coords) != 2 or any(type(v) not in (float, int) for v in coords)
                    or not (west <= coords[0] <= east and south <= coords[1] <= north)
                    or record.get("crs") != "WGS84" or record.get("precision") not in ALLOWED_PRECISIONS
                    or not isinstance(record.get("evidence"), str) or not record["evidence"].strip()):
                raise ValueError(f"{name}: coordinates require in-bounds WGS84 [lon, lat], precision and evidence")
        aliases = record.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(a, str) or not a.strip() for a in aliases):
            raise ValueError(f"{name}: invalid gazetteer aliases")
        for alias in (name, *aliases):
            registered = _ALIAS_TO_CANONICAL_NAME.get(alias)
            if registered and PLACES_REGISTRY[registered]["place_id"] != pid:
                raise ValueError(f"gazetteer name belongs to another place: {alias}")
            if alias in indexed and indexed[alias]["place_id"] != pid:
                raise ValueError(f"ambiguous gazetteer name: {alias}")
            indexed[alias] = record
    return indexed


def resolve_place(
    raw_name: str,
    *,
    gazetteer_overrides: dict[str, dict[str, Any]] | list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Resolve a single attested place name to a WGS84 place object (macro '章丘' returns None)."""
    return _resolve_indexed(raw_name, _normalize_overrides(gazetteer_overrides))


def _resolve_indexed(raw_name: str, override_index: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(raw_name, str):
        return None
    cleaned = raw_name.strip()
    if not cleaned or cleaned in MACRO_UNPINNED_PLACES:
        return None
    canon = normalize_place_name(cleaned)
    if canon in MACRO_UNPINNED_PLACES:
        return None

    for cand in (cleaned, canon):
        if cand in override_index:
            return _clone_place(override_index[cand])

    for cand in (canon, cleaned):
        if cand in PLACES_REGISTRY:
            return _clone_place(PLACES_REGISTRY[cand])
        mapped = _ALIAS_TO_CANONICAL_NAME.get(cand)
        if mapped and mapped in PLACES_REGISTRY:
            return _clone_place(PLACES_REGISTRY[mapped])
    return None


def resolve_entry_places(
    place_names: list[str] | None,
    canonical_places: list[str] | None = None,
    gazetteer_overrides: dict[str, dict[str, Any]] | list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Resolve entry place strings into deduplicated WGS84 place objects preserving first-seen order."""
    override_index = _normalize_overrides(gazetteer_overrides)
    resolved: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    candidates: list[str] = []
    for group in (canonical_places or (), place_names or ()):
        if isinstance(group, list) or isinstance(group, tuple):
            for item in group:
                if isinstance(item, str) and item.strip():
                    candidates.append(item.strip())

    for cand in candidates:
        place = _resolve_indexed(cand, override_index)
        if place is None:
            continue
        pid = place["place_id"]
        if pid not in seen_ids:
            seen_ids.add(pid)
            resolved.append(place)
    return resolved


def export_gazetteer_jsonl(output_path: Path) -> int:
    """Export all PLACES_REGISTRY records as deterministic UTF-8 JSONL."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(_clone_place(rec), ensure_ascii=False)
        for rec in PLACES_REGISTRY.values()
    ]
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export",
        type=Path,
        default=SCRIPT_DIR.parent / "data" / "private" / "places_gazetteer.jsonl",
        help="Export places registry to a JSONL gazetteer file",
    )
    args = parser.parse_args(argv)
    count = export_gazetteer_jsonl(args.export)
    print(f"Exported {count} Zhangqiu places -> {args.export}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
