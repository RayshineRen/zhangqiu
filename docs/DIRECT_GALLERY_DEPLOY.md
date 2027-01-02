# 部署期直接图集清单与打包方案

本方案用于在不向公开 Git 仓库提交二进制照片或私有清单的前提下，在静态部署产物中生成直接图集清单与媒体目录，使部署后的站点在**默认入口（不带 `?local=1`、不依赖 `catalog.json` 显式开关）**直接展示完整图集，并保留全部交互能力与署名信息。

## 1. 架构与目录约定

公开仓库内的 `site/data/catalog.json` 与 `site/data/entries.json` 始终保持空模板，`site/assets/gallery/` 与 `direct_gallery.json` 均被 `.gitignore` 和 `scripts/check_repo_boundary.py` 严格拦截，不会进入 Git 历史。

部署构建在仓库外或 `dist/` 构建输出目录中生成以下静态资源（Schema 见 [`../schemas/direct_gallery.schema.json`](../schemas/direct_gallery.schema.json)）：

```text
<site-output>/
├── index.html
├── app.js
├── data/
│   ├── catalog.json              # 保持公开空模板
│   ├── entries.json              # 保持公开空模板
│   ├── eras.json
│   └── direct_gallery.json       # 部署期生成的图集清单（含两组共 46 张元数据与 SHA-256）
└── assets/
    └── gallery/
        ├── sizhong-2008/
        │   └── slide_01.webp … slide_31.webp   # 组 1：2008 年初章丘四中生活圈与明水城区老照片（31 张）
        └── aerial-panorama/
            └── slide_01.webp … slide_15.webp   # 组 2：当代章丘高空全景（15 张）
```

### 前端加载与回退行为

1. **默认入口直接展示**：非 `?local=1` 模式下，前端启动时同源探测相对路径 `data/direct_gallery.json`。若清单存在且校验通过，默认入口（无 URL hash、无 `?local=1`、无需修改 `catalog.json`）直接进入「影像志」视图，按原始顺序完整渲染 `31 + 15 = 46` 张影像。
2. **双分组、署名与查看器能力**：
   - 提供「全部（46）」「2008四中与明水老照片（31）」「当代章丘高空全景（15）」分组切换及按地标筛选、关键词检索；
   - 完整保留原作者署名、原始来源链接、拍摄时间（`2008 年初` / `unknown`）、逐图说明与原图地名标注，不显示“仅本机参考 / 版权受限 / 内测参考”等门控提示；
   - 复用现有大图查看器的多级缩放（滚轮、`＋` / `－` / `0`）、拖拽与方向键平移、左右帧切换（按钮、触屏滑动、`[` / `]`），以及与 `#map` 时空地图的地名跳转联动。
3. **清单缺失无感回退与 `?local=1` 隔离**：
   - 当 `data/direct_gallery.json` 不存在（返回 `404`，例如全新克隆或纯模板构建）时，站点静默回退到默认 `#map` 时空地图视图，不报错、不提示异常；
   - 本机回环 `?local=1` 模式不请求 `data/direct_gallery.json`，既有本地书房、单书摘记、校勘核对与 `local/aerial/` 流程完全不受影响。

## 2. WebP 内容 `.jpg` 扩展名的识别与处理

上游暂存目录中的 `slide_XX.jpg` 实际二进制多为 `RIFF....WEBP`（VP8/VP8X）格式。若直接保留 `.jpg` 扩展名部署，部分静态 Web 服务器（按扩展名返回 `Content-Type: image/jpeg` 并开启 `X-Content-Type-Options: nosniff`）可能导致图像解析异常。

`scripts/build_direct_gallery.py` 使用 Pillow 对每张输入文件执行真实二进制头与像素解码检查：

- **真实格式为干净 WebP（无 EXIF/XMP 块）**：直接保持原始 WebP 字节零损耗输出，并将扩展名规范化为 `.webp`（如 `slide_01.webp`），零画质损失；
- **含 EXIF/XMP 元数据的 WebP 或真实 JPEG/PNG**：默认（`--output-format webp`）自动按 EXIF 方向旋正、剥离私有元数据并以高画质（`quality=92`）输出为 `.webp`（亦可通过 `--output-format match` 按检测到的真实格式输出对应扩展名）；
- 清单中的 `path`、`filename`、`format`、`width`、`height` 与 64 位 `sha256` 均基于最终落盘字节精确计算。

## 3. 打包与校验命令

准备仓库外的暂存目录（包含 `sizhong/` 与 `aerial/` 两个子目录，各含 `slide_XX.jpg` 与 `metadata.json`；可选包含 `reports/` 消化报告目录）：

```bash
# 方式一：一步构建公开静态站点并注入 46 张直接展示图集（推荐）
python3 scripts/build_direct_gallery.py \
  --build-public \
  --staging-dir /path/to/staging-media \
  --site-output /path/to/dist/public

# 方式二：先运行标准公开构建，再显式指定两组子目录生成图集清单与媒体文件
python3 scripts/build_public.py --output /path/to/dist/public
python3 scripts/build_direct_gallery.py \
  --sizhong-dir /path/to/staging-media/sizhong \
  --aerial-dir /path/to/staging-media/aerial \
  --site-output /path/to/dist/public

# 校验构建产物中的清单结构、敏感信息拦截、图像真实格式、尺寸与 SHA-256
python3 scripts/build_direct_gallery.py \
  --verify \
  --site-output /path/to/dist/public
```

### 安全防呆约束

- 脚本强制忽略 `metadata.json` 或报告中的 `duplicate_of` 疑似重复标记，按 `metadata.slide_paths` 原始顺序全量导出并校验总张数；
- 脚本拒绝向 Git 跟踪的 `site/` 源目录写入任何部署产物；
- 写出 `data/direct_gallery.json` 前自动扫描并拒绝任何疑似 Google Drive File ID、内部绝对路径、分享追踪参数、凭据密钥或服务器 IPv4 地址。
