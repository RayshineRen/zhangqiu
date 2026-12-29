# 本机试读与独立版本

以下命令在仓库根目录执行，示例使用 Python 3.12。站点采用原生 HTML、CSS 和 JavaScript。基础地图、阅读器和文字检索无需在线地图、外部字体或模型密钥。

## 日常打开

Windows 双击根目录的 `AI-Zhangqiu.cmd`，也可以在终端运行下面的命令。

```bash
python scripts/serve_local_rag.py --open
```

首次打开需要建立内存索引。启动器默认检查回环端口 8080，已有本机阅读服务时打开其页面。其他应用占用端口时，可运行 `python scripts/serve_local_rag.py --port 0 --open`。端口改变后浏览器会使用另一份本地存储。终端按 `Ctrl+C` 关闭本次服务。

| 想做的事 | 入口与限制 |
| --- | --- |
| 看空模板 | 打开 [公开模式](http://127.0.0.1:8080/#map)。空书目时可浏览基础图层与专题路线 |
| 读私有资料 | 打开 [本机试读](http://127.0.0.1:8080/?local=1#map)。主机必须是 `127.0.0.1`、`localhost` 或 `[::1]` |
| 查索引情况 | [健康信息](http://127.0.0.1:8080/api/health)显示参与检索的书目、正文页、摘记和高相关校勘数。书影索引可用时另列 `pdf_sources` |
| 仅看静态界面 | 运行 `python -m http.server 8080 --bind 127.0.0.1 --directory site`。问答仅查浏览器已加载的条目，无法打开原页摘录和书影 |

浏览器的模式开关只决定请求哪些资料。开发目录含私人文件，只能用于本机。不要在共享网盘、局域网或公网提供整个工作目录。

## 刷新私有阅读版

### 书目和单书层

遵循 [资料流水线](DATA_PIPELINE.md)，先完成 Drive 基线核对和解析镜像同步。以下示例使用已有本机镜像、首批种子、单书分片、校勘清单和 B 表。命令不上传。无种子的全新资料库可省略 `--seed-entries`，保留原有种子的资料库应继续传入该参数。

```bash
python scripts/sync_mineru_to_local.py --parsed-root data/private/drive_mirror/parsed
python scripts/merge_entry_shards.py --catalog site/data/catalog.local.json --parsed-root data/private/drive_mirror/parsed --seed-entries data/private/drive_mirror/research/首批知识条目草稿.json --shards-dir data/private/shards --gazetteer data/private/places_gazetteer.jsonl --require-anchors --output site/data/entries.local.json
```

目录同步默认保护非空条目集。只在 `scripts/catalog_specs.py` 登记新增书目。单书证据由分片合并生成，不能手改 `entries.local.json`。地名覆写以 B 表为准，导出 A 表需要指定新路径，禁止覆盖 B 表。C 表的数字 ID 留在离线对照资料中。

### 专题、校勘与图像

以下步骤需要本机策展稿、规范校勘 JSONL、地名表、照片清单及已导出的图片。图片解码和 PDF 书影使用额外依赖。先检查，再生成。

```bash
python -m pip install -r requirements-preview.txt
python scripts/prepare_local_reader.py --check
python scripts/prepare_local_reader.py
python scripts/prepare_local_reader.py --verify
```

输出位于 `site/local/reading/`（若 `data/private/media/media_manifest.jsonl` 登记了 `media_category="aerial_panorama"` 条目，还会同步生成仅本机可读的 `site/local/aerial/panoramas.json` 与原图帧副本）。专题正文保留原稿。阅读器将直接引文、校勘旁证和待核引文分开。图版锚点没有文字摘录时可按物理页看书影。图片须在批准清单中且校验通过，GFDL 单一授权图暂缓展示。`--check` 只校验当前输入，`--verify` 将当前输入重新生成的字节与实际导出逐份比较。二者均不写文件。未写入新分片时页面仍显示上次生成的版本。

如果本机仅同步了私有高空航拍全景（如 `AI-Cloud-Hub/datasets/zhangqiu/media/20261229-102207-01-20261229-zhangqiu-douyin-aerial-/` 的 `slide_01.jpg`–`slide_06.jpg`），也可单独刷新并校验高空全景预览（完整同步命令与逐帧地标模板见 [资料工作流](WORKFLOW.md)）：

```bash
python scripts/prepare_local_reader.py --aerial-only
python scripts/prepare_local_reader.py --aerial-only --verify
```

打开 [本机高空全景](http://127.0.0.1:8080/?local=1#photos?group=高空全景) 即可按地标筛选并放大平移查看原图地名标注；公开模式（无 `?local=1`）与 `scripts/build_public.py` 均不会加载或导出 `site/local/aerial/`。

| 核对入口 | 处理方式 |
| --- | --- |
| `#checks?type=citations` | 原稿标出的页与直接书证和所引异文均未对应，保留上下文和书目 |
| `#checks?type=places` | 以相同语义 ID 并列两处坐标。未核地点在试读地图上跟随当前 B 表，保留稿中位置及球面距离 |
| `#checks?type=areas` | 检查镇街边界包含关系与备注中的镇街名。边界年代、坐标精度或同名异地均可能造成差异 |
| `#checks?type=notes` | 查看校勘类别、异文摘要与可回查的页码。长范围仅保留原标注，未将整本资料开放给书影接口 |
| `#checks?type=photos` | 查看暂未采用的影像引用 |
| `#checks?type=articles` | 进入待复核稿。核验与授权应记在原流程中 |

### 细化地图与古图

本地详图使用 `data/private/geo/` 下的 `zhangqiu_18_townships_wgs84.geojson`、`zhangqiu_water_and_springs_wgs84.geojson`、`zhangqiu_qi_great_wall_wgs84.geojson`，叠加 B 表和公开参考底图。文保及古图需要各自的名录、控制点及授权范围内的原图。缺少这些材料时可使用基础地图。

```bash
python -m pip install -r requirements-geo.txt
python scripts/build_local_atlas.py
python scripts/build_heritage_layer.py --check
python scripts/georef_historic_map.py --check
```

后两条命令移除 `--check` 后按脚本默认值写本机导出和报告。古图配准显示控制点拟合误差，有独立检查点时另列误差。距离按当前参考点计算，详细路线和旧城范围仍需核对。图层使用的 OSM 数据保留 © OpenStreetMap contributors (ODbL 1.0) 署名。

### 可选的原书页预览

将本机可读的原件目录传入 `--pdf-root`。单册通过解析元数据确定候选，再比对整份 SHA-256 和物理页数。需要多册映射时另传 `--volumes`，单册库省略此参数。

```bash
python scripts/local_page_images.py --pdf-root "<本机挂载的原件目录>" --volumes data/private/pdf_volumes.json
```

合订映射按来源编号组织。每项的 `source_sha256` 对应入库合订版本，`parts` 按原件顺序记录每一册的 `file`、`sha256` 和 `pages`。文件名只允许目录直属 PDF。脚本核验每册及合计页数，不能据此证明另一份合订 PDF 逐字节一致。阅读器同时显示合订页、册号和册内页。顺序依据不足时保留疑问，不自行补造映射。

私有索引写入 `data/private/pdf_sources.json`。回环服务只向已有书证、可定位的校勘、小范围待核页和最近返回的检索命中提供单页 JPEG。首读或原件属性变化时重核指纹。服务不接受文件名、路径、页区间或渲染参数。缺少依赖或索引失效时，书目和文字检索可独立工作。换盘、换版或重新拆卷后重新生成索引。

## 独立版本与发布前检查

仓库 `site/data/catalog.json` 与 `site/data/entries.json` 始终为空模板。模板验证使用独立的空输出目录和未占用的文件名。

```bash
python scripts/build_public.py --output dist/template --archive dist/template.tar.gz
python scripts/build_public.py --verify-archive dist/template.tar.gz
```

只有取得人工核准和公开授权后，才使用以下独立版本流程。先将经过筛选的公开书目放在 `data/private/public-edition/data/catalog.json`。只保留必要书目信息，来源设 `public_fulltext=false`。所有引文必须指向该版本目录内的书目且页码有效。不要复制本地目录或将草稿批量改为已审核。

```bash
python scripts/curate_canonical_entries.py --compile-public --catalog data/private/public-edition/data/catalog.json --output data/private/public-edition/data/entries.json
python scripts/build_public.py --edition data/private/public-edition --require-entries --output dist/release --archive dist/release.tar.gz
python scripts/build_public.py --edition data/private/public-edition --require-entries --verify-archive dist/release.tar.gz
```

- `--compile-public --dry-run` 只做资格检查。编译器过滤未同时满足 `published` 和 `reviewed` 的文章，核对单书证据和坐标，按公开字段投影。`--require-entries` 阻止空版本作为内容包。
- 书目可通过 `public_layers` 显式选择 `heritage` 和 `historic`。仅选择已核准的图层。文保使用独立的 `data/heritage_sites.json`，需保留 OSM 署名并重算与已公开文章的双向引用。古图使用 `data/historic_maps.json` 与 `layers/historic_maps/*.webp`，逐图核对来源、物理页、权利说明、署名、尺寸与哈希。
- 构建只带入已公开文章引用的照片。照片文件来自 `site/assets/photos/`，该目录继续由 Git 忽略。导出图片须与许可、署名、SHA-256 及尺寸对应，拒绝残留 EXIF 或 XMP 的导出。
- 归档按排序和固定时间戳生成。Git 检出的站点模板文本统一使用 LF 行尾，媒体和带摘要的分片保留原有字节。校验针对当前输入重新构建的字节，拒绝过期、篡改及附加内容。应在同一工具环境中完成打包与校验。构建、校验均不会部署或对外发送。

提交前按 [协作约定](../AGENTS.md) 运行四项门禁。完整本机测试需要 Chromium 系浏览器及 `requirements.txt`、`requirements-geo.txt`、`requirements-preview.txt` 中的依赖。
