# AI 章丘语料接入与站点数据管线

## 1. Google Drive 数据平面目录结构与书目映射

所有大型原始文献与 GPU 解析产物存放在个人 Google Drive 的 `AI-Cloud-Hub` 空间（不进入公开 Git 仓库）：

- `AI-Cloud-Hub/datasets/zhangqiu/raw-pdfs/`：原始章丘文史 PDF 电子书归档（与用户 `章丘/` 收藏目录对应）
- `AI-Cloud-Hub/datasets/zhangqiu/parsed/<book_slug>/`：经 `ky-4090` GPU（MinerU 4.2.3）解析后的标准化目录：
  - `full.md`：按物理页码分段并保留图片相对引用的完整 Markdown 文本
  - `content_list.json`：结构化块级定位与类型清单
  - `toc.json` / `metadata.json`：原书目录与页数/字数/插图统计
  - `images/`：抽离的插图、考古线图、老照片与文物图录（已过滤微小噪点并保留封面）
- `AI-Cloud-Hub/datasets/zhangqiu/media/`：章丘相关抖音/B 站/YouTube 视频或本地音频素材
- `AI-Cloud-Hub/research/zhangqiu/CORPUS_INDEX.md`：跨书目语料总索引与知识点分布（配套保留 `首批知识条目草稿.json`）
- `AI-Cloud-Hub/research/zhangqiu/CORPUS_COLLATION_CHECKLIST.md` 与 `corpus_collation_checklist.jsonl`：跨册异文、讹误留痕与内在联系长期校勘清单（规范见 [COLLATION_CHECKLIST.md](COLLATION_CHECKLIST.md)，与 `CORPUS_INDEX.md` 独立并存）
- `AI-Cloud-Hub/inbox-processed/`：每次投递 `inbox-drop/` 产生的中文精编简报与单条解析副本

### 核心文献统一标识映射（`source_id` / `book_slug` / `inbox item_id`）

| source_id | book_slug | cloud-ops-bus item_id | 原书主题 |
| --- | --- | --- | --- |
| `ZQ-S001` | `02-zhangqiu-xianzhi-1992` | `20261128-zhangqiu-02-xianzhi-1992` | 章丘县志（1992，736 页） |
| `ZQ-S002` | `06-zhangqiu-dimingzhi` | `20261128-zhangqiu-06-dimingzhi` | 章丘市地名志（430 页） |
| `ZQ-S003` | `04-zhangqiu-wenwu-huikao` | `20261128-zhangqiu-04-wenwu-huikao` | 章丘文物汇考（175 页） |
| `ZQ-S004` | `03-qiannian-zhangqiu` | `20261128-zhangqiu-03-qiannian-zhangqiu` | 千年章丘（383 页） |
| `ZQ-S005` | `05-zhangqiu-minjian-gushi-100` | `20261128-zhangqiu-05-minjian-gushi-100` | 章丘民间故事一百篇（226 页） |
| `ZQ-S006` | `01-longshan-wenhua` | `20261128-zhangqiu-01-longshan-wenhua` | 龙山文化与早期文明（407 页） |
| `ZQ-S007` | `07-jin-zhangqiu` | `20261128-zhangqiu-07-jin-zhangqiu` | 金章丘（203 页） |
| `ZQ-S008` | `08-zhangqiu-wenshi-xuanji` | `20261128-zhangqiu-08-wenshi-xuanji` | 章丘文史资料选辑（406 页） |
| `ZQ-S009` | `09-zhangqiu-wenshi-jicui-shang` | `20261128-zhangqiu-09-wenshi-jicui-shang` | 章丘文史集粹（上）（452 页） |
| `ZQ-S010` | `10-zhangqiu-wenshi-jicui-xia` | `20261128-zhangqiu-10-wenshi-jicui-xia` | 章丘文史集粹（下）（475 页） |
| `ZQ-S011` | `11-zhangqiu-fangyanzhi` | `20261129-zhangqiu-11-fangyanzhi` | 章丘方言志（368 页） |
| `ZQ-S012` | `12-zhangqiu-lishi-jiazu-wenhua` | `20261129-zhangqiu-12-lishi-jiazu-wenhua` | 章丘李氏家族文化研究（362 页） |
| `ZQ-S013` | `13-zhangqiu-minjian-yishu` | `20261129-zhangqiu-13-minjian-yishu` | 章丘民间艺术（230 页） |
| `ZQ-S014` | `14-zhangqiu-lishi-yu-wenhua` | `20261129-zhangqiu-14-lishi-yu-wenhua` | 章丘历史与文化（559 页） |
| `ZQ-S015` | `15-zhangqiu-nvlangshan` | `20261129-zhangqiu-15-nvlangshan` | 章丘女郎山（680 页） |
| `ZQ-S016` | `16-cunji-dangan-guanli` | `20261129-zhangqiu-16-cunji-dangan-guanli` | 村级档案管理（235 页） |
| `ZQ-S017` | `17-diaozhen-zhi-2001` | `20261129-zhangqiu-17-diaozhen-zhi-2001` | 刁镇志（2001，585 页） |
| `ZQ-S018` | `18-mingshui-jingu-beilan` | `20261129-zhangqiu-18-mingshui-jingu-beilan` | 明水今古备览（232 页） |
| `ZQ-S019` | `19-zhangguancun-jinshan-xiushui` | `20261129-zhangqiu-19-zhangguancun` | 锦山秀水嵌明珠——张官村（206 页） |
| `ZQ-S020` | `20-zhangqiu-wenshi-01` | `20261130-zhangqiu-20-wenshi-01` | 章丘文史资料（第1辑，152 页） |
| `ZQ-S021` | `21-zhangqiu-wenshi-02` | `20261130-zhangqiu-21-wenshi-02` | 章丘文史资料（第2辑，246 页） |
| `ZQ-S022` | `22-zhangqiu-wenshi-03` | `20261130-zhangqiu-22-wenshi-03` | 章丘文史资料（第3辑，155 页） |
| `ZQ-S023` | `23-zhangqiu-wenshi-04` | `20261130-zhangqiu-23-wenshi-04` | 章丘文史资料（第4辑·章丘旧军孟，231 页） |
| `ZQ-S024` | `24-zhangqiu-wenshi-05-tiejiang` | `20261130-zhangqiu-24-wenshi-05-tiejiang` | 章丘文史资料（第5辑·章丘铁匠，151 页） |
| `ZQ-S025` | `25-zhangqiu-wenshi-06-meikuang` | `20261130-zhangqiu-25-wenshi-06-meikuang` | 章丘文史资料（第6辑·章丘煤矿史料，173 页） |
| `ZQ-S026` | `26-zhangqiu-wenshi-07-likaixian` | `20261130-zhangqiu-26-wenshi-07-likaixian` | 章丘文史资料（第7辑·李开先年谱，143 页） |
| `ZQ-S027` | `27-zhangqiu-wenshi-08` | `20261130-zhangqiu-27-wenshi-08` | 章丘文史资料（第8辑，246 页） |
| `ZQ-S028` | `28-zhangqiu-wenshi-09` | `20261130-zhangqiu-28-wenshi-09` | 章丘文史资料（第9辑，198 页） |
| `ZQ-S029` | `29-zhangqiu-wenshi-10-xinshi` | `20261130-zhangqiu-29-wenshi-10-xinshi` | 章丘文史资料（第10辑·辛氏三代，206 页） |
| `ZQ-S030` | `30-zhangqiu-wenshi-12-minsu` | `20261202-zhangqiu-30-wenshi-12-minsu` | 章丘文史资料（第12辑·章丘民俗，230 页） |
| `ZQ-S031` | `31-zhangqiu-wenshi-13-laozihao` | `20261202-zhangqiu-31-wenshi-13-laozihao` | 章丘文史资料（第13辑·章丘老字号，228 页） |
| `ZQ-S032` | `32-zhangqiu-dangshi-dashiji-1949-1992` | `20261202-zhangqiu-32-dangshi-dashiji` | 中共章丘党史大事记（1949.10—1992.10，264 页） |
| `ZQ-S033` | `33-zhangqiu-weishengzhi` | `20261202-zhangqiu-33-weishengzhi` | 章丘卫生志（2007，646 页） |
| `ZQ-S034` | `34-xiaer-wenming-xiangzihao` | `20261202-zhangqiu-34-xiangzihao` | 遐迩闻名的祥字号（1991，305 页） |
| `ZQ-S035` | `35-chengziya-1934` | `20261202-zhangqiu-35-chengziya-1934` | 城子崖：山东历城县龙山镇之黑陶文化遗址（1934，190 页） |
| `ZQ-S036` | `36-shengdi-zhiguang-chengziya` | `20261202-zhangqiu-36-shengdi-zhiguang` | 圣地之光：城子崖遗址发掘记（336 页） |
| `ZQ-S037` | `37-lichu-dongfang-jiaojia` | `20261202-zhangqiu-37-lichu-dongfang-jiaojia` | 礼出东方：山东焦家遗址考古发现（323 页） |
| `ZQ-S038` | `38-jiqing-gaosu-zhangqiu-kaogu` | `20261202-zhangqiu-38-jiqing-zhangqiu-kaogu` | 济青高级公路章丘工段考古发掘报告集（259 页） |
| `ZQ-S039` | `39-haidai-kaogu-05` | `20261202-zhangqiu-39-haidai-kaogu-05` | 海岱考古（第5辑，490 页） |
| `ZQ-S040` | `40-haidai-kaogu-07` | `20261202-zhangqiu-40-haidai-kaogu-07` | 海岱考古（第7辑，523 页） |
| `ZQ-S041` | `41-jinan-kaogu-tuji` | `20261202-zhangqiu-41-jinan-kaogu-tuji` | 济南考古图记（238 页） |
| `ZQ-S042` | `42-fengyu-qichangcheng` | `20261202-zhangqiu-42-fengyu-qichangcheng` | 风雨齐长城（224 页） |
| `ZQ-S043` | `43-qichangcheng-manhua` | `20261202-zhangqiu-43-qichangcheng-manhua` | 齐长城漫话（120 页） |
| `ZQ-S044` | `44-xiyou-bihua-dashengsi-2019` | `20261202-zhangqiu-44-xiyou-bihua-dashengsi-2019` | 壁画中的西游取经人物形象演变述论——兼论济南章丘大圣寺、市中关帝庙西游取经壁画（2019，11 页） |
| `ZQ-S045` | `45-dashengsi-jiulong-guanmu-2021` | `20261202-zhangqiu-45-dashengsi-jiulong-guanmu-2021` | 济南章丘大圣寺“九龙灌沐”壁画研究（2021，3 页） |
| `ZQ-S046` | `46-zhangqiu-dangshi-ziliao-01` | `20261203-zhangqiu-46-dangshi-ziliao-01` | 章丘党史资料（第1辑，1986，183 页） |
| `ZQ-S047` | `47-zhangqiu-dangshi-ziliao-02` | `20261203-zhangqiu-47-dangshi-ziliao-02` | 章丘党史资料（第2辑，1986，179 页） |
| `ZQ-S048` | `48-zhangqiu-dangshi-ziliao-04` | `20261203-zhangqiu-48-dangshi-ziliao-04` | 章丘党史资料（第4辑，1988，177 页） |
| `ZQ-S049` | `49-zhangqiu-geming-douzhengshi-1927-1949` | `20261203-zhangqiu-49-geming-douzhengshi-1927-1949` | 章丘革命斗争史 1927–1949（1999，405 页） |
| `ZQ-S050` | `50-zhangqiu-zuzhishi-1928-1987` | `20261203-zhangqiu-50-zuzhishi-1928-1987` | 中国共产党山东省章丘县组织史资料 1928–1987（1991，539 页） |
| `ZQ-S051` | `51-zhangqiu-zonghe-guotu-guihua` | `20261203-zhangqiu-51-zonghe-guotu-guihua` | 章丘县综合国土规划（1991，91 页） |
| `ZQ-S052` | `52-zhangqiu-shiqing-1986-1995` | `20261203-zhangqiu-52-zhangqiu-shiqing-1986-1995` | 章丘市情 1986–1995（1997，619 页） |
| `ZQ-S053` | `53-gucunluo-li-de-jinan` | `20261203-zhangqiu-53-gucunluo-li-de-jinan` | 古村落里的济南（2017，417 页；仅抽取章丘辖区 15 村） |
| `ZQ-S054` | `54-weishan-hanmu-k1-shouji` | `20261204-zhangqiu-54-weishan-hanmu-k1-shouji` | 危山汉墓一号陪葬坑发掘手记（王守功等，10 页） |
| `ZQ-S055` | `55-weishan-taoyong-caihui-yanliao` | `20261204-zhangqiu-55-weishan-taoyong-caihui-yanliao` | 山东危山西汉墓出土陶器彩绘颜料研究（夏寅等，2008，8 页） |
| `ZQ-S056` | `56-luozhuang-hanmu-peizangkeng-qingli` | `20261204-zhangqiu-56-luozhuang-hanmu-peizangkeng-qingli` | 山东章丘市洛庄汉墓陪葬坑的清理（《考古》2004，NSSD 完整含折页图六版，22 页） |
| `ZQ-S057` | `57-dongpingling-handai-tongqi` | `20261204-zhangqiu-57-dongpingling-handai-tongqi` | 山东章丘市东平陵故城出土汉代铜器（宁荫棠、牛祺安，1997，3 页） |
| `ZQ-S058` | `58-dongpingling-zhuzaoqu-2009-jianbao` | `20261204-zhangqiu-58-dongpingling-zhuzaoqu-2009-jianbao` | 济南市章丘区东平陵城遗址铸造区2009年发掘简报（《考古》2019，18 页） |
| `ZQ-S059` | `59-dongpingling-zhuzaoqu-2012-jianbao` | `20261204-zhangqiu-59-dongpingling-zhuzaoqu-2012-jianbao` | 济南市章丘区东平陵城遗址铸造区2012年发掘简报（《考古》2020，12 页） |
| `ZQ-S060` | `60-dongpingling-yetiequ-2012-keji-kaogu` | `20261204-zhangqiu-60-dongpingling-yetiequ-2012-keji-kaogu` | 科技为传统田野考古装上火眼金睛——以2012年度山东章丘东平陵故城冶铁区考古为例（赵兰会，6 页） |
| `ZQ-S061` | `61-zhangqiu-shizhi-1986-2005` | `20261207-zhangqiu-61-shizhi-1986-2005` | 章丘市志（1986—2005，中华书局 2009，769 页） |
| `ZQ-S062` | `62-zhangqiu-nianjian-2017` | `20261207-zhangqiu-62-nianjian-2017` | 章丘年鉴（2017，559 页） |
| `ZQ-S063` | `63-zhangqiu-dashiji-2006-2013` | `20261207-zhangqiu-63-dashiji-2006-2013` | 章丘市大事记（2006—2013，851 页） |
| `ZQ-S064` | `64-zhangqiu-xingzheng-quhua-2025` | `20261207-zhangqiu-64-xingzheng-quhua-2025` | 济南市章丘区官方现行行政区划与历史沿革汇编（2025，9 页） |
| `ZQ-S065` | `65-zhangqiu-tongji-gongbao` | `20261207-zhangqiu-65-tongji-gongbao` | 济南市章丘区国民经济和社会发展统计公报汇编（历年合集，35 页） |
| `ZQ-S066` | `66-zhangqiu-zhengfu-gongzuo-baogao` | `20261207-zhangqiu-66-zhengfu-gongzuo-baogao` | 济南市章丘区人民政府工作报告汇编（历年合集，120 页） |
| `ZQ-S067` | `67-xianggongzhuang-zhi-1998` | `20261207-zhangqiu-67-xianggongzhuang-zhi-1998` | 相公庄志（1998，Markdown 直入规整换行，214 逻辑页） |
| `ZQ-S068` | `68-jinan-quanshuizhi-zhangqiu` | `20261207-zhangqiu-68-jinan-quanshuizhi-zhangqiu` | 《济南泉水志》章丘诸泉专卷与涉章丘篇目合订本（Markdown 直入，32 逻辑页） |
| `ZQ-S069` | `69-shandong-shuili-huanghe-zhi-zhangqiu` | `20261207-zhangqiu-69-shandong-shuili-huanghe-zhi` | 《山东省志·水利志》《黄河志》（一二轮）涉章丘史料汇编（Markdown 直入，77 逻辑页） |
| `ZQ-S070` | `70-huanghe-gaoguanzhai-tanqu-hujiaan` | `20261207-zhangqiu-70-huanghe-gaoguanzhai-tanqu` | 章丘区黄河街道与高官寨街道滩区迁建与胡家岸灌区官方档案汇编（Markdown 直入，12 逻辑页） |
| `ZQ-S071` | `71-duozhuang-nanshan-chuantong-cunluo` | `20261207-zhangqiu-71-duozhuang-nanshan-cunluo` | 垛庄镇与章丘南山传统村落群名录与保护规划官方汇编（Markdown 直入，8 逻辑页） |
| `ZQ-S072` | `72-shuangshan-sanjianxi-daxuecheng` | `20261207-zhangqiu-72-shuangshan-sanjianxi` | 双山街道现行村居社区沿革、三涧溪村与章丘大学城公开档案汇编（Markdown 直入，8 逻辑页） |
| `ZQ-S073` | `73-shixia-cun-guihua-pifu-2025` | `20261207-zhangqiu-73-shixia-guihua-pifu-2025` | 章丘区政府关于石匣村传统村落保护发展规划的批复（章政字〔2025〕50 号，2 页） |
| `ZQ-S074` | `74-shizikou-cun-guihua-pifu-2025` | `20261207-zhangqiu-74-shizikou-guihua-pifu-2025` | 章丘区政府关于石子口村传统村落保护发展规划的批复（章政字〔2025〕49 号，2 页） |
| `ZQ-S075` | `75-hujiaan-guanqu-zhuanxiangzhai-2020` | `20261207-zhangqiu-75-hujiaan-zhuanxiangzhai-2020` | 2020 年山东省黄河流域引黄灌区专项债券披露（含章丘胡家岸灌区，34 页） |
| `ZQ-S076` | `76-sanjianxi-mingcun-guihua-2025` | `20261207-zhangqiu-76-sanjianxi-mingcun-guihua` | 章丘区三涧溪村历史文化名村保护利用规划说明书（26 页） |
| `ZQ-S077` | `77-sandefan-spatial-genes-2025` | `20261207-zhangqiu-77-sandefan-spatial-genes-2025` | 三德范村传统村落空间基因识别与保护研究（HERITAGE 2025，8 页） |
| `ZQ-S078` | `78-shizikou-street-renewal-2023` | `20261207-zhangqiu-78-shizikou-street-renewal-2023` | 人本理念下的乡村街巷空间更新策略：石子口村案例（2023，5 页） |
| `ZQ-S079` | `79-shixia-mountainous-village-2023` | `20261207-zhangqiu-79-shixia-mountainous-village` | 山地传统村落文化遗产保护与振兴：石匣村实证研究（SCIRP 2023，17 页） |
| `ZQ-S080` | `80-zhujiayu-zhu-fengyin-2026` | `20261207-zhangqiu-80-zhujiayu-zhu-fengyin-2026` | 济南章丘朱家峪朱凤印故居建筑形制与文化阐释（2026，10 页） |
| `ZQ-S081` | `81-zhujiayu-xinmeiti-yingxiao-2025` | `20261207-zhangqiu-81-zhujiayu-xinmeiti-yingxiao` | 数字化转型背景下朱家峪乡村旅游新媒体营销实践路径研究（8 页） |
| `ZQ-S082` | `82-luzhong-mountain-villages-2024` | `20261207-zhangqiu-82-luzhong-mountain-villages` | 鲁中山区传统村落文化景观与乡村振兴研究（ESIC 2024，13 页） |
| `ZQ-S083` | `83-jinan-tanqu-emotional-mgmt-2023` | `20261207-zhangqiu-83-jinan-tanqu-emotional-mgmt` | 济南黄河滩区迁建社区情感治理田野研究（2023，5 页） |
| `ZQ-S084` | `84-huanghe-floodplain-restoration-2023` | `20261207-zhangqiu-84-huanghe-floodplain-2023` | 碳中和目标下的黄河滩区景观生态修复综述（2023，23 页） |
| `ZQ-S085` | `85-huanghe-floodplain-iop-2018` | `20261207-zhangqiu-85-huanghe-floodplain-iop-2018` | 黄河下游滩区治理重构与生态管理研究（IOP 2018，10 页） |
| `ZQ-S086` | `86-jinan-heritage-site-selection-2024` | `20261207-zhangqiu-86-jinan-heritage-selection` | 济南市文化遗产选址特征与自然环境影响研究（含章丘，2024，18 页） |
| `ZQ-S087` | `87-wikipedia-zhangqiu-townships-ref` | `20261207-zhangqiu-87-wikipedia-townships-ref` | 维基百科章丘镇街与百脉泉公开参考条目合辑（10 篇 Markdown 直入，10 逻辑页） |
| `ZQ-S088` | `88-xiuhui-zhenzhi` | `20261208-zhangqiu-88-xiuhui-zhenzhi` | 绣惠镇志（2002，551 页） |
| `ZQ-S089` | `89-xiaojingshan-diaocha-1994` | `20261208-zhangqiu-89-xiaojingshan-diaocha` | 山东章丘县小荆山遗址调查简报（5 页；末页下栏外地论文已隔离） |
| `ZQ-S090` | `90-xihe-fajue-1997-kaogu-2000` | `20261208-zhangqiu-90-xihe-fajue-1997` | 山东章丘市西河新石器时代遗址 1997 年的发掘（《考古》第 10 期，16 页） |
| `ZQ-S091` | `91-dongfang-kaogu-01` | `20261208-zhangqiu-91-dongfang-kaogu-01` | 东方考古（第 1 集，2004，469 页；仅抽取西河聚落与小荆山第一次发掘 2 篇） |
| `ZQ-S092` | `92-dongfang-kaogu-10` | `20261208-zhangqiu-92-dongfang-kaogu-10` | 东方考古（第 10 集，2014，490 页；仅抽取西河遗址 2008 植物遗存分析 1 篇） |
| `ZQ-S093` | `93-shandong-zhangqiu-meitian-dizhi` | `20261208-zhangqiu-93-zhangqiu-meitian-dizhi` | 山东章邱煤田地质（安特生著，1924《地质汇报》第 6 号中英抽印本，17 页） |
| `ZQ-S094` | `94-guangxu-zhangqiu-xiangtuzhi-1907` | `20261208-zhangqiu-94-guangxu-xiangtuzhi-1907` | 光绪章邱县乡土志（1907，竖排繁体石印彩扫本，103 页） |
| `ZQ-S095` | `95-wanli-zhangqiu-xianzhi-1596` | `20261208-zhangqiu-95-wanli-xianzhi-1596` | 万历章丘县志（1596，国图 5 册无损合订：第1册 p.1–92、第2册 p.93–195、第3册 p.196–310、第4册 p.311–417、第5册 p.418–524，524 页） |
| `ZQ-S096` | `96-kangxi-zhangqiu-xianzhi-1691` | `20261208-zhangqiu-96-kangxi-xianzhi-1691` | 康熙章丘县志（1691，钟运泰刻本完整合订本，511 页） |
| `ZQ-S097` | `97-qianlong-zhangqiu-xianzhi-1756` | `20261208-zhangqiu-97-qianlong-xianzhi-1756` | 乾隆章邱县志（1756，张万青乾隆二十年序二十一年刊本，450 页） |
| `ZQ-S098` | `98-daoguang-zhangqiu-xianzhi-1833` | `20261208-zhangqiu-98-daoguang-xianzhi-1833` | 道光章邱县志（1833，吴璋总纂、曹楙坚纂修，16 卷含卷首/卷末，1,022 页） |
| `ZQ-S099` | `99-pnas-2025-houli-adzuki-bean` | `20261209-zhangqiu-99-houli-adzuki` | 东亚赤豆驯化与山东后李文化九千年前新发现（PNAS 2025，10 页；以泰沂北麓小荆山等后李遗址群为背景仅抽取核心实证） |
| `ZQ-S100` | `100-natcommun-2025-shandong-geneflow` | `20261209-zhangqiu-100-geneflow` | 近六千年东亚北部沿海人群基因交流桥梁研究（Nature Communications 2025，12 页；小荆山基准古DNA与城子崖序列） |
| `ZQ-S101` | `101-plos-one-2015-houli-rice-climate` | `20261209-zhangqiu-101-houli-rice` | 气候变化对稻作向华北东北传播的影响：山东考古新视角（PLOS ONE 2015，19 页；西河/小荆山后李稻作与气候模型） |
| `ZQ-S102` | `102-plos-one-2019-isotope-subsistence` | `20261209-zhangqiu-102-isotope` | 稳定同位素与龋齿数据揭示中国古代气候变化下的生业剧变（PLOS ONE 2019，27 页；仅抽取涉小荆山/西河后李食谱基线） |
| `ZQ-S103` | `103-ucl-2024-loess-millets-boar` | `20261209-zhangqiu-103-millets-boar` | 黄土、粟黍与野猪景观：中国北方早期栽培作物的环境背景（UCL 2024，72 页；仅抽取涉泰沂北麓西河/小荆山后李段落） |
| `ZQ-S104` | `104-haidai-wheat-maan-2019` | `20261209-zhangqiu-104-maan-wheat` | 先秦时期海岱地区的麦作农业（《第四纪研究》2019，Markdown 直入 3 逻辑页；含章丘马安/城子崖/焦家） |
| `ZQ-S105` | `105-shandong-skulls-maan-2019` | `20261209-zhangqiu-105-maan-skulls` | 山东古代人群头骨上蛛网膜颗粒压迹观察（《人类学学报》2019，9 页；含章丘马安及城子崖 M3/M8 人骨） |
| `ZQ-S106` | `106-kangxi-jinan-fuzhi-1692-v1` | `20261209-zhangqiu-106-jinan-fuzhi` | 康熙济南府志（1692）星野图说抽页（国图 4 页；原文件名误作卷一舆图，实为卷三《星野》及《分野女虚危躔次之图》） |
| `ZQ-S107` | `107-dongyaozhuang-yuan-mural-2012` | `20261209-zhangqiu-107-dongyaozhuang` | 章丘圣井东姚庄元代壁画墓群（2012）官方发掘纪实汇编（Markdown 直入 8 逻辑页） |
| `ZQ-S108` | `108-luozhuang-hanmu-nopss-2021` | `20261209-zhangqiu-108-luozhuang-nopss` | 《洛庄汉墓陪葬坑发掘报告》国家社科结项综述（2021，Markdown 直入 1 逻辑页） |
| `ZQ-S109` | `109-likaixian-quanji-shang` | `20261209-zhangqiu-109-likaixian-s` | 李开先全集（修订本·上册，上海古籍 2014 全三册之一，923 页；含前言、总目与《闲居集》前八卷） |
| `ZQ-S110` | `110-likaixian-quanji-xia` | `20261209-zhangqiu-110-likaixian-x` | 李开先全集（修订本·下册，上海古籍 2014 全三册之三，752 页；含《画品》《元贤传奇》及年谱/族谱五大附录；缺中册待补） |

## 2. 持续投递新材料的日常流程

1. 两种等效投料方式任选其一：
   - **收藏目录触发**：把新收藏的 PDF 直接放入个人 Google Drive `章丘/` 目录，并在对话中告知“更新了”——代理会比对 `AI-Cloud-Hub/datasets/zhangqiu/raw-pdfs/`，自动将新增文件服务端复制一份到 `raw-pdfs/` 与 `AI-Cloud-Hub/inbox-drop/` 触发全自动解析；
   - **直接投递**：直接将 PDF、网页链接笔记、B 站/抖音视频或老地图截图放入 `AI-Cloud-Hub/inbox-drop/`（或发给 Grok Bot 写入总线 `inbox/raw/`）。
2. `cloud-hub-01` 每 2 分钟自动巡检：
   - 文本/链接直接在云端调用 AI 路由处理；
   - 大型（>15MB）/多页（≥30 页）/扫描版 PDF 与音视频链接自动通过加密反向隧道调度 `ky-4090` 4× RTX 4090 D（MinerU 4.2.3 `tier=advanced` `vllm-async-engine` / Whisper）完成 OCR/转录与插图提取，再由 Vertex 旗舰通道或 `agy` OAuth `gemini-4-neon-xhigh` 生成中文精编简报；
   - 自动识别归属项目 `zhangqiu`，将精编报告与解析产物回写至 Drive，并在 `cloud-ops-bus` 的 `projects/zhangqiu/INBOX.md` 登记，同时按需通过 Webhook 通知。
3. 在本仓库运行 `python scripts/sync_mineru_to_local.py` 将 Drive 解析产物同步为本地 gitignored 的 `site/data/catalog.local.json`，需要开发新图层/专题时通过 `cloud-ops-bus` Dual-Agent Dev Relay 派单（`agy` 负责特性与数据建模，`codex` 负责 bugfix/审查；禁用 `claude`）。

## 3. 从语料到站点的数据加工建议

站点工程建议围绕以下结构化实体从 `parsed/*/full.md` 中抽取（人工校验地名坐标与年代后再入库）：
- `eras`：断代与历史政区沿革（龙山文化 / 东周齐国 / 汉东平陵 / 唐宋章丘 / 明清民国 / 现代）
- `places`：古遗址、泉群、山川、庙宇、村镇地名（含经纬度、历史别名、所属乡镇、文献出处）
- `events`：重大历史事件、人物行迹（如李清照、李开先、辛弃疾等交游与故迹）
- `stories`：民间故事与非遗条目（关联具体发生地点以便在地图上点亮）
