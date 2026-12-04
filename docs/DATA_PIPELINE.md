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
