#!/usr/bin/env python3
"""Build or verify a deployment-only direct photo gallery bundle outside Git.

Given a local staging media directory (containing the 2008 Zhangqiu No. 4 High School /
Mingshui collection and the contemporary Zhangqiu aerial panorama collection, each with
slide_XX.jpg and metadata.json) and a built site output directory (produced by
scripts/build_public.py), this script:

1. Preserves original slide ordering (from metadata.slide_paths or natural slide_XX order)
   and ignores any duplicate_of / duplicate-submission flags so all 31 + 15 = 46 slides
   are included without omission.
2. Detects the true binary image format via Pillow (handling WebP RIFF/VP8 images stored
   with a .jpg extension), strips any EXIF/XMP metadata if present, preserves clean WebP
   bytes losslessly (or converts genuine JPEG/PNG to high-quality WebP by default), and
   writes assets/gallery/<collection_id>/slide_XX.webp with matching manifest paths.
3. Writes data/direct_gallery.json into the site build output directory while strictly
   blocking Google Drive File IDs, private filesystem paths, tracking tokens, credentials,
   and server IPv4 addresses.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_public import PRIVATE_KEYS, build_public_site  # noqa: E402
from check_repo_boundary import FORBIDDEN_TEXT_PATTERNS  # noqa: E402
from entry_bundle import has_linked_path, write_atomic  # noqa: E402
from validate_collation_checklist import CANONICAL_BOOK_SLUGS, DRIVE_ID_RE  # noqa: E402
from validate_public import validate_webp_bytes  # noqa: E402

COLLECTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SLIDE_INPUT_NAME_RE = re.compile(r"^(slide_(\d{2,3}))\.(jpg|jpeg|png|webp)$", re.IGNORECASE)
SLIDE_OUTPUT_NAME_RE = re.compile(r"^slide_\d{2,3}\.(?:webp|jpg|jpeg|png)$")
SEMANTIC_PLACE_ID_RE = re.compile(r"^zq-place-[a-z][a-z0-9-]*$")
NUMERIC_PLACE_ID_RE = re.compile(r"^zq-place-\d+$")
IPV4_TOKEN_RE = re.compile(
    r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}(?![\d.])"
)
REPORT_SLIDE_RE = re.compile(r"^\*\*第\s*(\d+)\s*张\*\*\s*(.+)$")
REPORT_URL_SECTION_RE = re.compile(r"^##\s*提取链接")
ALLOWED_PLATFORMS = frozenset({"douyin", "bilibili", "youtube", "weixin", "local", "unknown"})
FORMAT_TO_EXT = {"WEBP": "webp", "JPEG": "jpg", "PNG": "png"}
EXT_TO_FORMAT_LABEL = {"webp": "webp", "jpg": "jpeg", "jpeg": "jpeg", "png": "png"}

SIZHONG_SLIDE_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "index": 1,
        "title": "百脉泉广场“庆新春 迎奥运”文体展演",
        "caption": "冬装人群聚集于百脉泉广场舞台前，中央红色充气拱门印有“章丘市·庆新春 迎奥运广场文体活动展演”字样，展现 2008 年初新春迎奥运氛围。",
        "landmarks": ["百脉泉广场"],
        "original_annotations": ["章丘市·庆新春 迎奥运广场文体活动展演"],
        "place_id": "zq-place-baimaiquan",
        "place_name": "百脉泉广场",
    },
    {
        "index": 2,
        "title": "西北风兰州正宗特色面馆（广场店）",
        "caption": "春节期间拉下白色卷帘门的“西北风”兰州正宗特色面馆广场店门面，招牌上方见泰山啤酒与克利策啤酒标识，系住校生常去餐馆。",
        "landmarks": ["西北风面馆", "百脉泉广场"],
        "original_annotations": ["西北风", "广场店", "兰州正宗特色面馆"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 3,
        "title": "福康蛋糕与明水冬春街景",
        "caption": "落叶行道树夹道的明水冬春街道，右侧见“福康蛋糕”绿色招牌，街边停放微型面包车与轿车，呈现 2000 年代中后期北方县域街貌。",
        "landmarks": ["明水城区"],
        "original_annotations": ["福康蛋糕"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 4,
        "title": "温馨生日屋与“正月初八情人节”海报",
        "caption": "黄底蓝字招牌的“温馨生日屋”，玻璃门贴有办卡充值与“内设数码大头贴机器”字样，墙面红海报写明“正月初八 情人节”（2008 年 2 月 14 日恰逢农历正月初八）。",
        "landmarks": ["温馨生日屋", "明水城区"],
        "original_annotations": ["温馨生日屋", "内设数码大头贴机器", "正月初八 情人节"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 5,
        "title": "明水城区主干道冬日街景",
        "caption": "高大落叶乔木夹道的明水城区宽阔主干道，左侧底层绿门面隐见“亚健康”字样，路人着深色冬装步行或骑自行车出行。",
        "landmarks": ["明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 6,
        "title": "刷白行道树与街边铁栅栏多层建筑",
        "caption": "隔树干刷白的行道树望向马路对面黑色铁栅栏与多层建筑，栅栏悬挂“热烈庆祝”红色横幅。",
        "landmarks": ["明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 7,
        "title": "街头早点摩托与明水街巷",
        "caption": "明水街巷一角，停放的摩托车与电动车后座绑有“豆浆 豆腐脑”保温泡沫箱，定格 2008 年初街头早点摊贩日常。",
        "landmarks": ["明水城区"],
        "original_annotations": ["豆浆 豆腐脑"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 8,
        "title": "四中周边快餐小吃与珍珠奶茶巷",
        "caption": "铁皮门商铺林立的校园周边消费小巷，两侧依次可见“珍味小吃屋”“汇鑫快餐”“和平旅社”与珍珠奶茶招牌。",
        "landmarks": ["章丘四中", "明水城区"],
        "original_annotations": ["珍味小吃屋", "汇鑫快餐", "和平旅社", "珍珠奶茶"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 9,
        "title": "章丘四中室外篮球场与教学楼",
        "caption": "校园室外篮球场与篮球架，后方为现代风格教学楼与体育馆建筑。",
        "landmarks": ["章丘四中"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘四中",
    },
    {
        "index": 10,
        "title": "山东省章丘市第四中学校门",
        "caption": "红色弧形校门局部，镶嵌“山东省章丘市第四中学”金色大字（2016 年撤市设区前称谓），门头插彩旗并悬挂三盏新春红灯笼。",
        "landmarks": ["章丘四中"],
        "original_annotations": ["山东省章丘市第四中学"],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘四中",
    },
    {
        "index": 11,
        "title": "章丘四中校园大道与红砖教学楼",
        "caption": "宽阔的校园内部水泥道路，左侧为绿化带与红砖教学楼，右侧为落叶行道树与栏杆。",
        "landmarks": ["章丘四中"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘四中",
    },
    {
        "index": 12,
        "title": "章丘四中省级规范化学校等八块荣誉牌匾",
        "caption": "校园瓷砖墙面整齐悬挂八块金色荣誉牌匾，含“省级规范化学校”、1995 与 2003 年“教书育人先进单位”、1996 年“省级卫生先进单位”、1999 年“山东省艺术教育示范学校”等校史实证。",
        "landmarks": ["章丘四中"],
        "original_annotations": ["省级规范化学校", "山东省艺术教育示范学校", "章丘市第四中学"],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘四中",
    },
    {
        "index": 13,
        "title": "海龙大酒店正面街景",
        "caption": "“海龙大酒店”建筑正面，大门两侧立石狮，侧平房顶悬“标准客房”蓝横幅，门前停放老款黑色轿车。",
        "landmarks": ["海龙大酒店", "明水城区"],
        "original_annotations": ["海龙大酒店", "标准客房"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 14,
        "title": "明水街道三轮摩托与电动车广告牌",
        "caption": "明水城镇街道实景，路侧见红色三轮摩托车、“出租脚手架”“宾馆”立牌，后方建筑高挂“001电动车”巨幅蓝色广告牌。",
        "landmarks": ["明水城区"],
        "original_annotations": ["001电动车"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 15,
        "title": "明水露天箱包百货集市",
        "caption": "搭设简易顶棚的露天商业街集市，两侧挂满双肩包、手提包与行李箱，远处可见“正洁 洗涤化妆”“床罩毛毯”等商铺招牌。",
        "landmarks": ["明水城区"],
        "original_annotations": ["正洁 洗涤化妆"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 16,
        "title": "悬挂新春红灯笼的明水主街车流",
        "caption": "树枝挂满春节红灯笼的宽阔街道，左侧见旧版小写“lenovo”招牌，路面行驶老款轿车、摩托车与黄色出租车。",
        "landmarks": ["明水城区"],
        "original_annotations": ["lenovo"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 17,
        "title": "章丘百货大楼十字路口",
        "caption": "十字路口带绿色圆柱外墙的“章丘百货大楼”，楼顶与外墙布满中国联通 CDMA 与全友家私广告牌，路口悬挂交通安全宣传红横幅。",
        "landmarks": ["章丘百货大楼", "明水城区"],
        "original_annotations": ["章丘百货大楼", "China unicom 中国联通", "全友家私"],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘百货大楼",
    },
    {
        "index": 18,
        "title": "明水影院正面外景",
        "caption": "透过冬日树枝拍摄的“明水影院”正面，外墙悬挂中国移动“农信通”巨幅广告牌与电影海报。",
        "landmarks": ["明水影院", "明水城区"],
        "original_annotations": ["明水影院", "农信通"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水影院",
    },
    {
        "index": 19,
        "title": "章丘文化中心与博雅书城招牌",
        "caption": "“章丘文化中心”大型建筑正面，悬有“动感地带创业卡”“博雅琴行”“博雅书城”等时代招牌，门前挂新春红灯笼。",
        "landmarks": ["章丘文化中心", "明水城区"],
        "original_annotations": ["章丘文化中心", "动感地带创业卡", "博雅琴行", "博雅书城"],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘文化中心",
    },
    {
        "index": 20,
        "title": "跨街仿古牌坊“吉祥门”",
        "caption": "横跨明水城市街道的红黄仿古牌坊“吉祥门”，下方悬挂新春问候横幅，两侧行道树挂满红灯笼，左见中国联通营业厅。",
        "landmarks": ["吉祥门", "明水城区"],
        "original_annotations": ["吉祥门", "中国联通"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 21,
        "title": "广场公园石球步道与木长椅",
        "caption": "广场公园步道中央排列灰色石球装饰，市民在木质长椅休憩，树干底部刷白。",
        "landmarks": ["百脉泉广场", "明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-baimaiquan",
        "place_name": "百脉泉广场",
    },
    {
        "index": 22,
        "title": "街旁非机动车停放区与临街商铺",
        "caption": "街旁空地密集停放摩托车与自行车，右侧有街边摊位，左侧建筑挂有“法律服务所”与“皇家宝贝”招牌。",
        "landmarks": ["明水城区"],
        "original_annotations": ["法律服务所", "皇家宝贝"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 23,
        "title": "百脉泉广场刻字石壁与迎奥运舞台",
        "caption": "舞台下方石壁刻有金色大字“百脉泉广场”，台上立“章丘市庆新春 迎奥运广场文体活动展演”彩色充气拱门，孩童在台阶前玩耍。",
        "landmarks": ["百脉泉广场"],
        "original_annotations": ["百脉泉广场", "章丘市庆新春 迎奥运广场文体活动展演"],
        "place_id": "zq-place-baimaiquan",
        "place_name": "百脉泉广场",
    },
    {
        "index": 24,
        "title": "百脉泉园中式水榭与汀步",
        "caption": "百脉泉园水池与方形石块汀步步道，后方灰瓦红柱传统单层建筑门额可见“百脉泉园”匾额。",
        "landmarks": ["百脉泉园"],
        "original_annotations": ["百脉泉园"],
        "place_id": "zq-place-baimaiquan",
        "place_name": "百脉泉园",
    },
    {
        "index": 25,
        "title": "广场公共空间金属雕塑",
        "caption": "立于方形地砖广场上的深色金属城市景观雕塑。",
        "landmarks": ["明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 26,
        "title": "散落春节鞭炮碎屑的街边与依维柯客车",
        "caption": "停靠路边的白色依维柯面包车，车旁地面散落红色春节鞭炮碎屑，背景可见街道行人与三轮车。",
        "landmarks": ["明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 27,
        "title": "章丘四中“第四中学”楼顶大字教学楼",
        "caption": "多层白色外墙铝合金窗教学楼，楼顶立有“第”“四”“中”“学”四个独立大字招牌。",
        "landmarks": ["章丘四中"],
        "original_annotations": ["第四中学"],
        "place_id": "zq-place-mingshui",
        "place_name": "章丘四中",
    },
    {
        "index": 28,
        "title": "“李清照故里”石牌坊",
        "caption": "横额镌刻“李清照故里”五字的石制牌坊，背景为晴朗蓝天、冬日疏树与临街商铺。",
        "landmarks": ["李清照故里"],
        "original_annotations": ["李清照故里"],
        "place_id": "zq-place-shuyuquan",
        "place_name": "李清照故里",
    },
    {
        "index": 29,
        "title": "绿玻璃幕墙建筑与交通安全横幅",
        "caption": "黑色金属栅栏悬挂“但愿人长久 出入皆平安”红底白字横幅，后方为带绿色玻璃幕墙的白色建筑。",
        "landmarks": ["明水城区"],
        "original_annotations": ["但愿人长久 出入皆平安"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 30,
        "title": "圆柱形绿色玻璃幕墙建筑外景",
        "caption": "透过冬日树枝与金属栅栏拍摄的圆柱形绿色玻璃幕墙白色建筑，体现 90 年代末至 2000 年代初城镇建筑风貌。",
        "landmarks": ["明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
    {
        "index": 31,
        "title": "明水冬春宽阔街道与绿色出租车",
        "caption": "两侧落叶乔木夹道的明水城市街道，路面行驶黑色轿车与绿色出租车，平房与多层建筑交错分布。",
        "landmarks": ["明水城区"],
        "original_annotations": [],
        "place_id": "zq-place-mingshui",
        "place_name": "明水城区",
    },
)

AERIAL_SLIDE_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "index": 1,
        "title": "客机舷窗俯瞰章丘全域轮廓",
        "caption": "从山东航空客机舷窗高空俯拍章丘平原路网、连片工业园区、高层住宅群、农田与青绿色水库，画面中上方叠印“章丘”标注。",
        "landmarks": ["章丘全域"],
        "original_annotations": ["章丘"],
        "place_id": None,
        "place_name": "章丘全域",
    },
    {
        "index": 2,
        "title": "山大章丘龙山校区在建片区航拍",
        "caption": "高空俯拍建设中的山大章丘龙山校区地块，可见规整道路框架、椭圆形操场轮廓、绿色防尘网及周边现代场馆与高层住宅群。",
        "landmarks": ["山大章丘龙山校区"],
        "original_annotations": ["山大章丘龙山校区"],
        "place_id": "zq-place-longshan",
        "place_name": "山大章丘龙山校区",
    },
    {
        "index": 3,
        "title": "小清河章丘港区与跨河公路桥航拍",
        "caption": "平直小清河航道斜穿画面，北岸矩形港区内分布仓库、露天堆场与多台岸边装卸吊机，右侧高等级公路桥跨越河道。",
        "landmarks": ["小清河章丘港区"],
        "original_annotations": ["小清河章丘港区"],
        "place_id": "zq-place-xiaoqinghe",
        "place_name": "小清河章丘港区",
    },
    {
        "index": 4,
        "title": "绣江河公园与明水古城片区俯瞰",
        "caption": "高空斜向俯拍现代高层住宅群、城市网格路网与中左侧公园水系低矮建筑片区，叠印“绣江河公园”与“明水古城”标注。",
        "landmarks": ["绣江河公园", "明水古城"],
        "original_annotations": ["绣江河公园", "明水古城"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水古城",
    },
    {
        "index": 5,
        "title": "大站水库与平原城市远山全景",
        "caption": "远眺连绵山脉与密集城市建成区，中下方深青绿色宽阔水体与左侧笔直堤坝清晰可见，水面叠印“大站水库”标注。",
        "landmarks": ["大站水库"],
        "original_annotations": ["大站水库"],
        "place_id": None,
        "place_name": "大站水库",
    },
    {
        "index": 6,
        "title": "明水古城、万达广场与唐人中心商圈航拍",
        "caption": "近景俯瞰主城建成区，同框呈现中左明水古城低矮水系片区、中右方形商业综合体万达广场、中下唐人中心及周边高层楼群。",
        "landmarks": ["明水古城", "万达广场", "唐人中心"],
        "original_annotations": ["明水古城", "万达广场", "唐人中心"],
        "place_id": "zq-place-mingshui",
        "place_name": "明水主城",
    },
    {
        "index": 7,
        "title": "章丘政务区、绣源河与山大龙山校区全景",
        "caption": "大范围俯瞰东西向绣源河水体公园与两侧新区格局，叠印“章丘政务区”“华侨城欢乐荟”“地铁8号线车辆段”“绣源河”“山大章丘龙山校区”五处地标。",
        "landmarks": ["章丘政务区", "华侨城欢乐荟", "地铁8号线车辆段", "绣源河", "山大章丘龙山校区"],
        "original_annotations": ["章丘政务区", "华侨城欢乐荟", "地铁8号线车辆段", "绣源河", "山大章丘龙山校区"],
        "place_id": "zq-place-xiuyuanhe",
        "place_name": "绣源河新区",
    },
    {
        "index": 8,
        "title": "章丘区政府、文博中心与章丘体育馆航拍",
        "caption": "政务文体核心区近景俯瞰，清晰标注“章丘区政府”“文博中心”与白色圆形穹顶场馆“章丘体育馆”。",
        "landmarks": ["章丘政务区", "章丘区政府", "文博中心", "章丘体育馆"],
        "original_annotations": ["章丘区政府", "文博中心", "章丘体育馆"],
        "place_id": "zq-place-shuangshan",
        "place_name": "章丘政务区",
    },
    {
        "index": 9,
        "title": "客机机翼视角下的章丘南部风电山地",
        "caption": "客机舷窗视角无叠字纯净全景，右上见山东航空标识翼梢小翼，下方连绵山脊散布白色风力发电机组，山麓可见城市路网与蜿蜒高架桥。",
        "landmarks": ["章丘南部山区"],
        "original_annotations": [],
        "place_id": None,
        "place_name": "章丘南部山区",
    },
    {
        "index": 10,
        "title": "章丘平原城市新区、水体与山峦广角全景",
        "caption": "无叠字高空广角全景，涵盖起伏山峦、棋盘状现代城市新区、大片农田、中左深蓝绿大型水体及在建施工地块。",
        "landmarks": ["章丘全域"],
        "original_annotations": [],
        "place_id": None,
        "place_name": "章丘全域",
    },
    {
        "index": 11,
        "title": "文祖街道山麓风电与互通立交全景",
        "caption": "上半部为沟壑纵横的风电山脉，下半部为山前平原村镇、左侧长段弧形高架与右下大型互通立交，叠印“文祖街道”标注。",
        "landmarks": ["文祖街道"],
        "original_annotations": ["文祖街道"],
        "place_id": "zq-place-wenzu",
        "place_name": "文祖街道",
    },
    {
        "index": 12,
        "title": "文祖街道褶皱山地与山脚村镇中景",
        "caption": "上方三分之二为矗立白色风力发电机组的褶皱山谷，下方山脚平地分布规整村镇住宅、工业厂区与网格农田，叠印“文祖街道”标注。",
        "landmarks": ["文祖街道"],
        "original_annotations": ["文祖街道"],
        "place_id": "zq-place-wenzu",
        "place_name": "文祖街道",
    },
    {
        "index": 13,
        "title": "文祖中学与文祖街道镇区农田航拍",
        "caption": "近景俯瞰梯田丘陵、山谷聚落、网格镇区建筑、塑料大棚与厂区，叠印“文祖中学”与“文祖街道”两处标注。",
        "landmarks": ["文祖街道", "文祖中学"],
        "original_annotations": ["文祖中学", "文祖街道"],
        "place_id": "zq-place-wenzu",
        "place_name": "文祖街道",
    },
    {
        "index": 14,
        "title": "章丘南部山地丘陵、蜿蜒河谷与城镇路网",
        "caption": "无叠字高空广角航拍，斜射光照勾勒山脊明暗纹理，中下部见反光蜿蜒河谷水面、山区线性道路与左侧现代城镇路网。",
        "landmarks": ["章丘南部山区"],
        "original_annotations": [],
        "place_id": None,
        "place_name": "章丘南部山区",
    },
    {
        "index": 15,
        "title": "小清河内河港口码头与跨河高架近景",
        "caption": "无叠字高角度近景俯拍，平直深绿河道北岸设有大型矩形港口园区、长条仓库与岸边红色装卸设施，右侧跨河高架桥南北贯通。",
        "landmarks": ["小清河章丘港区"],
        "original_annotations": [],
        "place_id": "zq-place-xiaoqinghe",
        "place_name": "小清河章丘港区",
    },
)

COLLECTION_PRESETS: dict[str, dict[str, Any]] = {
    "sizhong-2008": {
        "collection_id": "sizhong-2008",
        "group_label": "2008四中与明水老照片",
        "group_short_label": "2008四中与明水",
        "platform": "douyin",
        "video_id": "7725890537546353946",
        "title": "2008 年初章丘四中生活圈与明水城区老照片",
        "summary": "2008 年春节前后重返章丘明水实拍的 31 张纪实老照片，涵盖山东省章丘市第四中学科教楼与校门、西北风面馆、温馨生日屋、章丘百货大楼、明水影院、章丘文化中心、百脉泉广场、百脉泉园与李清照故里牌坊。",
        "author": "纪实的中登",
        "origin_url": "https://v.douyin.com/wu6L-nfGbi4/",
        "canonical_url": "https://www.douyin.com/video/7725890537546353946",
        "captured_year": 2008,
        "time_label": "2008 年初",
        "slides": SIZHONG_SLIDE_PRESETS,
    },
    "aerial-panorama": {
        "collection_id": "aerial-panorama",
        "group_label": "当代章丘高空全景",
        "group_short_label": "当代高空全景",
        "platform": "douyin",
        "video_id": "7724342156693593833",
        "title": "当代章丘高空全景",
        "summary": "从民航客机高空连续俯瞰章丘全域的 15 张全景影像，串联小清河章丘港区、明水古城、绣江河公园、万达广场、唐人中心、章丘政务区、绣源河、山大章丘龙山校区、大站水库以及文祖街道与南部风电山麓。",
        "author": "🌍我在地球的日子✈️",
        "origin_url": "https://v.douyin.com/N2H1wI4li5w/",
        "canonical_url": "https://www.douyin.com/video/7724342156693593833",
        "captured_year": "unknown",
        "time_label": "拍摄年份未知（unknown）",
        "slides": AERIAL_SLIDE_PRESETS,
    },
}


def _validate_http_url(raw_url: Any, label: str) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError(f"{label}: URL is required")
    cleaned = raw_url.strip()
    parts = urlsplit(cleaned)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError(f"{label}: must be a valid http/https URL")
    return cleaned


def _dedup_strings(values: list[Any] | tuple[Any, ...] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        if isinstance(item, str) and item.strip():
            cleaned = item.strip()
            if cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
    return out


def _webp_has_metadata_chunks(data: bytes) -> bool:
    if validate_webp_bytes(data) or len(data) != int.from_bytes(data[4:8], "little") + 8:
        return True
    offset = 12
    while offset + 8 <= len(data):
        kind = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], "little")
        if kind in {b"EXIF", b"XMP "}:
            return True
        offset += 8 + size + size % 2
    return offset != len(data)


def normalize_slide_image(
    raw_bytes: bytes,
    *,
    stem: str,
    label: str,
    output_format: str = "webp",
    webp_quality: int = 92,
) -> tuple[str, str, bytes, int, int, str]:
    """Inspect real image bytes (handling WebP-in-.jpg), strip metadata, and return output info.

    Returns (output_filename, format_label, output_bytes, width, height, sha256).
    """
    if not raw_bytes:
        raise ValueError(f"{label}: empty image file")
    if output_format not in {"webp", "match"}:
        raise ValueError(f"Unsupported output_format: {output_format!r}")

    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise ValueError("Pillow is required to inspect and normalize direct gallery images") from exc

    try:
        with Image.open(io.BytesIO(raw_bytes), formats=["WEBP", "JPEG", "PNG"]) as img:
            detected = (img.format or "").upper()
            if detected not in FORMAT_TO_EXT:
                raise ValueError(f"{label}: unsupported image format {detected!r}")
            if getattr(img, "n_frames", 1) != 1 or img.width < 1 or img.height < 1:
                raise ValueError(f"{label}: must be a single-frame image with positive dimensions")
            img.load()

            # Fast lossless path: already a clean EXIF/XMP-free WebP (even if named .jpg!)
            if detected == "WEBP" and not _webp_has_metadata_chunks(raw_bytes):
                out_bytes = raw_bytes
                width, height = int(img.width), int(img.height)
                out_ext = "webp"
            else:
                transposed = ImageOps.exif_transpose(img)
                target_ext = "webp" if output_format == "webp" else FORMAT_TO_EXT[detected]
                buf = io.BytesIO()
                if target_ext == "webp":
                    mode_img = transposed if transposed.mode in {"RGB", "RGBA"} else transposed.convert("RGB")
                    mode_img.save(buf, format="WEBP", quality=webp_quality, method=4)
                elif target_ext == "jpg":
                    rgb_img = transposed if transposed.mode == "RGB" else transposed.convert("RGB")
                    rgb_img.save(buf, format="JPEG", quality=webp_quality, optimize=True)
                else:
                    png_img = transposed if transposed.mode in {"RGB", "RGBA", "L"} else transposed.convert("RGBA")
                    png_img.save(buf, format="PNG", optimize=True)
                out_bytes = buf.getvalue()
                width, height = int(transposed.width), int(transposed.height)
                out_ext = target_ext
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"{label}: invalid image bytes ({exc})") from exc

    out_filename = f"{stem}.{out_ext}"
    if not SLIDE_OUTPUT_NAME_RE.fullmatch(out_filename):
        raise ValueError(f"{label}: invalid normalized slide filename {out_filename!r}")
    sha256 = hashlib.sha256(out_bytes).hexdigest()
    return out_filename, EXT_TO_FORMAT_LABEL[out_ext], out_bytes, width, height, sha256


def parse_digest_report(report_path: Path | None) -> tuple[dict[int, str], str | None]:
    """Optionally extract per-slide descriptions (**第 N 张**) and short URL from a digest report."""
    if report_path is None or not report_path.exists():
        return {}, None
    if has_linked_path(report_path) or not report_path.is_file():
        raise ValueError(f"{report_path}: report path must be a regular file")

    descriptions: dict[int, str] = {}
    extracted_url: str | None = None
    in_urls = False
    for raw_line in report_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_slide = REPORT_SLIDE_RE.match(line)
        if m_slide:
            idx = int(m_slide.group(1))
            desc = m_slide.group(2).lstrip("　 \t").strip()
            if desc:
                descriptions[idx] = desc
            continue
        if REPORT_URL_SECTION_RE.match(line):
            in_urls = True
            continue
        if in_urls and line.startswith("## "):
            in_urls = False
        if in_urls and line.startswith("- http"):
            candidate = line[2:].strip().split()[0]
            parts = urlsplit(candidate)
            if parts.scheme in {"http", "https"} and parts.netloc:
                extracted_url = candidate
                in_urls = False
    return descriptions, extracted_url


def _ordered_slide_files(collection_dir: Path, metadata: dict[str, Any], label: str) -> list[Path]:
    """Resolve slide files in exact original order, ignoring any duplicate_of markers."""
    if has_linked_path(collection_dir) or not collection_dir.is_dir():
        raise ValueError(f"{label}: collection directory not found or linked: {collection_dir}")

    slide_paths_meta = metadata.get("slide_paths")
    ordered_names: list[str] = []
    seen_lower: set[str] = set()

    if isinstance(slide_paths_meta, list) and slide_paths_meta:
        for idx, raw_entry in enumerate(slide_paths_meta, start=1):
            if not isinstance(raw_entry, str) or not raw_entry.strip():
                raise ValueError(f"{label}: metadata.slide_paths[{idx - 1}] must be a non-empty string")
            base_name = PurePosixPath(raw_entry.replace("\\", "/")).name
            if not SLIDE_INPUT_NAME_RE.fullmatch(base_name):
                raise ValueError(f"{label}: unsafe slide filename {base_name!r} in metadata.slide_paths")
            key = base_name.lower()
            if key in seen_lower:
                raise ValueError(f"{label}: duplicate slide filename {base_name!r} in metadata.slide_paths")
            seen_lower.add(key)
            ordered_names.append(base_name)
    else:
        candidates: list[tuple[int, str]] = []
        for child in collection_dir.iterdir():
            if not child.is_file() or has_linked_path(child):
                continue
            m = SLIDE_INPUT_NAME_RE.fullmatch(child.name)
            if m:
                candidates.append((int(m.group(2)), child.name))
        candidates.sort(key=lambda pair: (pair[0], pair[1].lower()))
        for _, name in candidates:
            ordered_names.append(name)

    if not ordered_names:
        raise ValueError(f"{label}: no slide_XX.(jpg|jpeg|png|webp) files found in {collection_dir}")

    expected_total = metadata.get("total_slides")
    if isinstance(expected_total, int) and not isinstance(expected_total, bool):
        if len(ordered_names) != expected_total:
            raise ValueError(
                f"{label}: found {len(ordered_names)} slides but metadata.total_slides declares {expected_total}"
            )

    resolved_files: list[Path] = []
    dir_resolved = collection_dir.resolve()
    for name in ordered_names:
        file_path = collection_dir / name
        if has_linked_path(file_path) or not file_path.is_file():
            raise ValueError(f"{label}: missing or linked slide file {name!r}")
        if not file_path.resolve().is_relative_to(dir_resolved):
            raise ValueError(f"{label}: slide file escapes collection directory: {name!r}")
        resolved_files.append(file_path)
    return resolved_files


def _check_no_sensitive_manifest_content(payload: dict[str, Any], label: str = "data/direct_gallery.json") -> None:
    serialized = json.dumps(payload, ensure_ascii=False)
    allowed_slugs = set(CANONICAL_BOOK_SLUGS.values())
    for token in DRIVE_ID_RE.findall(serialized):
        if token not in allowed_slugs:
            raise ValueError(f"{label}: suspected Google Drive file ID leak ({token[:8]}...)")
    if re.search(r"(?:drive|docs)\.google\.com/(?:[^\s\"<>]*)?(?:/d/|folders/|[?&]id=)", serialized, re.I):
        raise ValueError(f"{label}: Google Drive URL reference is forbidden")
    for desc, pattern in FORBIDDEN_TEXT_PATTERNS:
        if pattern.search(serialized):
            raise ValueError(f"{label}: detected {desc}")
    ip_match = IPV4_TOKEN_RE.search(serialized)
    if ip_match:
        raise ValueError(f"{label}: IPv4 address ({ip_match.group(0)}) must not appear in deployment manifest")

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k.lower() in PRIVATE_KEYS or k.lower() in {"resolved_url", "slide_paths", "keyframes"}:
                    raise ValueError(f"{label}: forbidden private key {k!r}")
                if k.lower() == "place_id" and v is not None:
                    if not isinstance(v, str) or NUMERIC_PLACE_ID_RE.fullmatch(v) or not SEMANTIC_PLACE_ID_RE.fullmatch(v):
                        raise ValueError(f"{label}: invalid place_id {v!r}")
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(payload)


def _clean_original_title(raw_title: Any) -> str | None:
    if not isinstance(raw_title, str) or not raw_title.strip():
        return None
    # Strip trailing hashtag blocks while keeping the author's narrative sentence intact
    cleaned = re.sub(r"(?:\s*#[^\s#]+)+\s*$", "", raw_title.strip()).strip()
    return cleaned or raw_title.strip()


def build_collection_entry(
    *,
    collection_id: str,
    collection_dir: Path,
    preset: dict[str, Any] | None = None,
    report_path: Path | None = None,
    output_format: str = "webp",
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Build one collection manifest object and its normalized image blobs."""
    if not COLLECTION_ID_RE.fullmatch(collection_id):
        raise ValueError(f"Invalid collection_id: {collection_id!r}")
    if has_linked_path(collection_dir) or not collection_dir.is_dir():
        raise ValueError(f"{collection_id}: missing or linked directory {collection_dir}")

    meta_path = collection_dir / "metadata.json"
    metadata: dict[str, Any] = {}
    if meta_path.exists():
        if has_linked_path(meta_path) or not meta_path.is_file():
            raise ValueError(f"{collection_id}: metadata.json must be a regular file")
        loaded = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        if not isinstance(loaded, dict):
            raise ValueError(f"{collection_id}: metadata.json must contain a JSON object")
        metadata = loaded

    # Explicitly ignore any duplicate_of / duplicate submission flags so every slide is included.
    slide_files = _ordered_slide_files(collection_dir, metadata, collection_id)
    report_descs, report_short_url = parse_digest_report(report_path)

    video_id = str(metadata.get("video_id") or (preset or {}).get("video_id") or "").strip() or None
    effective_preset = preset
    if effective_preset is None and video_id:
        effective_preset = next(
            (p for p in COLLECTION_PRESETS.values() if p.get("video_id") == video_id),
            None,
        )
    p = effective_preset or {}

    platform = str(metadata.get("platform") or p.get("platform") or "douyin").strip().lower()
    if platform not in ALLOWED_PLATFORMS:
        platform = "unknown"

    author = str(metadata.get("author") or p.get("author") or "").strip()
    if not author:
        raise ValueError(f"{collection_id}: author attribution is required")

    raw_meta_url = metadata.get("origin_url") or metadata.get("source_url")
    origin_url = _validate_http_url(
        p.get("origin_url") or report_short_url or raw_meta_url,
        f"{collection_id}.origin_url",
    )
    canonical_raw = p.get("canonical_url") or (
        f"https://www.douyin.com/video/{video_id}" if platform == "douyin" and video_id else raw_meta_url
    )
    canonical_url = _validate_http_url(canonical_raw, f"{collection_id}.canonical_url") if canonical_raw else None

    group_label = str(p.get("group_label") or metadata.get("group_label") or collection_id).strip()
    group_short_label = str(p.get("group_short_label") or group_label).strip()
    title = str(p.get("title") or _clean_original_title(metadata.get("title")) or group_label).strip()
    original_title = _clean_original_title(metadata.get("title"))
    summary = str(p.get("summary") or metadata.get("summary") or "").strip() or None

    captured_year = p.get("captured_year", metadata.get("captured_year", "unknown"))
    if captured_year is None or captured_year == "" or captured_year == "unknown":
        captured_year = "unknown"
        default_time_label = "拍摄年份未知（unknown）"
    elif isinstance(captured_year, int) and not isinstance(captured_year, bool) and 1840 <= captured_year <= 2100:
        default_time_label = f"{captured_year} 年"
    else:
        raise ValueError(f"{collection_id}: invalid captured_year {captured_year!r}")
    time_label = str(p.get("time_label") or metadata.get("time_label") or default_time_label).strip()

    preset_slides_by_idx: dict[int, dict[str, Any]] = {
        int(s["index"]): s for s in (p.get("slides") or ()) if isinstance(s, dict) and "index" in s
    }
    meta_slides_by_idx: dict[int, dict[str, Any]] = {}
    if isinstance(metadata.get("slides"), list):
        for idx, raw_s in enumerate(metadata["slides"], start=1):
            if isinstance(raw_s, dict):
                meta_slides_by_idx[int(raw_s.get("index") or idx)] = raw_s

    slide_count = len(slide_files)
    slides_out: list[dict[str, Any]] = []
    blobs_out: dict[str, bytes] = {}
    collection_landmarks: list[str] = []

    for idx, slide_file in enumerate(slide_files, start=1):
        m_name = SLIDE_INPUT_NAME_RE.fullmatch(slide_file.name)
        assert m_name is not None
        stem = f"slide_{int(m_name.group(2)):02d}" if len(m_name.group(2)) <= 2 else m_name.group(1).lower()
        out_fname, fmt_label, out_bytes, width, height, sha256 = normalize_slide_image(
            slide_file.read_bytes(),
            stem=stem,
            label=f"{collection_id}/{slide_file.name}",
            output_format=output_format,
        )
        rel_path = f"assets/gallery/{collection_id}/{out_fname}"
        blobs_out[rel_path] = out_bytes

        s_meta = meta_slides_by_idx.get(idx, {})
        s_preset = preset_slides_by_idx.get(idx, {})

        landmarks = _dedup_strings(s_meta.get("landmarks") or s_preset.get("landmarks"))
        annotations = _dedup_strings(
            s_meta.get("original_annotations")
            if s_meta.get("original_annotations") is not None
            else s_preset.get("original_annotations")
        )
        for lm in landmarks:
            if lm not in collection_landmarks:
                collection_landmarks.append(lm)

        slide_title = str(s_meta.get("title") or s_preset.get("title") or "").strip()
        if not slide_title:
            lead = "、".join((landmarks or annotations)[:2])
            slide_title = f"{title} · 第 {idx}/{slide_count} 张" + (f"（{lead}）" if lead else "")

        slide_caption = (
            str(s_meta.get("caption") or s_preset.get("caption") or report_descs.get(idx) or "").strip() or None
        )
        place_id = s_meta.get("place_id") if "place_id" in s_meta else s_preset.get("place_id")
        if place_id is not None:
            if not isinstance(place_id, str) or NUMERIC_PLACE_ID_RE.fullmatch(place_id) or not SEMANTIC_PLACE_ID_RE.fullmatch(place_id):
                raise ValueError(f"{collection_id}/{slide_file.name}: invalid semantic place_id {place_id!r}")
        place_name = str(
            s_meta.get("place_name") or s_preset.get("place_name") or (landmarks[0] if landmarks else "章丘")
        ).strip()

        slide_id = f"{collection_id}--{stem}"
        slides_out.append(
            {
                "slide_id": slide_id,
                "asset_id": slide_id,
                "collection_id": collection_id,
                "group_label": group_label,
                "group_short_label": group_short_label,
                "platform": platform,
                "index": idx,
                "frame_number": idx,
                "slide_count": slide_count,
                "filename": out_fname,
                "format": fmt_label,
                "path": rel_path,
                "sha256": sha256,
                "width": width,
                "height": height,
                "title": slide_title,
                "caption": slide_caption,
                "author": author,
                "origin_url": origin_url,
                "canonical_url": canonical_url,
                "captured_year": captured_year,
                "time_label": time_label,
                "landmarks": landmarks,
                "original_annotations": annotations,
                "place_id": place_id,
                "place_name": place_name,
            }
        )

    collection_obj = {
        "collection_id": collection_id,
        "group_label": group_label,
        "group_short_label": group_short_label,
        "platform": platform,
        "video_id": video_id,
        "title": title,
        "original_title": original_title,
        "summary": summary,
        "author": author,
        "origin_url": origin_url,
        "canonical_url": canonical_url,
        "captured_year": captured_year,
        "time_label": time_label,
        "slide_count": slide_count,
        "landmarks": collection_landmarks,
        "slides": slides_out,
    }
    return collection_obj, blobs_out


def build_direct_gallery(
    *,
    site_output: Path,
    staging_dir: Path | None = None,
    sizhong_dir: Path | None = None,
    aerial_dir: Path | None = None,
    build_public_first: bool = False,
    site_source: Path = ROOT / "site",
    output_format: str = "webp",
) -> dict[str, Any]:
    """Generate data/direct_gallery.json and assets/gallery/* inside a built site output directory."""
    if has_linked_path(site_output):
        raise ValueError(f"Refusing linked site_output path: {site_output}")

    repo_site_resolved = (ROOT / "site").resolve()
    output_resolved = site_output.resolve()
    if output_resolved == repo_site_resolved or output_resolved.is_relative_to(repo_site_resolved):
        raise ValueError(
            "Refusing to write deployment gallery artifacts inside the Git-tracked site/ directory; "
            "pass a separate build output directory (e.g. dist/public)."
        )

    if build_public_first:
        build_public_site(site_source, site_output)
    elif not (site_output / "index.html").is_file():
        raise ValueError(
            f"{site_output}: missing index.html (run scripts/build_public.py --output {site_output} first, "
            "or pass --build-public)"
        )

    resolved_sizhong = sizhong_dir if sizhong_dir is not None else (staging_dir / "sizhong" if staging_dir else None)
    resolved_aerial = aerial_dir if aerial_dir is not None else (staging_dir / "aerial" if staging_dir else None)
    if resolved_sizhong is None or resolved_aerial is None:
        raise ValueError("Provide --staging-dir (containing sizhong/ and aerial/) or both --sizhong-dir and --aerial-dir")

    sizhong_report = (staging_dir / "reports" / "sizhong-report") if staging_dir else None
    aerial_report = (staging_dir / "reports" / "aerial-report") if staging_dir else None

    collections: list[dict[str, Any]] = []
    all_blobs: dict[str, bytes] = {}
    all_landmarks: list[str] = []

    for cid, cdir, rep in (
        ("sizhong-2008", resolved_sizhong, sizhong_report),
        ("aerial-panorama", resolved_aerial, aerial_report),
    ):
        col_obj, col_blobs = build_collection_entry(
            collection_id=cid,
            collection_dir=cdir,
            preset=COLLECTION_PRESETS[cid],
            report_path=rep if rep and rep.is_file() else None,
            output_format=output_format,
        )
        collections.append(col_obj)
        all_blobs.update(col_blobs)
        for lm in col_obj["landmarks"]:
            if lm not in all_landmarks:
                all_landmarks.append(lm)

    total_slides = sum(c["slide_count"] for c in collections)
    manifest_payload: dict[str, Any] = {
        "schema_version": 1,
        "direct_exhibition": True,
        "title": "章丘实景与高空全景影像集",
        "total_collections": len(collections),
        "total_slides": total_slides,
        "landmarks": all_landmarks,
        "collections": collections,
    }
    _check_no_sensitive_manifest_content(manifest_payload)

    manifest_bytes = (json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    expected_gallery_files = set(all_blobs.keys())

    for rel_path, blob in sorted(all_blobs.items()):
        dest = site_output.joinpath(*PurePosixPath(rel_path).parts)
        write_atomic(dest, blob)

    gallery_root = site_output / "assets" / "gallery"
    if gallery_root.exists():
        for existing in sorted(gallery_root.rglob("*"), reverse=True):
            if existing.is_symlink():
                raise ValueError(f"{existing}: unexpected symlink inside assets/gallery")
            if existing.is_file():
                rel = existing.relative_to(site_output).as_posix()
                if rel not in expected_gallery_files:
                    existing.unlink()
            elif existing.is_dir() and not any(existing.iterdir()):
                existing.rmdir()

    manifest_dest = site_output / "data" / "direct_gallery.json"
    write_atomic(manifest_dest, manifest_bytes)

    return {
        "site_output": str(output_resolved),
        "manifest": "data/direct_gallery.json",
        "total_collections": len(collections),
        "total_slides": total_slides,
        "collections": [
            {
                "collection_id": c["collection_id"],
                "group_label": c["group_label"],
                "slide_count": c["slide_count"],
                "author": c["author"],
                "origin_url": c["origin_url"],
            }
            for c in collections
        ],
        "gallery_bytes": len(manifest_bytes) + sum(map(len, all_blobs.values())),
    }


def verify_direct_gallery(site_output: Path) -> dict[str, Any]:
    """Verify an already-built direct gallery bundle inside site_output."""
    if has_linked_path(site_output) or not site_output.is_dir():
        raise ValueError(f"{site_output}: missing or linked site directory")
    manifest_path = site_output / "data" / "direct_gallery.json"
    if has_linked_path(manifest_path) or not manifest_path.is_file():
        raise ValueError(f"{manifest_path}: missing direct gallery manifest")

    payload = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or payload.get("direct_exhibition") is not True:
        raise ValueError("data/direct_gallery.json: invalid root header")
    _check_no_sensitive_manifest_content(payload)

    collections = payload.get("collections")
    if not isinstance(collections, list) or not collections:
        raise ValueError("data/direct_gallery.json: collections must be a non-empty list")

    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Pillow is required to verify direct gallery images") from exc

    verified_slides = 0
    for col in collections:
        if not isinstance(col, dict) or not isinstance(col.get("slides"), list):
            raise ValueError("data/direct_gallery.json: invalid collection entry")
        cid = col.get("collection_id")
        if not isinstance(cid, str) or not COLLECTION_ID_RE.fullmatch(cid):
            raise ValueError(f"Invalid collection_id {cid!r}")
        if col.get("slide_count") != len(col["slides"]):
            raise ValueError(f"{cid}: slide_count mismatch")
        for idx, slide in enumerate(col["slides"], start=1):
            rel = slide.get("path")
            if not isinstance(rel, str) or not re.fullmatch(
                rf"assets/gallery/{re.escape(cid)}/slide_\d{{2,3}}\.(?:webp|jpg|jpeg|png)",
                rel,
            ):
                raise ValueError(f"{cid}[{idx}]: invalid slide path {rel!r}")
            img_path = site_output.joinpath(*PurePosixPath(rel).parts)
            if has_linked_path(img_path) or not img_path.is_file():
                raise ValueError(f"{rel}: missing or linked image file")
            data = img_path.read_bytes()
            if hashlib.sha256(data).hexdigest() != slide.get("sha256"):
                raise ValueError(f"{rel}: sha256 mismatch")
            if rel.endswith(".webp") and _webp_has_metadata_chunks(data):
                raise ValueError(f"{rel}: invalid WebP header or unstripped EXIF/XMP metadata")
            with Image.open(io.BytesIO(data), formats=["WEBP", "JPEG", "PNG"]) as im:
                if im.size != (slide.get("width"), slide.get("height")):
                    raise ValueError(f"{rel}: dimensions {im.size} differ from manifest")
                actual_ext = FORMAT_TO_EXT.get((im.format or "").upper())
                if actual_ext and PurePosixPath(rel).suffix.lstrip(".").lower().replace("jpeg", "jpg") != actual_ext:
                    raise ValueError(f"{rel}: file extension does not match actual image format {im.format}")
                im.load()
            verified_slides += 1

    if payload.get("total_slides") != verified_slides:
        raise ValueError(f"total_slides ({payload.get('total_slides')}) != verified slides ({verified_slides})")

    return {
        "verified": True,
        "total_collections": len(collections),
        "total_slides": verified_slides,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--staging-dir",
        type=Path,
        help="Staging media root containing sizhong/ and aerial/ subdirectories (and optional reports/)",
    )
    parser.add_argument("--sizhong-dir", type=Path, help="Explicit directory for the 31-slide 2008 Sizhong/Mingshui set")
    parser.add_argument("--aerial-dir", type=Path, help="Explicit directory for the 15-slide contemporary aerial set")
    parser.add_argument(
        "--site-output",
        type=Path,
        required=True,
        help="Built site output directory (outside Git-tracked site/) where data/direct_gallery.json and assets/gallery/ are written",
    )
    parser.add_argument(
        "--build-public",
        action="store_true",
        help="Run build_public_site(site/, --site-output) first before bundling the direct gallery",
    )
    parser.add_argument(
        "--site-source",
        type=Path,
        default=ROOT / "site",
        help="Source site template directory when --build-public is used (default: repo site/)",
    )
    parser.add_argument(
        "--output-format",
        choices=("webp", "match"),
        default="webp",
        help="Normalize output images to .webp (lossless copy when already WebP; default: webp) or match detected format",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify an existing direct gallery bundle in --site-output without writing files",
    )
    args = parser.parse_args(argv)
    try:
        if args.verify:
            result = verify_direct_gallery(args.site_output)
        else:
            result = build_direct_gallery(
                site_output=args.site_output,
                staging_dir=args.staging_dir,
                sizhong_dir=args.sizhong_dir,
                aerial_dir=args.aerial_dir,
                build_public_first=args.build_public,
                site_source=args.site_source,
                output_format=args.output_format,
            )
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
