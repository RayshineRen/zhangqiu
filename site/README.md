# AI 章丘静态站点模板

这是不依赖构建工具、外部字体、地图服务或模型接口的静态站点模板。公开版本的资料目录和故事条目均为空，不包含私人资料的书名、版本、页数、识别结果或处理批次。

## 启动与两种模式

在仓库根目录执行：

```bash
python3 -m http.server 8080 --bind 127.0.0.1 --directory site
```

默认打开 `http://127.0.0.1:8080/`：加载公开的 `data/catalog.json` 空目录，展示导入说明。

需要查看自己的资料时，把私有目录保存为 `site/data/catalog.local.json`，把本地条目保存为 `site/data/entries.local.json`（没有条目时使用 `{"schema_version":1,"entries":[]}`），然后打开：

```text
http://127.0.0.1:8080/?local=1#sources
```

本地模式必须同时满足以下两个条件：

1. 主机名严格等于 `localhost`、`127.0.0.1` 或 IPv6 回环地址 `::1`。
2. URL 查询参数为 `local=1`。

其他主机名即使带有 `local=1`，加载器也只请求公开的 `catalog.json` 与 `entries.json`，不会请求任何 `*.local.json`。本地目录或条目文件缺失、格式无效时显示错误，不把未加载的数据标成完成。

**本地模式选择不是文件访问控制。** 请仅绑定回环地址启动带私人资料的工作目录，切勿将 `*.local.json`、私有附件或处理报告复制到公网服务器、公开仓库或静态托管产物中。正式公开版本应使用不含这些文件的独立目录。本地文件由 `.gitignore` 排除，公开提交只保留通用模板。

JSON 使用相对路径加载，需要 HTTP 服务，不支持直接双击 `index.html`。

## 当前功能

- `#sources`：资料目录，题名/来源 ID/主题搜索，资料分类筛选，来源详情弹窗；空目录显示本地导入指引。
- `#map`：地点索引与地图功能预览。尚未接入地理底图，未绘制未经证实的坐标或历史边界。
- `#stories`：有出处的公开条目列表，关键词和年代范围筛选，正文与引用详情。
- `#about`：项目说明、资料处理约定与不同完成状态。
- 桌面与手机布局、键盘焦点、弹窗 Escape 关闭、`/` 聚焦资料搜索。

## 私有来源目录接口

`catalog.local.json` 使用与公开空模板相同的结构。以下只是通用字段示例，不含真实来源资料：

```json
{
  "schema_version": 1,
  "project": "AI 章丘",
  "batch_status": "empty",
  "sources": [
    {
      "source_id": "SOURCE-EXAMPLE",
      "title": "示例题名（请替换）",
      "short_title": "示例简称",
      "subtitle": "版本信息待核对",
      "category": "资料分类",
      "status": "queued",
      "page_count": null,
      "images_count": null,
      "publication_year": null,
      "description": "拟整理方向，不是事实摘要。",
      "suggested_topics": [],
      "verification_status": "pending_review",
      "public_fulltext": false
    }
  ]
}
```

`status` 支持 `queued / processing / done / needs_ocr / needs_review / failed`。`done` 仅指解析完成。统计从加载的目录计算；空目录显示零和“等待导入”，不显示“处理中”。`page_count` 指 PDF 物理页数；`images_count` 指提取图像数，不应填成未经核对的独立插图数。

来源详情还支持可选的 `original_title`、`alternate_title` / `alternate_titles`、`edition`、`publisher`、`bibliographic_status` 和 `bibliographic_evidence`。`bibliographic_evidence` 可为字符串或由 `{field, pdf_page, note}` 组成的数组。`bibliographic_status=reviewed` 或 `verified` 表示书目已核对，不代表资料中的全部历史内容已复核。未核对的出版年份显示“待核对”。

## 条目接口

公开的 `data/entries.json` 初始内容为 `{"schema_version":1,"entries":[]}`。未来的通用条目接口如下；这只是字段说明，不是可发布内容：

```json
{
  "entry_id": "ENTRY-EXAMPLE",
  "title": "条目标题",
  "type": "条目类型",
  "summary": "经过复核的摘要",
  "body": "经过复核的正文",
  "status": "draft",
  "verification_status": "pending_review",
  "time_label": "年代原文",
  "start_year": null,
  "end_year": null,
  "tags": [],
  "place_names": [],
  "places": [],
  "citations": []
}
```

公开模式只有同时满足 `status=published`、`verification_status=reviewed`、且 `citations` 非空的条目会显示。引用支持 `source_id/physical_page/pdf_page/printed_page/section/public_url`，物理页码优先读取 `physical_page`；字段约定不代表授权将私人资料发布到公开目录。

在严格本地模式中，`entries.local.json` 还允许阅读具有引用、`status=draft` 且 `verification_status=source_checked` 或 `pending_review` 的条目。所有这类卡片和详情均标为“整理草稿 · 待复核”，保留不确定说明；不计入“已核验故事”，也不用于地图地点索引。`source_checked` 只表示做过来源抽样检查，不等于内容已完成复核。可以从私有草稿文件复制条目到此目录，保持原有状态，不要为了预览而改成 `published`。

内容以纯文本渲染，不执行嵌入 HTML；外部来源链接仅允许 HTTP(S)。`places` 项支持 `place_id/name/aliases/verification_status/location_note`，地点索引只显示 `reviewed` 的地点。坐标和底图将另行实现，当前不假装已完成地图定位。

## 开发与发布边界

此目录是本地开发基础，本轮未部署。公开仓库保存程序和通用模板；真实资料目录及识别产物通过私有交付保留。当前站点没有 AI 聊天、用户账户、投稿存储或自动同步 Drive，页面未声称这些功能已经可用。
