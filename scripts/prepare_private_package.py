#!/usr/bin/env python3
"""Add original-source references to completed local packages, without uploading them."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('registry', help='Private source registry JSON')
    parser.add_argument('--processed', required=True)
    args = parser.parse_args()
    sources = json.loads(Path(args.registry).read_text('utf-8'))
    for source in sources:
        directory = Path(args.processed) / source['source_id']
        manifest_path = directory / 'manifest.json'
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text('utf-8'))
        if manifest.get('status') != 'done' or not manifest.get('parsing_complete'):
            continue
        reference = {key: source.get(key) for key in ('source_id', 'title', 'original_filename', 'drive_file_id', 'drive_url', 'size_bytes')}
        reference['source_sha256'] = manifest['source_sha256']
        reference['original_location_note'] = '原件保留原位置；本文件关联同一原件，不复制或移动原件。'
        (directory / 'source.json').write_text(json.dumps(reference, ensure_ascii=False, indent=2) + '\n', 'utf-8')
        text = f"# {manifest['title']}：解析结果\n\n"
        text += f"- 来源编号：{manifest['source_id']}\n- 原件：[打开原PDF]({source.get('drive_url', '')})\n"
        for label, key in [('PDF物理页数', 'page_count'), ('非空文本页', 'pages_with_text'), ('抽取的去重图像', 'unique_image_count')]:
            text += f'- {label}：{manifest[key]}\n'
        text += f"- 标记待复核页：{len(manifest['quality_review_pages'])}\n\n"
        text += '解析状态为 done：逐页处理和产物完整性检查已完成；OCR及历史内容尚未逐条校对。扫描页不是独立插图，图片裁剪和图注整理另行进行。\n\n'
        text += 'text.md/text.txt 按PDF物理页码排列；pages.jsonl含行位置、置信度及警告；images.zip含图像及索引；manifest.json记录原件/产物哈希、引擎版本和问题页码。置信度不是准确率，原扫描可能存在无法恢复的信息。\n'
        (directory / 'README.md').write_text(text, 'utf-8')
        print(json.dumps({'source_id': source['source_id'], 'prepared': True}, ensure_ascii=False))


if __name__ == '__main__':
    main()
