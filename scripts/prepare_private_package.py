#!/usr/bin/env python3
"""Add original-source references to completed local packages, without uploading them."""
import argparse
import json
from pathlib import Path


def image_package_description(manifest):
    transport = manifest.get('transport')
    if not transport:
        return 'images.zip 含全部图像及完整 image_index.json，解压后按索引回查来源页。\n'
    if transport.get('format') != 'independent_zip_parts' or not transport.get('parts'):
        raise ValueError('Unsupported or incomplete image transport metadata')
    text = '## 图像分卷下载与解压\n\n'
    text += f"原始 images.zip 保留本地，大小为 {transport['canonical_file_bytes']:,} 字节；此次不上传这个超限文件。以下 {len(transport['parts'])} 个文件是可独立解压的 ZIP 分卷：\n\n"
    for part in transport['parts']:
        text += f"- `{part['name']}`：{part['bytes']:,} 字节，{part['image_count']} 张去重图像，SHA256 `{part['sha256']}`。\n"
    text += '\n下载全部分卷，然后把每个 ZIP 依次解压到同一个空目录。每卷均附相同的完整 image_index.json，遇到同名索引可保留或覆盖；各卷中的图像文件互不重复，全部解压后才包含完整图像集合。不要把这些独立 ZIP 当作二进制切片拼接。\n\n'
    text += '各图像字节与原始 images.zip 一致；已核对分卷 CRC、每图 SHA256 和全量覆盖。manifest.json 的 outputs 保留原始产物校验值，transport 另记实际传输分卷、体积上限及原始 ZIP 的 SHA256。\n'
    return text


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
        images_description = image_package_description(manifest)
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
        text += 'text.md/text.txt 按PDF物理页码排列；pages.jsonl含行位置、置信度及警告；manifest.json记录原件/产物哈希、引擎版本和问题页码。置信度不是准确率，原扫描可能存在无法恢复的信息。\n\n'
        text += images_description
        (directory / 'README.md').write_text(text, 'utf-8')
        print(json.dumps({'source_id': source['source_id'], 'prepared': True}, ensure_ascii=False))


if __name__ == '__main__':
    main()
