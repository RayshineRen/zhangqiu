# 项目上下文

## 目标

AI章丘围绕家乡的历史、文化和地理资料，参考历史地图的时间与空间组织方式；先本地开发，再使用用户自己的服务器和域名。用户既有工作流以 docs/DATA_PIPELINE.md 为准。

## 既有工作流与数据边界

README、DATA_PIPELINE 及原有忽略规则记录了用户的 AI-Cloud-Hub 设计；后续实现应在这些约定上衔接。

当前公开实现仅含程序、通用流程和空模板。真实来源目录、私有批次数据及内容草稿保存在用户指定的 Drive 与被忽略的本地目录；公开内容按用户授权与核验状态单独选择。上传或推送前同时检查当前文件集合与提交历史。

## 本地与云端协同实现

- 静态资料书房、搜索、分类、来源详情、地图和故事入口。
- 公开 catalog 为空；真实 `catalog.local.json` 及开发包由 `scripts/sync_mineru_to_local.py` 从 Drive `AI-Cloud-Hub/datasets/zhangqiu/parsed/` 与 `CORPUS_INDEX.md` 同步至本地（仅 `127.0.0.1/?local=1` 模式加载）。
- 私有 `entries.local.json` 可预览有出处的整理草稿，继续保留待复核状态；公开模式及地图索引不读取这些草稿。
- 主解析管线已接入 `cloud-ops-bus`：`cloud-hub-01` 巡检 `AI-Cloud-Hub/inbox-drop/` 并对大 PDF/扫描件调度 `ky-4090`（4× RTX 4090 D）运行 MinerU 4.2.3 GPU（`tier=advanced` `vllm-async-engine`），产出 `full.md`、`content_list.json`、`toc.json`、`metadata.json` 与裁剪插图 `images/`，并由 Vertex 旗舰通道 / `agy` OAuth `gemini-4-neon-xhigh` 生成中文精编简报；目前 `ZQ-S001..ZQ-S060` 共 60 份核心文献与学术论文（16,330 页，含《章丘文史资料》第 1–10、12–13 辑、《章丘党史资料》第 1/2/4 辑、《章丘革命斗争史 1927–1949》、《章丘县组织史资料 1928–1987》、《中共章丘党史大事记》、《章丘县综合国土规划》、《章丘市情 1986–1995》、《章丘卫生志》、《遐迩闻名的祥字号》、1934 原版《城子崖》、焦家遗址、《海岱考古》、齐长城、章丘圣井大圣寺壁画专题论文 2 篇、《古村落里的济南》章丘 15 村，以及危山汉墓、洛庄汉墓与东平陵故城秦汉考古发掘简报及科技考古论文 7 篇）已在 GPU 完成并登记为 `DONE`。
- 原有 `scripts/ingest_pdf.py`（RapidOCR）保留作为离线 Linux 应急方案；早期冗余 RapidOCR 解析包已清理，手工校对的 `首批知识条目草稿.json` 继续保留于 Drive（用户 `章丘/` 根目录仅保留原始 PDF 与后续产出）。
- 三态分离（`done` 解析完成 / `reviewed` 内容核对 / `published` 公开授权）与私有区隔离约束（`docs/private`、`data/private`、`.local.json` 不入 Git）保持严格执行。

## 继续工作

1. 通过 `cloud-ops-bus` 的 Dual-Agent Dev Relay（`agy` 负责特性/架构/数据建模，`codex` 负责 bugfix/审查；禁用 `claude`）持续迭代站点与数据抽取脚本。
2. 新 PDF 可放在 Google Drive `章丘/` 并告知代理“更新了”（由代理自动增量转投 `AI-Cloud-Hub/inbox-drop/`），或直接放入 `AI-Cloud-Hub/inbox-drop/`；由 `cloud-hub-01` + `ky-4090` 自动解析并在 `projects/zhangqiu/INBOX.md` 与 `CORPUS_INDEX.md` 登记后，运行 `scripts/sync_mineru_to_local.py` 刷新本地目录。
3. 在私有区围绕 `parsed/*/full.md` 与物理页码整理条目，核对坐标、年代和插图版权后准备公开候选。
4. 公开内容获授权后接入地图、固定详情页和基于证据的问答。
5. 仅在用户需要时执行生产构建（`scripts/build_public.py`）与阿里云部署。
