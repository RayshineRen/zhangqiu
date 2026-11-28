# AI 章丘语料接入与站点数据管线

## 1. Google Drive 数据平面目录结构

所有大型原始文献与 GPU 解析产物存放在个人 Google Drive 的 `AI-Cloud-Hub` 空间（不进入公开 Git 仓库）：

- `AI-Cloud-Hub/datasets/zhangqiu/raw-pdfs/`：原始章丘文史 PDF 电子书归档
- `AI-Cloud-Hub/datasets/zhangqiu/parsed/<book_slug>/`：经 `ky-4090` GPU（MinerU）解析后的标准化目录：
  - `full.md`：按页码分段并保留图片相对引用的完整 Markdown 文本
  - `content_list.json`：结构化块级定位与类型清单
  - `toc.json` / `metadata.json`：原书目录与页数/字数/插图统计
  - `images/`：抽离的插图、考古线图、老照片与文物图录
- `AI-Cloud-Hub/datasets/zhangqiu/media/`：章丘相关抖音/B 站/YouTube 视频或本地音频素材
- `AI-Cloud-Hub/research/zhangqiu/CORPUS_INDEX.md`：跨书目语料总索引与知识点分布
- `AI-Cloud-Hub/inbox-processed/`：每次投递 `inbox-drop/` 产生的中文精编简报与单条解析副本

## 2. 持续投递新材料的日常流程

1. 发现新的章丘地方志 PDF、公众号长文、B 站/抖音视频介绍或老地图截图时，直接放入 `AI-Cloud-Hub/inbox-drop/`（或发给 Grok Bot 写入总线 `inbox/raw/`）。
2. `cloud-hub-01` 每 2 分钟自动巡检：
   - 文本/链接/短媒体直接在云端或 Vertex AI 处理；
   - 大型/扫描版 PDF 或国内视频链接自动通过加密反向隧道调度 `ky-4090` GPU 集群完成 OCR/转录与插图提取；
   - 自动识别归属项目 `zhangqiu`，将精编报告与解析产物回写至 Drive，并在 `cloud-ops-bus` 的 `projects/zhangqiu/INBOX.md` 登记，同时通过 Webhook 通知你。
3. 确认需要转化为网站新图层/专题时，通过 Grok Bot 派发开发工单至 `RayshineRen/zhangqiu`（`agy` 负责特性开发与数据建模，`codex` 负责 bugfix/审查）。

## 3. 从语料到站点的数据加工建议

站点工程建议围绕以下结构化实体从 `parsed/*/full.md` 中抽取（人工校验地名坐标与年代后再入库）：
- `eras`：断代与历史政区沿革（龙山文化 / 东周齐国 / 汉东平陵 / 唐宋章丘 / 明清民国 / 现代）
- `places`：古遗址、泉群、山川、庙宇、村镇地名（含经纬度、历史别名、所属乡镇、文献出处）
- `events`：重大历史事件、人物行迹（如李清照、李开先、辛弃疾等交游与故迹）
- `stories`：民间故事与非遗条目（关联具体发生地点以便在地图上点亮）
