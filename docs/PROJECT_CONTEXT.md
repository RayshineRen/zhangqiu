# 项目上下文

## 目标

AI章丘围绕家乡的历史、文化和地理资料，参考历史地图的时间与空间组织方式；先本地开发，再使用用户自己的服务器和域名。用户既有工作流以 docs/DATA_PIPELINE.md 为准。

## 既有工作流与数据边界

README、DATA_PIPELINE 及原有忽略规则记录了用户的 AI-Cloud-Hub 设计；后续实现应在这些约定上衔接。

当前公开实现仅含程序、通用流程和空模板。真实来源目录、私有批次数据及内容草稿保存在用户指定的 Drive 与被忽略的本地目录；公开内容按用户授权与核验状态单独选择。上传或推送前同时检查当前文件集合与提交历史。

## 本地与云端协同实现

- 本机试读包括时空舆图、专题漫游、地名测距、跨卷专题、影像、书签和循证检索。详见[站点说明](../site/README.md)。
- 公开 catalog 为空；真实 `catalog.local.json` 及开发包由 `scripts/sync_mineru_to_local.py` 从 Drive `AI-Cloud-Hub/datasets/zhangqiu/parsed/` 与 `CORPUS_INDEX.md` 同步至本地（仅 `127.0.0.1/?local=1` 模式加载）。
- 私有 `entries.local.json` 可预览有出处的整理草稿，继续保留待复核状态；只有本机试读地图显示草稿位置，公开模式不加载本机文件。
- 主解析管线已接入 `cloud-ops-bus`：`cloud-hub-01` 巡检 `AI-Cloud-Hub/inbox-drop/` 并对大 PDF/扫描件调度 `ky-4090`（4× RTX 4090 D）运行 MinerU 4.2.3 GPU（`tier=advanced` `vllm-async-engine`），产出 `full.md`、`content_list.json`、`toc.json`、`metadata.json` 与裁剪插图 `images/`；纯文本 Markdown 资料则经 `scripts/ingest_markdown.py` 免 OCR 直入并规整 CJK 断行与 MediaWiki 标题；目前 `ZQ-S001..ZQ-S110` 共 110 份核心文献、官方档案、地方专志、考古发掘报告与国际科技考古论文、民国地质调查、明清五大官修古志与明代《李开先全集》（25,213 页，其中 PDF 物理页 24,840 页、汇编逻辑页 373 页。含 2026-12-08 第一批《绣惠镇志（2002）》、西河/小荆山考古报告集、安特生《山东章邱煤田地质（1924）》、《光绪章邱县乡土志（1907）》，第二批明万历 1596、清康熙 1691、清乾隆 1756、清道光 1833 四大明清古志全帙，以及 2026-12-09 第三批 5 篇后李/小荆山/西河/城子崖国际科技考古论文与第四批马安遗址/东姚庄元代壁画墓/洛庄汉墓社科结项/康熙济南府志卷一及《李开先全集》上、下册）已全部完成解析/直入并登记为 `DONE`。
- 原有 `scripts/ingest_pdf.py`（RapidOCR）保留作为离线 Linux 应急方案；早期冗余 RapidOCR 解析包已清理，手工校对的 `首批知识条目草稿.json` 继续保留于 Drive（用户 `章丘/` 根目录仅保留原始 PDF 与后续产出）。
- 三态分离（`done` 解析完成 / `reviewed` 内容核对 / `published` 公开授权）与私有区隔离约束（`docs/private`、`data/private`、`.local.json` 不入 Git）保持严格执行。

## 继续工作

1. 通过 `cloud-ops-bus` 的 Dual-Agent Dev Relay（`agy` 负责特性/架构/数据建模，`codex` 负责 bugfix/审查；禁用 `claude`）持续迭代站点与数据抽取脚本。
2. 新 PDF 可放在 Google Drive `章丘/` 并告知代理“更新了”（由代理自动增量转投 `AI-Cloud-Hub/inbox-drop/`），或直接放入 `AI-Cloud-Hub/inbox-drop/`；由 `cloud-hub-01` + `ky-4090` 自动解析并在 `projects/zhangqiu/INBOX.md` 与 `CORPUS_INDEX.md` 登记后，运行 `scripts/sync_mineru_to_local.py` 刷新本地目录。
3. 在私有区围绕 `parsed/*/full.md` 与物理页码整理条目，核对坐标、年代和插图版权后准备公开候选。
4. 人工核准并获得公开授权后，从[独立版本](LOCAL_READER.md)产出公开书目、条目和图层。仓库中的数据模板保持为空。
5. 仅在用户需要时执行生产构建（`scripts/build_public.py`）与阿里云部署。
