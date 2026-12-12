#!/usr/bin/env python3
"""Canonical WGS84 places registry and gazetteer resolution for AI Zhangqiu."""
from __future__ import annotations

import argparse
import json
import math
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
DEFAULT_TOWNSHIPS_GEOJSON = SCRIPT_DIR.parent / "site" / "layers" / "zhangqiu_townships.geojson"
DISTRICT_TOLERANCE_KM = 2.0
_REF_LAT_RAD = math.radians(36.72)
_METERS_PER_DEG_LON = 111320.0 * math.cos(_REF_LAT_RAD)
_METERS_PER_DEG_LAT = 110574.0

OUTSIDE_DISTRICT_ALLOWED: dict[str, str] = {
    "zq-place-jinyangguan": "齐长城关隘，位于章丘南界线",
    "zq-place-huangshiguan": "齐长城关隘，位于章丘东南界线",
    "zq-place-jizhuading": "齐长城主脊峰点，位于章丘南界线",
    "zq-place-tianmenguan": "齐长城关隘，位于章丘南界线",
    "zq-place-qingshiguan": "齐长城东延关隘参照点，位于章丘东界外莱芜—博山古道",
    "zq-place-sijieshou": "四界交汇峰，齐长城入章丘西端起点",
    "zq-place-chaoyang": "西汉至北朝朝阳故城历史参照点，在今邹平魏桥甜水庄西（osm:node/9791310037）",
    "zq-place-gaotang": "待核：刘宋侨置高唐县黄巾固故址，位于原水寨北沿黄一带（暂无OSM独立节点）",
    "zq-place-hujiaan": "胡家岸引黄闸（osm:node/9584290987），位于高官寨西端沿黄突出部，在简化镇街边界之外、实测区界之内",
}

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
        "位于明水主城南侧，21世纪后发展为章丘新政务中心与高校园区所在街道，含原旭升乡及马安、三涧溪等片区。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "zaoyuan", "枣园", "township", "枣园街道", 117.4200, 36.7460, "township_center",
        "位于明水西、龙山东之间，济青交通干道横贯，辖洛庄汉王陵及原党家镇片区。",
    ),
    _make_place(
        "longshan", "龙山", "township", "龙山街道", 117.3160, 36.7300, "township_center",
        "章丘西部历史文化重镇，历史上曾隶历城县，辖城子崖、东平陵、西河、焦家等大遗址群。",
    ),
    _make_place(
        "bucun", "埠村", "township", "埠村街道", 117.4580, 36.6150, "township_center",
        "章丘南部工矿与文化重镇（1945—1953年曾为章丘县治），因九村合埠得名，素以近代煤矿及李开先故里东鹅庄著称。",
    ),
    _make_place(
        "shengjing", "圣井", "township", "圣井街道", 117.3620, 36.6740, "township_center",
        "位于章丘西南部、经十东路走廊，辖危山汉墓兵马俑及大圣寺、张乙郎庄等史迹。",
    ),
    _make_place(
        "puji", "普集", "township", "普集街道", 117.6460, 36.7060, "township_center",
        "位于章丘东部，东邻淄博周村，传统商贸与煤矿产区，辖博平、天尊院、柴家、杨官庄等村落。",
    ),
    _make_place(
        "xiuhui", "绣惠", "township", "绣惠街道", 117.4840, 36.8120, "township_center",
        "北齐天保七年（556）自黄巾固迁高唐县治于女郎山南筑旧章丘城，隋开皇十六年（596，一作十八年）改名章丘县，迄1958年历时逾1400年之老县城驻地。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "xianggongzhuang", "相公庄", "township", "相公庄街道", 117.5960, 36.7560, "township_center",
        "章丘中东部重镇，古称崖镇，因元代名臣张养浩得名，辖梭庄、祖营坞等历史村落。",
    ),
    _make_place(
        "wenzu", "文祖", "township", "文祖街道", 117.5420, 36.6000, "township_center",
        "章丘东南部山丘重镇，南倚齐长城锦阳关与锦屏山，辖三德范古村及东西青野等村。",
    ),
    _make_place(
        "guanzhuang", "官庄", "township", "官庄街道", 117.6380, 36.6180, "township_center",
        "章丘最东南端街道，东接淄博博山，辖朱家峪古村、胡山、东矾硫及原闫家峪（黄石关、赵八洞）片区。",
    ),
    _make_place(
        "gaoguanzhai", "高官寨", "township", "高官寨街道", 117.3350, 36.9780, "township_center",
        "章丘西北部黄河冲积平原街道，北以大沙溜邻黄河街道、东隔小清河望水寨、东南接白云湖，以甜瓜与沿黄聚落闻名。",
    ),
    _make_place(
        "baiyunhu", "白云湖", "township", "白云湖街道", 117.3620, 36.8820, "township_center",
        "章丘西北部湿地水乡，辖华北名湖白云湖（古刘郎中泊），绣江河与绣源河汇流于此。",
    ),
    _make_place(
        "ningjiabu", "宁家埠", "township", "宁家埠街道", 117.4380, 36.8750, "township_center",
        "明水西北约15公里平原街道，西北邻白云湖、东邻绣惠，绣江河下游过境，辖宁家埠商周遗址及西王黑等村。",
    ),
    _make_place(
        "caofan", "曹范", "township", "曹范街道", 117.3460, 36.5780, "township_center",
        "章丘西南部山区街道，南依齐长城余脉，辖南北曹范、于家埠及叶亭山（三亭山）兴国寺、隋唐亭山故城遗址。",
    ),
    _make_place(
        "diaozhen", "刁镇", "township", "刁镇街道", 117.5350, 36.8650, "township_center",
        "章丘东北部工业与商贸大镇，由焦家、刁家合镇得名，今统筹原旧军、辛寨、水寨等片区。",
    ),
    _make_place(
        "huanghezhen", "黄河镇", "township", "黄河街道", 117.3550, 37.0750, "township_center",
        "章丘最北端沿黄街道（原黄河乡/黄河镇，驻吕家寨），西北濒黄河、南以大沙溜邻高官寨，含胡家岸等沿黄引黄枢纽。",
    ),
    _make_place(
        "duozhuang", "垛庄", "township", "垛庄镇", 117.4450, 36.5120, "township_center",
        "章丘南部山区唯一建制镇，紧扼齐长城四界首、七星台、鸡爪顶、天门关、北门关等南山山地走廊。",
    ),

    # --- 5 Historic Merged Towns / Townships ---
    _make_place(
        "jiujun", "旧军", "historic_town", "刁镇街道", 117.5800, 36.8260, "village_center",
        "宋代清平军故治关联重镇（1006年置清平军，一作1070年移治旧军），明清至民国章丘商贸重镇、孟氏“祥字号”商帮发祥地（后并入刁镇）。",
    ),
    _make_place(
        "xinzhai", "辛寨", "historic_town", "刁镇街道", 117.6120, 36.8880, "village_center",
        "章丘东北部原辛寨镇驻地，西邻水寨、南连刁镇、东北接邹平（后并入刁镇街道）。",
    ),
    _make_place(
        "shuizhai", "水寨", "historic_town", "刁镇街道", 117.4680, 36.9600, "village_center",
        "章丘北部原水寨镇驻地，西隔小清河望高官寨、近城子庄“黄巾固”故址（2020年并入刁镇街道）。",
    ),
    _make_place(
        "yanjiayu", "闫家峪", "historic_town", "官庄街道", 117.6120, 36.5400, "village_center",
        "章丘东南部原闫家峪乡驻地，毗邻齐长城黄石关与赵八洞石窟（后并入官庄街道）。",
    ),
    _make_place(
        "xusheng", "旭升", "historic_town", "双山街道", 117.5180, 36.6420, "village_center",
        "原旭升乡驻地，北界明水、西连埠村、南接文祖、东邻官庄，位于济王路与明莱路交汇西南侧（后并入双山街道）。",
    ),

    # --- Ancient County / Kingdom Seats ---
    _make_place(
        "chengziya", "城子崖", "ancient_seat", "龙山街道", 117.3580, 36.7360, "exact_site",
        "武原河东岸台地，龙山文化命名遗址、岳石文化与周代（春秋）三叠夯土城址，文献多与谭国故城关联考辨（见ZQ-CL-039）。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "dongpingling", "东平陵", "ancient_seat", "龙山街道", 117.3720, 36.7480, "exact_site",
        "城子崖东北约2公里（阎家村北），战国齐平陵邑及西汉至晋济南国（郡）治所东平陵故城，汉代大型冶铁作坊遗址所在。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "gaotang", "高唐", "ancient_seat", "刁镇街道", 117.4560, 36.9660, "approximate_area",
        "刘宋侨置高唐县，寄治黄巾固城（原水寨镇城子庄，2020年并入刁镇街道），北齐天保七年（556）南迁女郎山南筑城。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "chaoyang", "朝阳", "ancient_seat", "刁镇街道", 117.5880, 36.9060, "approximate_area",
        "西汉至北朝朝阳县历史关联片区（故城遗址在章丘刁镇北邻邹平魏桥甜水庄西魏王城）。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "tingshan", "亭山", "ancient_seat", "曹范街道", 117.3720, 36.5980, "approximate_area",
        "隋开皇六年（586）改卫国县置亭山县，迁治今曹范街道三亭山（邢、叶、郝亭山，曹范东北3.2公里），唐元和十五年省入章丘。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "nvlangshan", "女郎山", "ancient_seat", "绣惠街道", 117.4860, 36.8260, "exact_site",
        "古称章丘山，位于绣惠旧章丘城正北约1.5公里，隋开皇十六年（596，一作十八年）章丘县名所由，山巅存战国乐舞陶俑大墓。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "yangqiu", "阳丘", "ancient_seat", "绣惠街道", 117.4820, 36.8420, "approximate_area",
        "西汉阳丘侯国及阳丘县故城片区，位于绣惠街道回村（古迴军镇，旧章丘县城北七里）。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "boping", "博平", "ancient_seat", "普集街道", 117.6100, 36.7280, "village_center",
        "南北朝侨置博平县寄治及今博平村，位于普集街道驻地西北4公里、东巴漏河北岸。",
        evidence=_SEAT_EVIDENCE,
    ),
    _make_place(
        "tugucheng", "土鼓城", "ancient_seat", "明水街道", 117.5180, 36.7140, "approximate_area",
        "西汉土鼓县故城（方志考在今明水驻地一带；刘宋复置时东迁今淄川/周村鼓城村）。",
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
        "xiaojingshan", "小荆山遗址", "archaeological_site", "刁镇街道", 117.5326, 36.8452, "exact_site",
        "刁镇茄庄村南、小荆山北麓后李文化半地穴房址与氏族公共墓地遗址（国保实测坐标）。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "ningjiabu-site", "宁家埠遗址", "archaeological_site", "宁家埠街道", 117.4460, 36.8840, "exact_site",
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
        "yujiabu", "于家埠", "historic_village", "曹范街道", 117.3510, 36.5820, "village_center",
        "曹范街道驻地东北0.5公里于家埠村，2012年发掘汉代墓葬群所在（见ZQ-CL-102）。",
    ),
    _make_place(
        "maan", "马安", "historic_village", "双山街道", 117.4960, 36.6960, "village_center",
        "明水西南3公里双山街道马安庄，马安遗址所在（见ZQ-CL-102）。",
    ),
    _make_place(
        "beibi", "北毕", "historic_village", "绣惠街道", 117.4720, 36.8320, "village_center",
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
        "qixingtai", "七星台", "landmark", "垛庄镇", 117.3680, 36.4560, "exact_site",
        "垛庄西南长城岭齐长城主脊制高点，古齐国军事瞭望与历代星象观景名胜。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "sanwangyu", "三王峪", "landmark", "曹范街道", 117.3520, 36.5260, "approximate_area",
        "曹范与垛庄交界深山峡谷景区，多山泉溪流与齐长城支脉遗址。",
    ),
    _make_place(
        "dazhai", "大寨", "historic_village", "文祖街道", 117.5520, 36.5820, "village_center",
        "文祖街道南大寨村一带，山区传统聚落与梯田村落。",
    ),
    _make_place(
        "shixia", "石匣", "historic_village", "官庄街道", 117.6480, 36.5060, "village_center",
        "原阎家峪乡、今官庄街道东南深山古村（第5批中国传统村落，省级非遗章丘梆子发源地与“过半年”古戏节俗所在，注意与垛庄镇东北石匣庄区分）。",
    ),
    _make_place(
        "huicun", "回村", "historic_village", "绣惠街道", 117.4800, 36.8400, "village_center",
        "绣惠旧城北七里传统大村群（回东/西/南/北村），西汉阳丘县（迴军镇）故址所在。",
    ),
    _make_place(
        "daye", "大冶", "historic_village", "埠村街道", 117.4720, 36.6120, "village_center",
        "埠村街道大冶村，相传沿袭汉代冶铁炉址得名，近代矿冶手工业活跃。",
    ),
    _make_place(
        "tianzunyuan", "天尊院", "heritage_site", "普集街道", 117.5960, 36.6820, "exact_site",
        "普集西部天尊院古煤田与旭华煤矿核心区，近代章丘煤矿史重要节点。",
    ),
    _make_place(
        "dongezhuang", "东鹅庄", "historic_village", "埠村街道", 117.4520, 36.6360, "village_center",
        "埠村街道东鹅庄（古名绿原村/绿源村，见ZQ-CL-124），明代戏曲家李开先（中麓山人）故里及墓园所在。",
    ),
    _make_place(
        "wangbaizhuang", "王白庄", "historic_village", "绣惠街道", 117.4960, 36.8220, "village_center",
        "绣惠街道老城东北传统大村，章丘文史资料高频记载的农业与手工业村落。",
    ),
    _make_place(
        "chaijiacun", "柴家村", "historic_village", "普集街道", 117.6320, 36.6960, "village_center",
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
        "xiwanghei", "西王黑", "historic_village", "宁家埠街道", 117.4280, 36.8880, "village_center",
        "宁家埠街道传统大村，农业水利与乡土史料高频出现。",
    ),
    _make_place(
        "shantoudian", "山头店", "historic_village", "普集街道", 117.6240, 36.6800, "village_center",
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
        "jinpanqiao", "金盘桥", "heritage_site", "绣惠街道", 117.4840, 36.8080, "exact_site",
        "绣惠老县城绣江河古桥，历代章丘城厢交通要冲。",
    ),
    _make_place(
        "yongqingsi", "永清寺", "heritage_site", "绣惠街道", 117.4850, 36.8150, "exact_site",
        "绣惠老城传统古刹，章丘地方志与民间掌故常见地标。",
    ),
    _make_place(
        "longzangdong", "龙藏洞", "heritage_site", "官庄街道", 117.6480, 36.5660, "exact_site",
        "官庄南部山崖溶洞摩崖遗迹，章丘南部宗教与避兵掌故地标。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "songshangzhuang", "宋上庄", "historic_village", "普集街道", 117.6420, 36.7160, "village_center",
        "普集街道历史村落，邻近胶济铁路与博平古道。",
    ),
    _make_place(
        "wanshancun", "万山村", "historic_village", "普集街道", 117.6260, 36.7200, "village_center",
        "普集街道北部传统村落，相传与古商道及民间工艺相关。",
    ),
    _make_place(
        "zhaobadong", "赵八洞", "heritage_site", "官庄街道", 117.6180, 36.5480, "exact_site",
        "官庄（原闫家峪）赵八洞村石窟摩崖造像群，明代以前宗教石刻遗存。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "xingguosi", "兴国寺", "heritage_site", "曹范街道", 117.3400, 36.5560, "exact_site",
        "曹范街道叶亭山村东（三亭山片区）兴国寺古建筑与碑刻群（见ZQ-CL-105）。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "xiaoemeishan", "小峨嵋山", "archaeological_site", "明水街道", 117.5380, 36.7120, "exact_site",
        "明水以东绣水村南（今桃花山公园，西对西麻湾），曾出土春秋时期青铜祭祀礼乐器群。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "paihuaicun", "徘徊村", "historic_village", "埠村街道", 117.4680, 36.5980, "village_center",
        "埠村街道大、小徘徊村，因山谷地形与民间掌故得名。",
    ),
    _make_place(
        "maolicun", "茂李村", "historic_village", "绣惠街道", 117.4920, 36.7940, "village_center",
        "绣惠街道茂李庄，以明清李氏宗祠建筑著称。",
    ),
    _make_place(
        "wangguanzhuang-site", "王官庄遗址", "archaeological_site", "刁镇街道", 117.5220, 36.8760, "exact_site",
        "刁镇王官庄遗址，出土大汶口陶器及东魏畦蛮寺背光三尊石造像。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "shiyusi", "石峪寺", "heritage_site", "垛庄镇", 117.4380, 36.4820, "exact_site",
        "垛庄镇石峪村古刹遗址，南部山区古寺与抗战史迹交汇点。",
    ),
    _make_place(
        "yuegongcun", "月宫村", "historic_village", "埠村街道", 117.4820, 36.6060, "village_center",
        "埠村街道东南部传统村落，紧邻煤炭与陶瓷手工业带。",
    ),
    _make_place(
        "sijieshou", "四界首", "landmark", "垛庄镇", 117.3450, 36.4620, "exact_site",
        "章丘、历城、泰安、莱芜四界交汇峰，齐长城入章丘西端起点。",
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
        "xiaoqinghe", "小清河", "river", "高官寨街道", 117.3850, 36.9680, "approximate_area",
        "横贯章丘北部的古代漕运与排涝干河，西隔高官寨、东望水寨，承接绣江河、白云湖与巨野河来水东流入海。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "juyehe", "巨野河", "river", "龙山街道", 117.34025, 36.74681, "approximate_area",
        "章丘西部与历城交界南北向主干河道，经龙山街道杜张水库北入小清河。",
        evidence="OpenStreetMap (osm:way/671189827) 巨野河龙山—杜张水库段及《章丘市地名志》（ZQ-S002）（WGS84）",
    ),
    _make_place(
        "xiuyuanhe", "绣源河", "river", "双山街道", 117.4850, 36.6950, "approximate_area",
        "古称西巴漏河，发源于垛庄山区，北流经埠村、双山、枣园汇入白云湖。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "huanghe", "黄河", "river", "黄河街道", 117.3650, 37.0820, "approximate_area",
        "流经章丘最北界（高官寨、黄河街道北缘）的母亲河，清咸丰五年夺大清河道北徙形成现河段。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "wuyuanhe", "武原河", "river", "龙山街道", 117.3520, 36.7380, "approximate_area",
        "城子崖西侧南北向古河道，滋养西河、城子崖、焦家等史前至汉代遗址带。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "tahe", "漯河", "river", "刁镇街道", 117.5850, 36.8750, "approximate_area",
        "古称獭水，上接东巴漏河，流经相公庄、旧军、刁镇东北注入芽庄湖。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "dongbalouhe", "东巴漏河", "river", "文祖街道", 117.5480, 36.6180, "approximate_area",
        "发源于文祖与垛庄南部山区、北流经普集博平南侧于龙湾头下接漯河的山溪干流。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "yazhuanghu", "芽庄湖", "lake", "刁镇街道", 117.58000, 36.87800, "approximate_area",
        "古称浒山泊（獭水汇潴），位于明水东北约20公里、刁镇东部与邹平交界之漯河尾闾洼地。",
        evidence="OpenStreetMap (osm:way/1026856576) 芽庄湖水体及《章丘市地名志》（ZQ-S002）（WGS84）",
    ),
    _make_place(
        "mingshuihu", "明水湖", "lake", "明水街道", 117.5290, 36.7235, "exact_site",
        "明水百脉泉与绣江河交汇形成的水面景观区。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "qichangcheng", "齐长城", "fortification", "垛庄镇", 117.4660, 36.4680, "approximate_area",
        "始建于春秋战国时期的齐国南疆长城章丘段，西起四界首，经七星台、长城岭、鸡爪顶、天门关、北门关、锦阳关，东达官庄黄石关。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "jinyangguan", "锦阳关", "pass", "文祖街道", 117.5220, 36.5060, "exact_site",
        "齐长城章丘段最著名雄关，位于文祖街道三槐树村南（明水正南约23公里），扼济莱南北古道咽喉。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "huangshiguan", "黄石关", "pass", "官庄街道", 117.6280, 36.4920, "exact_site",
        "齐长城章丘东段要隘，位于官庄（原阎家峪）三台村南1公里，南通莱芜茶叶口上王庄。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "beimenguan", "北门关", "pass", "垛庄镇", 117.4660, 36.4620, "exact_site",
        "齐长城章丘中段关隘，位于垛庄桥子村东南与莱芜鹿野交界山口（09公路所占），东北距锦阳关约4.5公里。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "shimen", "石门", "pass", "垛庄镇", 117.3880, 36.4960, "village_center",
        "垛庄西约8.5公里石门山关口（兼注官庄街道原石门官庄迁建渊源）。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "jizhuading", "鸡爪顶", "pass", "垛庄镇", 117.4080, 36.4500, "exact_site",
        "垛庄西南约8公里齐长城主脊险峰，西接三平山、东向天门关，保留干垒石墙与烽燧遗存。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "changchengling", "长城岭", "pass", "垛庄镇", 117.3860, 36.4530, "exact_site",
        "垛庄西南七星台与鸡爪顶间齐长城主脊段。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "tianmenguan", "天门关", "pass", "垛庄镇", 117.4320, 36.4520, "exact_site",
        "鸡爪顶东山脚以东、独路村南齐长城关隘，东连陈草洼山与北门关。",
        evidence=_WALL_EVIDENCE,
    ),
    _make_place(
        "qingshiguan", "青石关", "pass", "官庄街道", 117.7350, 36.4700, "exact_site",
        "齐长城出章丘东界后莱芜—博山古道要隘（章丘长城文献常并叙之东延参照点）。",
        evidence=_WALL_EVIDENCE,
    ),
    # --- Expanded Villages, Historic Towns & Landmarks from ZQ-S046..ZQ-S053 ---
    _make_place(
        "dangjia", "党家", "township", "枣园街道", 117.3820, 36.7950, "township_center",
        "原党家乡（1995年10月撤乡设镇，后并入枣园街道）驻地，南接龙山、北邻白云湖、东接宁家埠。",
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
        "yangguanzhuang", "杨官庄", "historic_village", "普集街道", 117.6580, 36.7020, "village_center",
        "普集街道历史古村（旧称杨廓庄/颜郭庄），清嘉庆袭家大院与袭氏族约所在。",
    ),
    _make_place(
        "liutangkou", "柳塘口", "historic_village", "刁镇街道", 117.5950, 36.8920, "village_center",
        "原辛寨镇、今刁镇街道古村（旧称九江口），存纪氏宗祠及嘉庆十年纪昀题“九两之一”牌匾。",
    ),
    _make_place(
        "mingshancun", "明山村", "historic_village", "普集街道", 117.6380, 36.6780, "village_center",
        "原名孙官庄/孙官店村，1928年中共章丘早期建党活动及抗战清算租地史迹村。",
    ),
    _make_place(
        "muchangjian", "木厂涧", "landmark", "普集街道", 117.6050, 36.6720, "approximate_area",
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
        "hujiaan", "胡家岸", "landmark", "黄河街道", 117.3350, 37.0420, "exact_site",
        "章丘北部黄河干流胡家岸引黄闸与胡杨浮桥所在，系北境引黄灌溉与跨河通道枢纽。",
        evidence=_WATER_EVIDENCE,
    ),
    _make_place(
        "huangtuya", "黄土崖", "archaeological_site", "圣井街道", 117.3520, 36.6380, "exact_site",
        "圣井街道南部黄土崖汉画像石墓群遗址，紧邻山后寨与危山汉墓走廊。",
        evidence=_ARCH_EVIDENCE,
    ),
    _make_place(
        "shizikou", "石子口", "historic_village", "文祖街道", 117.5100, 36.5090, "village_center",
        "文祖街道南10公里、齐长城锦阳关西侧石头古村（第6批中国传统村落，“时养山居”活态保护样板，俗称东石子口以区别垛庄镇同名村）。",
    ),
    _make_place(
        "dongchexiang", "东车厢", "historic_village", "垛庄镇", 117.4080, 36.5390, "village_center",
        "垛庄镇西北4.5公里“五彩山村”传统石屋保护片区核心村，据碑载明代马姓自马李福庄迁建。",
    ),
    _make_place(
        "shibapan", "十八盘", "historic_village", "垛庄镇", 117.3920, 36.5260, "village_center",
        "垛庄镇西北7公里“五彩山村”石头山村，因通赵家岭十八折盘山古道得名。",
    ),
    _make_place(
        "xijia", "袭家", "historic_village", "普集街道", 117.6620, 36.7180, "village_center",
        "普集街道东北2公里古村（原名阎廓庄，第5批中国传统村落，袭姓明初以降聚居古村）。",
    ),
    _make_place(
        "xingfuhe-shequ", "幸福河社区", "township", "黄河街道", 117.3620, 37.0740, "approximate_area",
        "黄河街道驻地东侧黄河滩区居民外迁集中安置社区（安置原滩区21村、3300户、12068人，2020年8月起入住；精确OSM点位 osm:node/9453647360 由本地地名表 B 覆写）。",
    ),
    _make_place(
        "zhangqiu-daxuecheng", "章丘大学城", "landmark", "双山街道", 117.4880, 36.6920, "approximate_area",
        "双山街道经十东路沿线章丘大学园区，集聚多所高校院区并与齐鲁科创大走廊联动。",
    ),
    _make_place(
        "longwantou", "龙湾头", "landmark", "相公庄街道", 117.5750, 36.7680, "approximate_area",
        "相公庄北天台峪龙溪与东巴漏河交汇成漯河处，清代王世睿“龙溪草堂”水系地标。",
        evidence=_WATER_EVIDENCE,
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


DEFAULT_GAZETTEER = SCRIPT_DIR.parent / "data" / "private" / "places_gazetteer.jsonl"


def load_gazetteer_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    """Load overrides with the same checks as the programmatic merge entry point."""
    records = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not records:
        raise ValueError(f"empty gazetteer: {path.name}")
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
        if pid.startswith("zq-place-") and pid.removeprefix("zq-place-").isdigit():
            raise ValueError(f"numeric reference ID cannot be used as a place_id: {pid}")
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


def _clip_polygon_halfplane(
    poly: list[tuple[float, float]],
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> list[tuple[float, float]]:
    """Clip a CCW polygon to the half-plane closer to (ax, ay) than (bx, by)."""
    if not poly:
        return []
    mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
    nx, ny = bx - ax, by - ay

    def _side(pt: tuple[float, float]) -> float:
        return (pt[0] - mx) * nx + (pt[1] - my) * ny

    out: list[tuple[float, float]] = []
    n = len(poly)
    for i in range(n):
        p1 = poly[i]
        p2 = poly[(i + 1) % n]
        d1 = _side(p1)
        d2 = _side(p2)
        in1 = d1 <= 1e-11
        in2 = d2 <= 1e-11
        if in1 and in2:
            out.append(p2)
        elif in1 and not in2:
            t = d1 / (d1 - d2)
            out.append((p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])))
        elif not in1 and in2:
            t = d1 / (d1 - d2)
            out.append((p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])))
            out.append(p2)
    return out


def _merge_adjacent_ccw_cells(cells: list[list[tuple[float, float]]]) -> list[tuple[float, float]]:
    """Merge adjacent CCW convex Voronoi sub-cells into a single outer boundary ring."""
    def _key(pt: tuple[float, float]) -> tuple[int, int]:
        return (round(pt[0] * 10000), round(pt[1] * 10000))

    directed: dict[tuple[tuple[int, int], tuple[int, int]], tuple[tuple[float, float], tuple[float, float]]] = {}
    for cell in cells:
        m = len(cell)
        for i in range(m):
            p1, p2 = cell[i], cell[(i + 1) % m]
            k1, k2 = _key(p1), _key(p2)
            if k1 == k2:
                continue
            if (k2, k1) in directed:
                del directed[(k2, k1)]
            else:
                directed[(k1, k2)] = (p1, p2)

    adj: dict[tuple[int, int], list[tuple[tuple[int, int], tuple[float, float]]]] = {}
    for (k1, k2), (_, p2) in directed.items():
        adj.setdefault(k1, []).append((k2, p2))

    visited: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    best_ring: list[tuple[float, float]] = []
    for start_edge, (start_p1, _) in directed.items():
        if start_edge in visited:
            continue
        ring: list[tuple[float, float]] = [start_p1]
        cur = start_edge[0]
        nxt = start_edge[1]
        visited.add(start_edge)
        ring.append(directed[start_edge][1])
        cur = nxt
        for _ in range(len(directed) + 2):
            if cur == start_edge[0]:
                break
            candidates = [item for item in adj.get(cur, []) if (cur, item[0]) not in visited]
            if not candidates:
                break
            nxt_k, nxt_p = candidates[0]
            visited.add((cur, nxt_k))
            ring.append(nxt_p)
            cur = nxt_k
        if len(ring) > len(best_ring):
            best_ring = ring
    return best_ring


def _ellipse_ring(lon: float, lat: float, rx: float, ry: float, steps: int = 16) -> list[list[float]]:
    ring: list[list[float]] = []
    for i in range(steps):
        ang = 2.0 * math.pi * i / steps
        ring.append([round(lon + rx * math.cos(ang), 5), round(lat + ry * math.sin(ang), 5)])
    ring.append(list(ring[0]))
    return ring


def _curved_arc(p1: list[float], p2: list[float], bend: float = 0.08) -> list[list[float]]:
    mx, my = (p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    cx = round(mx - dy * bend, 5)
    cy = round(my + dx * bend, 5)
    return [list(p1), [cx, cy], list(p2)]


def build_geo_layers() -> dict[str, dict[str, Any]]:
    """Build all four schematic WGS84 GeoJSON layers deterministically from PLACES_BY_ID."""
    hull = [
        (117.24, 36.68), (117.26, 36.54), (117.31, 36.44), (117.44, 36.42),
        (117.58, 36.44), (117.69, 36.47), (117.71, 36.62), (117.71, 36.79),
        (117.66, 36.94), (117.51, 37.05), (117.44, 37.13), (117.29, 37.11),
        (117.22, 36.99), (117.23, 36.85),
    ]
    township_order = [
        "zq-place-mingshui", "zq-place-shuangshan", "zq-place-zaoyuan", "zq-place-longshan",
        "zq-place-bucun", "zq-place-shengjing", "zq-place-puji", "zq-place-xiuhui",
        "zq-place-xianggongzhuang", "zq-place-wenzu", "zq-place-guanzhuang", "zq-place-gaoguanzhai",
        "zq-place-baiyunhu", "zq-place-ningjiabu", "zq-place-caofan", "zq-place-diaozhen",
        "zq-place-huanghezhen", "zq-place-duozhuang",
    ]
    seed_specs: list[tuple[str, float, float]] = []
    for pid in township_order:
        rec = PLACES_BY_ID[pid]
        seed_specs.append((pid, rec["coordinates"][0], rec["coordinates"][1]))
    extra_subseeds: tuple[tuple[str, str], ...] = (
        ("zq-place-diaozhen", "zq-place-shuizhai"),
        ("zq-place-diaozhen", "zq-place-xinzhai"),
        ("zq-place-diaozhen", "zq-place-jiujun"),
        ("zq-place-diaozhen", "zq-place-gaotang"),
        ("zq-place-zaoyuan", "zq-place-dangjia"),
        ("zq-place-longshan", "zq-place-dongpingling"),
        ("zq-place-longshan", "zq-place-jiaojia"),
        ("zq-place-xianggongzhuang", "zq-place-changbaishan"),
        ("zq-place-xianggongzhuang", "zq-place-sangyuan"),
        ("zq-place-caofan", "zq-place-sanwangyu"),
        ("zq-place-guanzhuang", "zq-place-yanjiayu"),
        ("zq-place-guanzhuang", "zq-place-huangshiguan"),
        ("zq-place-guanzhuang", "zq-place-zhaobadong"),
        ("zq-place-wenzu", "zq-place-jinyangguan"),
        ("zq-place-shuangshan", "zq-place-xusheng"),
        ("zq-place-duozhuang", "zq-place-shimen"),
        ("zq-place-duozhuang", "zq-place-beimenguan"),
        ("zq-place-huanghezhen", "zq-place-hujiaan"),
        ("zq-place-xiuhui", "zq-place-yangqiu"),
        ("zq-place-puji", "zq-place-boping"),
        ("zq-place-puji", "zq-place-tianzunyuan"),
        ("zq-place-mingshui", "zq-place-zheshan"),
        ("zq-place-mingshui", "zq-place-xiaoemeishan"),
    )
    for owner_pid, sub_pid in extra_subseeds:
        c = PLACES_BY_ID[sub_pid]["coordinates"]
        seed_specs.append((owner_pid, c[0], c[1]))
    # Bridge subseed connecting northern Shuizhai to Diaozhen proper along Xiaoqing River east bank.
    seed_specs.append(("zq-place-diaozhen", 117.498, 36.912))

    cells_by_owner: dict[str, list[list[tuple[float, float]]]] = {pid: [] for pid in township_order}
    for i, (owner, ax, ay) in enumerate(seed_specs):
        cell = list(hull)
        for j, (_, bx, by) in enumerate(seed_specs):
            if i == j:
                continue
            cell = _clip_polygon_halfplane(cell, ax, ay, bx, by)
            if not cell:
                break
        if len(cell) >= 3:
            cells_by_owner[owner].append(cell)

    township_features: list[dict[str, Any]] = []
    for pid in township_order:
        rec = PLACES_BY_ID[pid]
        merged = _merge_adjacent_ccw_cells(cells_by_owner[pid])
        ring = [[round(pt[0], 5), round(pt[1], 5)] for pt in merged]
        if ring and ring[0] != ring[-1]:
            ring.append(list(ring[0]))
        township_features.append({
            "type": "Feature",
            "properties": {
                "place_id": pid,
                "name": rec["township"],
                "short_name": rec["name"],
                "category": "township",
                "center": list(rec["coordinates"]),
                "geometry_note": "基于18镇街驻地与并入古镇WGS84坐标及章丘区轮廓生成的示意性Voronoi分区（非测绘法定界线）",
            },
            "geometry": {"type": "Polygon", "coordinates": [ring]},
        })

    seat_specs = [
        ("zq-place-chengziya", "城子崖（龙山/岳石/周城址）", "龙山文化—春秋（约前2600—前500）", -2600, -500, ["prehistoric", "shang-zhou"],
         "武原河东岸龙山、岳石与春秋三叠夯土城址，文献多与谭国故城关联考辨（见ZQ-CL-039）。"),
        ("zq-place-dongpingling", "东平陵故城", "战国—魏晋（前500—420）", -500, 420, ["shang-zhou", "qin-han", "weijin-suitang"],
         "城子崖东北约2公里，战国齐平陵邑，西汉至晋济南国（郡）治所及大型汉代冶铁工官所在。"),
        ("zq-place-tugucheng", "土鼓故城", "西汉（前202—20）", -202, 20, ["qin-han"],
         "西汉土鼓县故城（方志考在今明水驻地一带；刘宋复置时东迁今淄川/周村界）。"),
        ("zq-place-yangqiu", "阳丘故城", "西汉（前154—220）", -154, 220, ["qin-han"],
         "西汉阳丘侯国与阳丘县故城，位于绣惠回村（古迴军镇，旧章丘城北七里）。"),
        ("zq-place-chaoyang", "朝阳故城（关联片区）", "西汉—北朝（前202—556）", -202, 556, ["qin-han"],
         "西汉至北朝朝阳县历史关联治域（故城遗址在章丘刁镇北邻邹平魏桥甜水庄西魏王城）。"),
        ("zq-place-gaotang", "高唐故城（黄巾固）", "南北朝（420—556）", 420, 556, ["weijin-suitang"],
         "刘宋侨置高唐县，寄治黄巾固城（原水寨镇城子庄），北齐天保七年（556）南迁女郎山南。"),
        ("zq-place-boping", "博平故城", "南北朝（420—596）", 420, 596, ["weijin-suitang"],
         "南北朝侨置博平县寄治处，位于今普集街道驻地西北4公里博平村、东巴漏河北岸。"),
        ("zq-place-tingshan", "亭山故城", "隋唐（586—820）", 586, 820, ["weijin-suitang"],
         "隋开皇六年（586）改卫国县迁治今曹范街道三亭山置亭山县，唐元和十五年省入章丘。"),
        ("zq-place-xiuhui", "绣惠老县城（女郎山南）", "北齐天保七年—1958年（556—1958）", 556, 1958,
         ["weijin-suitang", "song-jin-yuan", "ming", "qing", "republic", "prc-1949-1985"],
         "556年北齐迁高唐县治于女郎山南筑旧章丘城，596年（一作598年）改名章丘县，沿作县治逾1400年；1945—1953年为章历县治。"),
        ("zq-place-jiujun", "旧军（清平军故治）", "北宋（1006—1069）", 1006, 1069, ["song-jin-yuan"],
         "北宋景德三年（1006）置清平军，熙宁二年废军即县（《地名志》载熙宁三年1070由临济移旧军），清代成长为孟氏祥字号商镇。"),
        ("zq-place-bucun", "埠村（1945—1953章丘县治）", "1945—1953年", 1945, 1953, ["republic", "prc-1949-1985"],
         "1945年8月分设章丘、章历两县期间，章丘县驻地设于埠村，1953年两县合并还治旧城（见ZQ-CL-053）。"),
        ("zq-place-mingshui", "明水（现代县/市/区治）", "1958年—2016年（1958—2016）", 1958, 2016,
         ["prc-1949-1985", "contemporary"],
         "1958年底章丘县治自绣惠东迁明水，依托百脉泉群与胶济铁路发展为现代主城。"),
        ("zq-place-shuangshan", "双山（新政务与科教中心）", "2016年—今（2016—2026）", 2016, 2026, ["contemporary"],
         "2016年撤市设区前后章丘政务与高校中心南拓至双山街道板块。"),
    ]
    seat_features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "properties": {
                "feature_kind": "seat",
                "place_id": pid,
                "name": label,
                "period_label": period_label,
                "start_year": sy,
                "end_year": ey,
                "era_ids": era_ids,
                "summary": summary,
            },
            "geometry": {"type": "Point", "coordinates": list(PLACES_BY_ID[pid]["coordinates"])},
        }
        for pid, label, period_label, sy, ey, era_ids, summary in seat_specs
    ]
    migration_specs = [
        ("zq-place-chengziya", "zq-place-dongpingling", -221, "龙山城子崖 → 战国秦汉东平陵（济南国/郡治）"),
        ("zq-place-dongpingling", "zq-place-gaotang", 420, "东平陵 → 刘宋侨置高唐县（黄巾固城）"),
        ("zq-place-gaotang", "zq-place-xiuhui", 556, "556年北齐迁高唐县治于女郎山南筑旧章丘城（596年改名章丘）"),
        ("zq-place-xiuhui", "zq-place-bucun", 1945, "1945—1953年章丘（治埠村）与章历（治旧城）分合"),
        ("zq-place-xiuhui", "zq-place-mingshui", 1958, "1958年章丘县治由绣惠老城东迁明水"),
        ("zq-place-mingshui", "zq-place-shuangshan", 2016, "撤市设区与主城南拓：明水—双山片区"),
    ]
    for fp, tp, ty, lbl in migration_specs:
        seat_features.append({
            "type": "Feature",
            "properties": {
                "feature_kind": "migration",
                "from_place_id": fp,
                "to_place_id": tp,
                "transition_year": ty,
                "label": lbl,
            },
            "geometry": {
                "type": "LineString",
                "coordinates": _curved_arc(PLACES_BY_ID[fp]["coordinates"], PLACES_BY_ID[tp]["coordinates"]),
            },
        })

    wall_spine_ids = [
        "zq-place-sijieshou",
        "zq-place-qixingtai",
        "zq-place-changchengling",
        "zq-place-jizhuading",
        "zq-place-tianmenguan",
        "zq-place-beimenguan",
        "zq-place-jinyangguan",
        "zq-place-huangshiguan",
    ]
    wall_coords = [list(PLACES_BY_ID[pid]["coordinates"]) for pid in wall_spine_ids]
    wall_coords.append([117.672, 36.486])
    wall_features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "properties": {
                "feature_kind": "wall",
                "place_id": "zq-place-qichangcheng",
                "name": "古齐长城（章丘段）",
                "start_year": -685,
                "end_year": -221,
                "summary": "始建于春秋战国的齐国南疆防御长城，自西向东经四界首、七星台、鸡爪顶、天门关、北门关、锦阳关，东达官庄黄石关。",
            },
            "geometry": {"type": "LineString", "coordinates": wall_coords},
        }
    ]
    for pid in (*wall_spine_ids, "zq-place-shimen", "zq-place-qingshiguan"):
        rec = PLACES_BY_ID[pid]
        wall_features.append({
            "type": "Feature",
            "properties": {
                "feature_kind": "pass",
                "place_id": pid,
                "name": rec["name"],
                "township": rec["township"],
                "summary": rec["location_note"],
            },
            "geometry": {"type": "Point", "coordinates": list(rec["coordinates"])},
        })

    water_features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-huanghe", "name": "黄河（章丘北界段）",
                           "summary": PLACES_BY_ID["zq-place-huanghe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.245, 37.015], [117.295, 37.042], [117.345, 37.072], [117.405, 37.102], [117.458, 37.118],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-xiaoqinghe", "name": "小清河（章丘段）",
                           "summary": PLACES_BY_ID["zq-place-xiaoqinghe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.252, 36.912], [117.315, 36.935], [117.385, 36.968], [117.435, 36.972],
                [117.505, 36.965], [117.585, 36.948], [117.655, 36.932],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-xiujianghe", "name": "绣江河",
                           "summary": PLACES_BY_ID["zq-place-xiujianghe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.536, 36.719], [117.520, 36.738], [117.498, 36.774], [117.484, 36.812],
                [117.466, 36.850], [117.438, 36.875], [117.392, 36.885], [117.362, 36.896], [117.372, 36.952],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-xiuyuanhe", "name": "绣源河（西巴漏河）",
                           "summary": PLACES_BY_ID["zq-place-xiuyuanhe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.445, 36.512], [117.456, 36.565], [117.472, 36.625], [117.485, 36.695],
                [117.450, 36.746], [117.402, 36.805], [117.362, 36.872],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-juyehe", "name": "巨野河",
                           "summary": PLACES_BY_ID["zq-place-juyehe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.295, 36.545], [117.280, 36.625], [117.272, 36.705], [117.268, 36.790], [117.275, 36.905],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-wuyuanhe", "name": "武原河",
                           "summary": PLACES_BY_ID["zq-place-wuyuanhe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.355, 36.665], [117.350, 36.710], [117.352, 36.740], [117.345, 36.785], [117.338, 36.855],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-dongbalouhe", "name": "东巴漏河",
                           "summary": PLACES_BY_ID["zq-place-dongbalouhe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.542, 36.565], [117.548, 36.618], [117.575, 36.678], [117.606, 36.722], [117.602, 36.756],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "river", "place_id": "zq-place-tahe", "name": "漯河（獭水）",
                           "summary": PLACES_BY_ID["zq-place-tahe"]["location_note"]},
            "geometry": {"type": "LineString", "coordinates": [
                [117.602, 36.756], [117.588, 36.815], [117.585, 36.865], [117.612, 36.895],
            ]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "lake", "place_id": "zq-place-baiyunhu", "name": "白云湖",
                           "summary": "华北著名湿地湖泊，古称刘郎中泊，承纳绣江河与绣源河来水。"},
            "geometry": {"type": "Polygon", "coordinates": [_ellipse_ring(117.362, 36.882, 0.024, 0.016)]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "lake", "place_id": "zq-place-yazhuanghu", "name": "芽庄湖（浒山泊）",
                           "summary": PLACES_BY_ID["zq-place-yazhuanghu"]["location_note"]},
            "geometry": {"type": "Polygon", "coordinates": [_ellipse_ring(117.618, 36.898, 0.015, 0.010)]},
        },
        {
            "type": "Feature",
            "properties": {"feature_kind": "lake", "place_id": "zq-place-mingshuihu", "name": "明水湖",
                           "summary": PLACES_BY_ID["zq-place-mingshuihu"]["location_note"]},
            "geometry": {"type": "Polygon", "coordinates": [_ellipse_ring(117.529, 36.7235, 0.007, 0.0045)]},
        },
    ]
    spring_ids = (
        "zq-place-baimaiquan", "zq-place-dongmawan", "zq-place-ximawan", "zq-place-moquan",
        "zq-place-meihuaquan", "zq-place-shuyuquan", "zq-place-yanmingquan", "zq-place-jingmingquan",
        "zq-place-zhugongquan",
    )
    for pid in spring_ids:
        rec = PLACES_BY_ID[pid]
        water_features.append({
            "type": "Feature",
            "properties": {
                "feature_kind": "spring",
                "place_id": pid,
                "name": rec["name"],
                "township": rec["township"],
                "summary": rec["location_note"],
            },
            "geometry": {"type": "Point", "coordinates": list(rec["coordinates"])},
        })

    return {
        "zhangqiu_townships.geojson": {"type": "FeatureCollection", "name": "zhangqiu_townships", "features": township_features},
        "ancient_seats.geojson": {"type": "FeatureCollection", "name": "ancient_seats", "features": seat_features},
        "qi_great_wall.geojson": {"type": "FeatureCollection", "name": "qi_great_wall", "features": wall_features},
        "water_and_springs.geojson": {"type": "FeatureCollection", "name": "water_and_springs", "features": water_features},
    }


def sync_geo_layers(layers_dir: Path) -> list[Path]:
    """Write all 4 deterministic GeoJSON layers derived from PLACES_BY_ID."""
    layers_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, payload in build_geo_layers().items():
        out_path = layers_dir / filename
        out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        written.append(out_path)
    return written


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Ray-casting point-in-ring test for a closed or open [lon, lat] ring."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    for i in range(n):
        x1, y1 = float(ring[i][0]), float(ring[i][1])
        x2, y2 = float(ring[(i + 1) % n][0]), float(ring[(i + 1) % n][1])
        if (y1 > lat) != (y2 > lat):
            x_intersect = (x2 - x1) * (lat - y1) / (y2 - y1) + x1
            if lon < x_intersect:
                inside = not inside
    return inside


def _point_in_polygon(lon: float, lat: float, polygon_rings: list[list[list[float]]]) -> bool:
    if not polygon_rings or not _point_in_ring(lon, lat, polygon_rings[0]):
        return False
    for hole in polygon_rings[1:]:
        if _point_in_ring(lon, lat, hole):
            return False
    return True


def _point_to_segment_m(
    lon: float, lat: float, ax: float, ay: float, bx: float, by: float
) -> float:
    dx = (bx - ax) * _METERS_PER_DEG_LON
    dy = (by - ay) * _METERS_PER_DEG_LAT
    rx = (lon - ax) * _METERS_PER_DEG_LON
    ry = (lat - ay) * _METERS_PER_DEG_LAT
    denom = dx * dx + dy * dy
    t = 0.0 if denom == 0.0 else max(0.0, min(1.0, (rx * dx + ry * dy) / denom))
    return math.hypot(rx - t * dx, ry - t * dy)


def load_district_polygons(
    townships_geojson: Path | dict[str, Any] = DEFAULT_TOWNSHIPS_GEOJSON,
) -> list[list[list[list[float]]]]:
    """Load Polygon/MultiPolygon coordinate rings from a FeatureCollection GeoJSON."""
    if isinstance(townships_geojson, dict):
        doc = townships_geojson
    else:
        doc = json.loads(Path(townships_geojson).read_text(encoding="utf-8"))
    polygons: list[list[list[list[float]]]] = []
    for feat in doc.get("features") or []:
        geom = feat.get("geometry") if isinstance(feat, dict) else None
        if not isinstance(geom, dict):
            continue
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if gtype == "Polygon" and isinstance(coords, list) and coords:
            polygons.append(coords)
        elif gtype == "MultiPolygon" and isinstance(coords, list):
            for poly in coords:
                if isinstance(poly, list) and poly:
                    polygons.append(poly)
    if not polygons:
        raise ValueError("No Polygon or MultiPolygon features found in district GeoJSON")
    return polygons


def distance_to_district_km(
    lon: float, lat: float, polygons: list[list[list[list[float]]]]
) -> float:
    """Return 0.0 if [lon, lat] lies inside any district polygon, else min edge distance in km."""
    for poly in polygons:
        if _point_in_polygon(lon, lat, poly):
            return 0.0
    best_m = float("inf")
    for poly in polygons:
        for ring in poly:
            n = len(ring)
            for i in range(n):
                x1, y1 = float(ring[i][0]), float(ring[i][1])
                x2, y2 = float(ring[(i + 1) % n][0]), float(ring[(i + 1) % n][1])
                d = _point_to_segment_m(lon, lat, x1, y1, x2, y2)
                if d < best_m:
                    best_m = d
    return best_m / 1000.0


def audit_places_against_district(
    records: dict[str, dict[str, Any]] | list[dict[str, Any]] | tuple[dict[str, Any], ...],
    townships_geojson: Path | dict[str, Any] = DEFAULT_TOWNSHIPS_GEOJSON,
    *,
    tolerance_km: float = DISTRICT_TOLERANCE_KM,
    allowed_outside: dict[str, str] | set[str] | frozenset[str] = OUTSIDE_DISTRICT_ALLOWED,
) -> list[dict[str, Any]]:
    """Return place records exceeding tolerance_km outside district polygons and not whitelisted."""
    polygons = load_district_polygons(townships_geojson)
    items = records.values() if isinstance(records, dict) else records
    violations: list[dict[str, Any]] = []
    for rec in items:
        if not isinstance(rec, dict):
            continue
        coords = rec.get("coordinates")
        if not isinstance(coords, (list, tuple)) or len(coords) != 2:
            continue
        pid = str(rec.get("place_id") or "")
        if pid in allowed_outside:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        dist_km = distance_to_district_km(lon, lat, polygons)
        if dist_km > tolerance_km:
            violations.append(
                {
                    "place_id": pid,
                    "name": str(rec.get("name") or ""),
                    "coordinates": [lon, lat],
                    "distance_km": round(dist_km, 3),
                }
            )
    violations.sort(key=lambda r: (-r["distance_km"], r["place_id"]))
    return violations


def export_gazetteer_jsonl(output_path: Path) -> int:
    """Export all PLACES_REGISTRY records as deterministic UTF-8 JSONL."""
    if output_path.resolve() == DEFAULT_GAZETTEER.resolve():
        raise ValueError("registry export cannot replace the private gazetteer")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(_clone_place(rec), ensure_ascii=False)
        for rec in PLACES_REGISTRY.values()
    ]
    with output_path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    return len(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export",
        type=Path,
        help="Export to a new JSONL file (never replaces the local gazetteer)",
    )
    parser.add_argument(
        "--sync-layers",
        action="store_true",
        help="Regenerate site/layers/*.geojson from PLACES_REGISTRY",
    )
    parser.add_argument(
        "--layers-dir",
        type=Path,
        default=SCRIPT_DIR.parent / "site" / "layers",
        help="Target directory for --sync-layers",
    )
    args = parser.parse_args(argv)
    if not args.export and not args.sync_layers:
        parser.print_help()
        return 0
    if args.export:
        try:
            count = export_gazetteer_jsonl(args.export)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Exported {count} Zhangqiu places -> {args.export}")
    if args.sync_layers:
        paths = sync_geo_layers(args.layers_dir)
        print(f"Synchronized {len(paths)} GeoJSON layers -> {args.layers_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
