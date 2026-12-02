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
    {
        "source_id": "ZQ-S020",
        "book_slug": "20-zhangqiu-wenshi-01",
        "title": "章丘文史资料（第1辑）",
        "short_title": "文史资料 第1辑",
        "subtitle": "中国人民政治协商会议山东省章丘县委员会文史资料组编 · 1983 年",
        "category": "文史资料",
        "description": "章丘政协文史资料创刊首辑，收录《章丘旧军孟史料》、锦屏王与三德范惨案、章丘首支抗日武装、李清照里籍考、李开先传略及明水香稻、章丘大葱专题史料。",
        "suggested_topics": ["旧军孟氏", "锦屏王", "三德范惨案", "抗日武装", "李清照与李开先", "明水香稻与大葱"],
    },
    {
        "source_id": "ZQ-S021",
        "book_slug": "21-zhangqiu-wenshi-02",
        "title": "章丘文史资料（第2辑）",
        "short_title": "文史资料 第2辑",
        "subtitle": "中国人民政治协商会议山东省章丘县委员会文史资料委员会编 · 1984 年",
        "category": "文史资料",
        "description": "按十大栏目分类编纂，涵盖高盘之（高亦吾）与西关高氏、辛铸九、煤矿掠夺与利达煤矿、十三烈士与翟家庄惨案、回汉关系、章丘五音戏、章丘八大景、龙山小米与章丘烤肉。",
        "suggested_topics": ["高盘之与西关高氏", "辛铸九", "埠村煤矿", "章丘五音戏", "回汉民俗", "章丘八大景"],
    },
    {
        "source_id": "ZQ-S022",
        "book_slug": "22-zhangqiu-wenshi-03",
        "title": "章丘文史资料（第3辑）",
        "short_title": "文史资料 第3辑",
        "subtitle": "中国人民政治协商会议山东省章丘县委员会文史资料研究委员会编 · 1985 年",
        "category": "文史资料",
        "description": "收录郭恒祥、伦桂香、马云亭、任家庄战斗及章历边境武工队抗战史料，兼载清末举人宋锦来、菅菊仁及章丘中医世家、立达中学、水利民俗与民国匪患纪实。",
        "suggested_topics": ["郭恒祥与伦桂香", "章历武工队", "宋锦来与菅菊仁", "章丘中医世家", "牛码村洗劫", "民国地方史"],
    },
    {
        "source_id": "ZQ-S023",
        "book_slug": "23-zhangqiu-wenshi-04",
        "title": "章丘文史资料（第4辑·章丘旧军孟）",
        "short_title": "文史资料 第4辑",
        "subtitle": "政协章丘县文史资料研究委员会编 · 1987 年（正题《章丘旧军孟》）",
        "category": "文史资料",
        "description": "依据扉页实录定名《章丘旧军孟》的宗族商帮专集，采访近百位亲历者并结合支谱账簿，详述旧军孟氏四大支系、庄园土地与瑞蚨祥、谦祥益等祥字号商业兴衰。",
        "suggested_topics": ["旧军孟氏", "瑞蚨祥与谦祥益", "孟洛川", "宗族堂号", "近代鲁商", "旧军古镇"],
    },
    {
        "source_id": "ZQ-S024",
        "book_slug": "24-zhangqiu-wenshi-05-tiejiang",
        "title": "章丘文史资料（第5辑·章丘铁匠）",
        "short_title": "文史资料 第5辑",
        "subtitle": "政协章丘县文史资料研究委员会编 · 1988 年",
        "category": "文史资料",
        "description": "以铁匠史话、缘起、忆昔抚今、锻造企业四板块系统抢救章丘打铁口述史，记录传统村落炉坊、闯关东外迁谋生、特色锻件与当代机械锻造工业跃迁。",
        "suggested_topics": ["章丘铁匠", "冶铁渊源", "旧军万盛炉", "闯关东打铁", "锻造企业", "传统工艺"],
    },
    {
        "source_id": "ZQ-S025",
        "book_slug": "25-zhangqiu-wenshi-06-meikuang",
        "title": "章丘文史资料（第6辑·章丘煤矿史料）",
        "short_title": "文史资料 第6辑",
        "subtitle": "政协章丘县文史资料研究委员会编；牛汝章主编 · 1989 年",
        "category": "文史资料",
        "description": "专题汇集文祖、埠村、天尊院煤田近现代开发档案与口碑史料，梳理旭华、上庄、官庄、利达等煤矿经营变迁、矿工苦难与罢工抗争及炭贩堆商体系。",
        "suggested_topics": ["章丘煤田", "埠村与文祖煤矿", "旭华与利达煤矿", "矿工口述", "炭贩与堆商", "近现代工业"],
    },
    {
        "source_id": "ZQ-S026",
        "book_slug": "26-zhangqiu-wenshi-07-likaixian",
        "title": "章丘文史资料（第7辑·李开先年谱）",
        "short_title": "文史资料 第7辑",
        "subtitle": "政协章丘县文史资料研究委员会编；牛汝章主编；明兆乙编辑 · 1990 年",
        "category": "文史资料",
        "description": "参引《李开先集》《李氏族谱》及方志编纂的明代戏曲家、文学家李开先编年谱录，依年详纪其出仕之前、宦海生涯与罢归章丘林泉二十七年之交游著述。",
        "suggested_topics": ["李开先", "明代文学戏曲", "中麓山人", "章丘人物年谱", "嘉靖八才子", "明代乡邦文献"],
    },
    {
        "source_id": "ZQ-S027",
        "book_slug": "27-zhangqiu-wenshi-08",
        "title": "章丘文史资料（第8辑）",
        "short_title": "文史资料 第8辑",
        "subtitle": "政协章丘文史资料研究委员会编；牛汝章主编 · 1991 年",
        "category": "文史资料",
        "description": "收九大栏目 41 篇文稿及书评，涵盖高亦吾与周恩来师承、革命菁萃、十大章丘中医名家与中药铺、山东军政大学在旧军、绣江中学、梨园戏曲及民国日伪史实。",
        "suggested_topics": ["高亦吾与周恩来", "章丘中医名家", "山东军政大学", "绣江中学", "章丘梆子", "民国日伪史迹"],
    },
    {
        "source_id": "ZQ-S028",
        "book_slug": "28-zhangqiu-wenshi-09",
        "title": "章丘文史资料（第9辑）",
        "short_title": "文史资料 第9辑",
        "subtitle": "政协章丘市文史委员会编；牛汝章、王者秀主编 · 1992 年",
        "category": "文史资料",
        "description": "分设革命春秋、杏坛佳话、电影戏剧、古今评说、史海探赜、乱世枭雄、宗教信仰七大栏目，记录辛葭舟、孟云桥、周姑子戏、史家铁盐务及《四库全书》章丘人著作考述。",
        "suggested_topics": ["辛葭舟", "孟云桥与教育", "周姑子戏", "史家铁盐务", "历代名贤考述", "宗教信仰"],
    },
    {
        "source_id": "ZQ-S029",
        "book_slug": "29-zhangqiu-wenshi-10-xinshi",
        "title": "章丘文史资料（第10辑·辛氏三代）",
        "short_title": "文史资料 第10辑",
        "subtitle": "政协章丘市文史委员会编；牛汝章主编 · 1993 年（正题《辛氏三代》）",
        "category": "文史资料",
        "description": "聚焦章丘辛氏家族辛铸九、辛葭舟、辛锐（含辛曙明、辛树声）三代由旧仕商家庭投身民主革命与抗战献身的专题口述汇编，保留珍贵历史遗像。",
        "suggested_topics": ["辛氏三代", "辛铸九", "辛葭舟", "辛锐烈士", "抗战英烈", "口述家史"],
    },
    {
        "source_id": "ZQ-S030",
        "book_slug": "30-zhangqiu-wenshi-12-minsu",
        "title": "章丘文史资料（第12辑·章丘民俗）",
        "short_title": "文史资料 第12辑",
        "subtitle": "政协章丘市文史资料研究委员会编；杲传安主编 · 1996 年",
        "category": "民俗与社会",
        "description": "按“亲历、亲见、亲闻”口碑原则系统抢救明清至建国前章丘衣食住行、岁时节令、婚丧礼仪、方言土语、三德范扮玩、传统庙会与回族习俗。",
        "suggested_topics": ["章丘民俗", "岁时节令", "婚丧礼仪", "章丘方言", "三德范扮玩", "传统庙会"],
    },
    {
        "source_id": "ZQ-S031",
        "book_slug": "31-zhangqiu-wenshi-13-laozihao",
        "title": "章丘文史资料（第13辑·章丘老字号）",
        "short_title": "文史资料 第13辑",
        "subtitle": "政协章丘市文史资料研究委员会编；杲传安主编 · 1997 年",
        "category": "商业与经济史",
        "description": "收录 46 篇章丘工商老字号专题史料，覆盖东矾硫太和堂、枣园史家盐务、黄家烤肉、章丘城三和堂/半积堂中药铺、酱园酒坊与铁炉商号。",
        "suggested_topics": ["章丘老字号", "东矾硫太和堂", "史家盐务", "黄家烤肉", "传统中药铺", "工商业史"],
    },
    {
        "source_id": "ZQ-S032",
        "book_slug": "32-zhangqiu-dangshi-dashiji-1949-1992",
        "title": "中共章丘党史大事记（1949.10—1992.10）",
        "short_title": "中共章丘党史大事记",
        "subtitle": "中共章丘市委党史资料征集研究委员会编 · 济南出版社 1997 年",
        "category": "党史与当代编年",
        "description": "逐月逐日编年纪述建国初至 1992 年撤县设市期间章丘区划调整、章历县并入、历次隶属变迁、工农业建设、改革开放与全国依法治村经验。",
        "suggested_topics": ["章丘党史", "建国后行政区划", "章历县并入", "撤县设市", "依法治村", "明水开发区"],
    },
    {
        "source_id": "ZQ-S033",
        "book_slug": "33-zhangqiu-weishengzhi",
        "title": "章丘卫生志",
        "short_title": "章丘卫生志",
        "subtitle": "章丘卫生志编纂委员会编 · 山东省地图出版社 2007 年（下限 2005 年）",
        "category": "专业志书",
        "description": "章丘首部医药卫生专业志，设 13 篇并含概述、大事记与附录，系统记述明清名医与章丘中药帮（三和堂、德和栈等）、医疗防疫体系、中西医发展及基层卫生变迁。",
        "suggested_topics": ["章丘医药史", "章丘中药帮", "历代名医", "医疗卫生机构", "防疫与公共卫生", "农村合作医疗"],
    },
    {
        "source_id": "ZQ-S034",
        "book_slug": "34-xiaer-wenming-xiangzihao",
        "title": "遐迩闻名的祥字号",
        "short_title": "遐迩闻名的祥字号",
        "subtitle": "山东省/济南市/章丘县政协文史资料委员会合编 · 济南出版社 1991 年",
        "category": "商帮与家族史",
        "description": "省、市、县三级政协联合编纂的旧军孟氏“祥”字号商业史料专辑，在县第 4 辑基础上大幅扩充京津济青烟汉等地瑞蚨祥、谦祥益、泉祥与隆祥等商号口碑档案。",
        "suggested_topics": ["旧军孟氏", "祥字号商帮", "瑞蚨祥", "谦祥益", "泉祥茶庄", "民族工商业史"],
    },
    {
        "source_id": "ZQ-S035",
        "book_slug": "35-chengziya-1934",
        "title": "城子崖：山东历城县龙山镇之黑陶文化遗址",
        "short_title": "城子崖（1934原报告）",
        "subtitle": "傅斯年、李济、董作宾、梁思永、吴金鼎、郭宝钧、刘屿霞著 · 中央研究院历史语言研究所 1934 年",
        "category": "文物考古",
        "description": "中国现代田野考古学奠基原典（《中国考古报告集之一种》），详实记录 1930—1931 年城子崖两次科学发掘的地层、城垣、黑陶谱系、卜骨与遗物实测图版。",
        "suggested_topics": ["城子崖遗址", "1934发掘报告", "龙山黑陶", "李济与梁思永", "吴金鼎", "卜骨与城垣"],
    },
    {
        "source_id": "ZQ-S036",
        "book_slug": "36-shengdi-zhiguang-chengziya",
        "title": "圣地之光：城子崖遗址发掘记",
        "short_title": "圣地之光·城子崖",
        "subtitle": "石舒波、于桂军著",
        "category": "考古学术",
        "description": "全景回顾城子崖遗址自 1928 年发现、1930—1931 年首掘至 1990 年代复查发现龙山、岳石、周代三叠城址的百年考古历程与学人往事。",
        "suggested_topics": ["城子崖发掘史", "吴金鼎发现经过", "1990复查三叠城", "龙山文化命名", "考古学史"],
    },
    {
        "source_id": "ZQ-S037",
        "book_slug": "37-lichu-dongfang-jiaojia",
        "title": "礼出东方：山东焦家遗址考古发现",
        "short_title": "礼出东方·焦家遗址",
        "subtitle": "王春法主编",
        "category": "文物考古",
        "description": "系统呈现章丘龙山街道焦家遗址大汶口文化中晚期大型夯土城垣、高等级贵族大墓、重棺葬具及精美玉器彩陶白陶礼器群的一手考古成果。",
        "suggested_topics": ["焦家遗址", "大汶口文化晚期", "史前城址与壕沟", "玉器与白陶礼制", "海岱文明起源"],
    },
    {
        "source_id": "ZQ-S038",
        "book_slug": "38-jiqing-gaosu-zhangqiu-kaogu",
        "title": "济青高级公路章丘工段考古发掘报告集",
        "short_title": "济青公路章丘考古报告",
        "subtitle": "山东省文物考古研究所编",
        "category": "文物考古",
        "description": "汇集济青高速公路章丘段抢救性考古发掘一手田野报告，涵盖王推官、邢亭山、马安、宁家埠等北辛、大汶口、龙山、岳石及周汉遗址地层与测年数据。",
        "suggested_topics": ["王推官遗址", "邢亭山遗址", "宁家埠遗址", "田野考古报告", "史前至周汉地层"],
    },
    {
        "source_id": "ZQ-S039",
        "book_slug": "39-haidai-kaogu-05",
        "title": "海岱考古（第5辑）",
        "short_title": "海岱考古 第5辑",
        "subtitle": "山东省文物考古研究所编",
        "category": "考古学术",
        "description": "收录山东海岱地区及济南章丘周边史前至秦汉重要遗址发掘简报、聚落形态与器物分期专题研究报告。",
        "suggested_topics": ["海岱考古", "田野发掘报告", "章丘及周边遗址", "器物分期", "聚落考古"],
    },
    {
        "source_id": "ZQ-S040",
        "book_slug": "40-haidai-kaogu-07",
        "title": "海岱考古（第7辑）",
        "short_title": "海岱考古 第7辑",
        "subtitle": "山东省文物考古研究所编",
        "category": "考古学术",
        "description": "续编山东海岱地区新石器时代至汉唐重要田野考古发掘资料与区域文明演进综合研究论文。",
        "suggested_topics": ["海岱考古", "考古发掘报告", "早期文明", "墓葬与城址", "科技考古"],
    },
    {
        "source_id": "ZQ-S041",
        "book_slug": "41-jinan-kaogu-tuji",
        "title": "济南考古图记",
        "short_title": "济南考古图记",
        "subtitle": "李铭主编",
        "category": "文物考古",
        "description": "以图录与考释梳理济南及章丘重大考古发现，重点涵盖西河、小荆山、城子崖、女郎山战国墓、洛庄汉王陵陪葬坑、危山汉代彩绘兵马俑与东平陵故城。",
        "suggested_topics": ["洛庄汉墓", "危山兵马俑", "西河与小荆山", "女郎山与东平陵", "济南章丘考古图录"],
    },
    {
        "source_id": "ZQ-S042",
        "book_slug": "42-fengyu-qichangcheng",
        "title": "风雨齐长城",
        "short_title": "风雨齐长城",
        "subtitle": "于德普主编",
        "category": "历史地理与古迹",
        "description": "全线踏查春秋战国齐长城走向、关隘城堡、军事防御体系与沿线风物，详述章丘段山脊城垣、锦屏山/长城岭关口、铺舍与周边古村落。",
        "suggested_topics": ["齐长城", "章丘段城垣", "长城岭与锦屏山", "关隘烽燧", "实地踏查"],
    },
    {
        "source_id": "ZQ-S043",
        "book_slug": "43-qichangcheng-manhua",
        "title": "齐长城漫话",
        "short_title": "齐长城漫话",
        "subtitle": "张华松、王绪和著",
        "category": "历史地理与古迹",
        "description": "结合文献考据与田野调查通俗阐释齐长城修筑年代、分段里程、关塞建置与齐鲁历史地理演变，为校准齐长城章丘段端点与里程口径提供依据。",
        "suggested_topics": ["齐长城修筑史", "分段里程考辨", "关塞古道", "齐鲁军事地理", "文化遗产保护"],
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


RCLONE_NOT_FOUND_EXIT_CODES = {3, 4}


def _load_json_via_rclone(
    rclone_bin: str,
    remote_path: str,
    *,
    allow_missing: bool = True,
    timeout: int = 90,
) -> dict[str, Any] | None:
    proc = subprocess.run(
        [rclone_bin, "cat", remote_path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        if allow_missing and proc.returncode in RCLONE_NOT_FOUND_EXIT_CODES:
            return None
        stderr = (proc.stderr or "").strip()
        raise RuntimeError(
            f"rclone cat failed for {remote_path} (exit {proc.returncode}): {stderr or 'no stderr'}"
        )
    if not proc.stdout.strip():
        return None
    data = json.loads(proc.stdout)
    return data if isinstance(data, dict) else None


def fetch_metadata_batch_via_rclone(
    rclone_bin: str,
    remote_base: str,
    *,
    specs: list[dict[str, Any]] | None = None,
    transfers: int = 8,
    timeout: int = 180,
) -> dict[str, dict[str, Any]]:
    """Fetch all <book_slug>/metadata.json files in a single rclone batch command."""
    specs = specs or BOOK_CATALOG_SPECS
    clean_remote = remote_base.rstrip("/")
    with tempfile.TemporaryDirectory(prefix="zq-mineru-meta-") as tmp:
        tmp_dir = Path(tmp)
        proc = subprocess.run(
            [
                rclone_bin,
                "copy",
                clean_remote,
                str(tmp_dir),
                "--include",
                "/*/metadata.json",
                "--max-depth",
                "2",
                "--transfers",
                str(max(1, transfers)),
                "--checkers",
                str(max(1, transfers)),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            raise RuntimeError(
                f"rclone batch metadata copy failed for {clean_remote} (exit {proc.returncode}): "
                f"{stderr or 'no stderr'}"
            )
        metadata_by_slug: dict[str, dict[str, Any]] = {}
        for spec in specs:
            slug = spec["book_slug"]
            meta_file = tmp_dir / slug / "metadata.json"
            if meta_file.is_file():
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    metadata_by_slug[slug] = data
        return metadata_by_slug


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
            "source_sha256": meta.get("source_sha256"),
            "parsed_at": meta.get("created_at"),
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


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parsed-root", type=Path, default=None, help="Local directory containing <book_slug>/metadata.json")
    parser.add_argument("--rclone-remote", default="gdrive:AI-Cloud-Hub/datasets/zhangqiu/parsed")
    parser.add_argument("--draft-entries", type=Path, default=None, help="Explicit local draft entries JSON to write into entries.local.json")
    parser.add_argument(
        "--draft-entries-remote",
        default="gdrive:AI-Cloud-Hub/research/zhangqiu/首批知识条目草稿.json",
        help="Optional rclone path to seed draft entries JSON when entries.local.json is absent/empty (pass '' to skip)",
    )
    parser.add_argument(
        "--overwrite-entries",
        action="store_true",
        help="Replace an existing non-empty site/data/entries.local.json with --draft-entries-remote (or empty payload)",
    )
    parser.add_argument("--transfers", type=int, default=8, help="Parallel transfers for rclone batch metadata sync")
    parser.add_argument("--rclone-bin", default=None)
    parser.add_argument("--site", type=Path, default=Path(__file__).resolve().parents[1] / "site")
    args = parser.parse_args(argv)

    metadata_by_slug: dict[str, dict[str, Any]] = {}
    rclone_bin: str | None = None

    try:
        if args.parsed_root is not None:
            for spec in BOOK_CATALOG_SPECS:
                slug = spec["book_slug"]
                meta_file = args.parsed_root / slug / "metadata.json"
                if meta_file.is_file():
                    metadata_by_slug[slug] = json.loads(meta_file.read_text(encoding="utf-8"))
        else:
            rclone_bin = _resolve_rclone_bin(args.rclone_bin)
            metadata_by_slug = fetch_metadata_batch_via_rclone(
                rclone_bin,
                args.rclone_remote,
                transfers=args.transfers,
            )

        entries_target = args.site / "data" / "entries.local.json"
        existing_entries_payload: dict[str, Any] | None = None
        if entries_target.is_file():
            loaded_existing = json.loads(entries_target.read_text(encoding="utf-8"))
            if isinstance(loaded_existing, dict) and isinstance(loaded_existing.get("entries"), list):
                existing_entries_payload = loaded_existing

        preserve_existing_entries = False
        draft_raw: dict[str, Any] | None = None
        if args.draft_entries is not None:
            if not args.draft_entries.is_file():
                raise FileNotFoundError(f"--draft-entries file not found: {args.draft_entries}")
            draft_raw = json.loads(args.draft_entries.read_text(encoding="utf-8"))
        elif (
            existing_entries_payload is not None
            and len(existing_entries_payload["entries"]) > 0
            and not args.overwrite_entries
        ):
            preserve_existing_entries = True
            entries = existing_entries_payload
        elif args.draft_entries_remote and args.parsed_root is None:
            rclone_bin = rclone_bin or _resolve_rclone_bin(args.rclone_bin)
            draft_raw = _load_json_via_rclone(rclone_bin, args.draft_entries_remote, allow_missing=True)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    catalog = build_local_catalog(metadata_by_slug)
    if not preserve_existing_entries:
        entries = normalize_entries_payload(draft_raw)

    errors = validate(catalog, entries)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    _atomic_write_json(args.site / "data" / "catalog.local.json", catalog)
    if not preserve_existing_entries:
        _atomic_write_json(entries_target, entries)
    done = sum(1 for s in catalog["sources"] if s["status"] == "done")
    entries_note = (
        f"preserved {len(entries['entries'])} existing local entries"
        if preserve_existing_entries
        else f"wrote {len(entries['entries'])} draft entries"
    )
    print(
        f"Synced local preview data: {done}/{len(catalog['sources'])} sources done, "
        f"{catalog['total_physical_pages']} pages, {entries_note}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
