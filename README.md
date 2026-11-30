# AI 章丘 (`zhangqiu`)

聚焦**山东济南章丘**的 AI 互动历史文化地理站点（交互体验参考 [wowhistorymap.com](https://wowhistorymap.com/)），用空间地图 + 历史时间轴 + AI 知识问答，串联起城子崖与龙山文化、古齐长城与东平陵故城、百脉泉与李清照故里、章丘村镇地名沿革、文物古迹、非遗传承与民间传说，方便分享到章丘人论坛与家族群。

## 核心设计方向

- **互动历史时间轴 + 地理空间图层**：按朝代/年代滑块切换章丘历史疆域沿革、古治所变迁（东平陵、高唐、女郎山、绣惠、明水等）、遗址文物、古桥庙宇、泉群水系与村镇地名卡片。
- **结构化地方志知识库**：从《龙山文化与早期文明》《章丘县志（1992）》《千年章丘》《章丘文物汇考》《章丘民间故事一百篇》《章丘市地名志》等地方文献提取时间、坐标、人物、典故与高清配图。
- **本地开发优先，阿里云生产部署**：先在本地（`D:\Code\zhangqiu`）迭代验证前端地图/年表/RAG 体验，后续部署到自有阿里云服务器并绑定自定义域名。

## 数据流与协同方式

详见 [docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md)：
1. 向 Google Drive `AI-Cloud-Hub/inbox-drop/` 投递章丘相关的 PDF、网页链接、音视频或图文笔记；
2. `cloud-hub-01`（必要时调度 `ky-4090` 4× RTX 4090 D 做 OCR 与音视频转录）自动完成解析、摘编与归档，并将全文与插图写入 `AI-Cloud-Hub/datasets/zhangqiu/parsed/` 及 `AI-Cloud-Hub/inbox-processed/`；
3. 由开发流程消费 Drive 上的解析语料，抽取出轻量结构化 JSON/GeoJSON（遗址、文物、时间线、地名志条目）合入站点工程。

## 公开仓库边界（重要）

本仓库为 **Public** 仓库，请严格遵守以下约束：
- **禁止提交** 原始完整 PDF 电子书或整本全量 OCR 文本转储（保留在 Google Drive `AI-Cloud-Hub/datasets/zhangqiu/`）；
- **禁止提交** 阿里云服务器 IP、域名管理凭据、SSH 私钥、`.env` 或任何 API Key；
- 仓库内仅存放网站前后端代码、脱敏后的结构化地理/历史条目索引及授权或合理引用级别的衍生内容。


## 本地原型与资料工具

本轮先实现资料书房、搜索、来源详情及地图/故事入口。公共仓库的数据目录初始为空；用户指定Drive中的真实书目、OCR产物、处理统计和内容草稿保留私有。

```bash
python3 -m http.server 8080 --bind 127.0.0.1 --directory site
```

打开 `http://127.0.0.1:8080/` 查看公开空模板。运行 `python scripts/sync_mineru_to_local.py` 将 `ky-4090` MinerU 解析元数据与 `CORPUS_INDEX.md`（或手动导出的开发包）生成本地 gitignored 的 `catalog.local.json` 与 `entries.local.json` 放到 `site/data/`，再打开 `http://127.0.0.1:8080/?local=1` 查看私有来源目录与整理草稿。没有条目时，`entries.local.json` 可使用 `{"schema_version":1,"entries":[]}`。该模式仅在本机回环地址启用；草稿保留待复核标记，上线前另行选择经过授权的公开内容。

- [协作约定](AGENTS.md)
- [当前接入与状态约定](docs/WORKFLOW.md)
- [数据结构](docs/DATA_MODEL.md)
- [语料校勘原则与长期校勘清单架构](docs/COLLATION_CHECKLIST.md)（Schema：[`schemas/corpus_collation_checklist.schema.json`](schemas/corpus_collation_checklist.schema.json)）
- [PDF解析脚本与同步工具](scripts/README.md)
- [项目上下文](docs/PROJECT_CONTEXT.md)
- [链接投料模板](templates/link-inbox.md)

大型或扫描版 PDF 主路径统一由 `cloud-ops-bus` 调度 `ky-4090`（4× RTX 4090 D）运行 MinerU 4.2.3 GPU 解析，并通过 Vertex AI 生成结构化简报与 `CORPUS_INDEX.md`；跨册异文、讹误留痕与内在联系由长期校勘清单（数据平面位于 `AI-Cloud-Hub/research/zhangqiu/CORPUS_COLLATION_CHECKLIST.md` 与 `corpus_collation_checklist.jsonl`）按 P1/P2/P3 原则持续跟踪；`scripts/sync_mineru_to_local.py` 负责将 Drive 解析产物桥接至本地原型，`scripts/ingest_pdf.py`（RapidOCR）则保留为无远端 GPU 时的 Linux 离线应急方案。`done`、内容核验与公开状态严格分开保存。运行 `python3 scripts/validate_public.py` 检查公开目录的引用与数据边界，运行 `python3 scripts/validate_collation_checklist.py tests/fixtures/collation_checklist_sample.jsonl --forbid-private-ids` 校验校勘清单 Schema 与公开边界，运行 `python3 -m unittest discover -s tests -p "test_*.py"` 执行回归测试。

构建公开文件集合（不部署）：`python scripts/build_public.py --output dist/public`。脚本只复制明确列出的公开文件，不包含本地目录、原件、解析包或草稿。后续服务器应使用此输出目录，不能把含私有目录的整个开发目录直接公开。
