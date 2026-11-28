# 内容数据结构

用少量明确对象支持资料书房、地点列表、地图、时间线和未来的带出处问答。

## 来源 Source

`source_id` 是稳定标识，文件改名不变。私有清单含 `drive_file_id`、`source_url`、`original_filename`、`source_sha256` 和处理产物位置；公开目录只含书目及必要的处理统计。

书目字段：`title`、`alternate_title`、`author_or_editor`、`publisher`、`publication_year`、`edition`、`bibliographic_evidence`。未知值使用 `null`。年份必须附核对依据，不能把会议举办年份、前言日期或文件上传日期混为出版年。

## 页面 Page 与图片 Asset

页键为 `(source_id, physical_page)`，其中 `physical_page` 是从 1 起的 PDF 页码。`printed_page` 未核对时为空。保留 `text`、`method`、`status`、`warnings`、`verification_status`、图片映射和 OCR 诊断。

图片具有 `asset_id`、`sha256`、`path`、`roles` 和 `public_status`。同一图像可以出现在不同页；因此图片本体与页上出现位置分别记录。`page_scan` 不能被当成独立文物照片；透明遮罩不作为独立内容展示。

## 条目 Entry

```json
{
  "entry_id": "zq-entry-stable-slug",
  "title": "待填写的条目标题",
  "summary": "根据来源整理的短摘要",
  "type": "村镇",
  "record_type": "historical_record",
  "status": "draft",
  "verification_status": "pending_review",
  "time_label": "资料中的原始时间表述",
  "start_year": null,
  "end_year": null,
  "time_precision": "unknown",
  "place_names": ["地点名"],
  "places": [],
  "citations": [{"source_id": "ZQ-EXAMPLE", "physical_page": 1, "printed_page": null}],
  "uncertainties": [],
  "assets": []
}
```

上例是字段模板，不是一条史实。年份采用普通历史纪年：公元前年份为负数，公元后为正数；没有公元 0 年，未知用 `null`。跨区间、约数、朝代、传说年代要保留原文标签，不能强迫变成精确日期。

未来渲染层只读取允许公开的条目，并根据 地点记录中的 `coordinates` 决定是否绘制地图点。没有坐标并不意味着条目不可读。坐标如果来自不同地图体系，先规范转换再显示，不能混用 WGS84、GCJ02、BD09。

## 站点当前数据

- `site/data/catalog.json`：公开来源目录，本轮为空模板。真实目录为被忽略的 catalog.local.json，由本地模式读取。
- `site/data/entries.json`：已进入站点数据层的条目列表；初始化为空，只有明确授权公开的内容才进入此文件。
- `site/data/entries.local.json`：明确启用的本地模式所用的私有条目，可包含有出处的待复核草稿；不计入已核验内容，也不进入公开构建。
- `data/private/`、本地 `inbox/`：被 Git 忽略的私有材料区。

完整 OCR 不是用于直接发布的网站内容，也不是“事实数据库”。未来问答需要检索页级证据、回答后给出处，未覆盖的问题明确说明缺少材料。

地点记录置于 `places` 数组：`place_id`、`name`、`aliases`、`coordinates`（[经度, 纬度]，未知为null）、`crs`、`precision`、`evidence`、`verification_status`。执行 `python scripts/validate_public.py` 校验来源引用、页码范围和公开状态。
