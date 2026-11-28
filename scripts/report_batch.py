#!/usr/bin/env python3
"""Build local-only reports from a private catalog and private PDF manifests."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import tempfile

BIBLIOGRAPHIC_FIELDS = {
    'author_or_editor': '作者或编者', 'publisher': '出版者', 'edition': '版本',
    'publication_year': '出版年份', 'publication_year_basis': '年份依据',
    'bibliographic_status': '书目核对状态', 'verification_status': '内容核对状态',
}
MANIFEST_FIELDS = (
    'source_id', 'status', 'source_sha256', 'page_count', 'pages_with_text',
    'text_characters', 'unique_image_count', 'page_status_counts',
    'quality_review_pages', 'empty_nonblank_pages', 'checks',
    'configuration_sha256', 'pipeline_version', 'parsing_complete',
    'verification_status', 'public_status',
)


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def display(value):
    if value is None or value == '':
        return '—'
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)


def cell(value):
    return display(value).replace('|', '\\|').replace('\n', ' / ').replace('\r', '')


def as_list(value):
    return [] if value is None else value if isinstance(value, list) else [value]


def private_output(root, relative):
    path = root / relative
    if path.resolve() != path:
        raise ValueError(f'Refusing an output redirected through a symlink: {relative}')
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--processed', required=True,
                        help='Private directory containing <source-id>/manifest.json')
    parser.add_argument('--root', default=str(Path(__file__).resolve().parents[1]),
                        help='Repository root; output paths are fixed below this root')
    parser.add_argument('--catalog', help='Private input catalog; default: site/data/catalog.local.json')
    parser.add_argument('--batch-id', default='local-batch', help='Batch identifier, not a path')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', args.batch_id):
        parser.error('batch-id must use letters, digits, dots, underscores or hyphens')
    root, processed = Path(args.root).resolve(), Path(args.processed).resolve()
    catalog_path = Path(args.catalog).resolve() if args.catalog else root / 'site/data/catalog.local.json'
    catalog = json.loads(catalog_path.read_text('utf-8'))
    if not isinstance(catalog, dict) or not isinstance(catalog.get('sources'), list):
        raise ValueError('The private catalog must be an object containing a sources array')
    output_catalog = private_output(root, 'site/data/catalog.local.json')
    output_report = private_output(root, 'docs/private/FIRST_BATCH.md')
    output_batch = private_output(root, f'data/private/batches/{args.batch_id}.json')
    rows, machine_rows, source_ids = [], [], set()
    for source in catalog['sources']:
        source_id = source.get('source_id')
        if not isinstance(source_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', source_id):
            raise ValueError('Every source must have a safe source_id identifier')
        if source_id in source_ids:
            raise ValueError(f'Duplicate source_id: {source_id}')
        source_ids.add(source_id)
        manifest_path = processed / source_id / 'manifest.json'
        manifest = json.loads(manifest_path.read_text('utf-8')) if manifest_path.is_file() else {}
        if manifest and manifest.get('source_id') != source_id:
            raise ValueError(f'Manifest source_id mismatch: {source_id}')
        source['status'] = manifest.get('status', 'queued')
        if manifest.get('page_count') is not None:
            source['page_count'] = manifest['page_count']
        for target, origin in (('images_count', 'unique_image_count'),
                               ('pages_with_text', 'pages_with_text'), ('text_characters', 'text_characters')):
            source[target] = manifest.get(origin)
        source['review_page_count'] = len(manifest['quality_review_pages']) if 'quality_review_pages' in manifest else None
        machine = {key: manifest.get(key) for key in MANIFEST_FIELDS}
        machine.update(source_id=source_id, title=source.get('title', source_id),
                       manifest_available=bool(manifest),
                       bibliography={key: source.get(key) for key in BIBLIOGRAPHIC_FIELDS},
                       bibliographic_evidence=source.get('bibliographic_evidence', []),
                       quality_notes=source.get('quality_notes', []))
        machine_rows.append(machine)
        rows.append('| ' + ' | '.join(cell(value) for value in (
            source_id, source.get('short_title', source.get('title', source_id)),
            source.get('page_count'), source['status'], source.get('pages_with_text'),
            source.get('images_count'), source.get('review_page_count'))) + ' |')
    count = len(catalog['sources'])
    done = sum(source['status'] == 'done' for source in catalog['sources'])
    known_pages = sum(source.get('page_count', 0) for source in catalog['sources']
                      if isinstance(source.get('page_count'), int) and not isinstance(source.get('page_count'), bool))
    catalog['batch_status'] = 'empty' if not count else ('done' if done == count else 'processing')
    catalog['updated_at'] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec='seconds')
    catalog['total_physical_pages'] = known_pages
    batch = {'batch_id': args.batch_id, 'updated_at': catalog['updated_at'],
             'status': catalog['batch_status'], 'scope': 'private_local_only',
             'source_count': count, 'completed_source_count': done,
             'known_physical_pages': known_pages, 'sources': machine_rows}
    text = '# 本地资料处理报告\n\n'
    text += f"批次：{args.batch_id}。更新：{catalog['updated_at']}（北京时间）。\n\n"
    text += f'本地解析完成 {done}/{count} 份；目录中已知 PDF 物理页数合计 {known_pages:,} 页。'
    text += '本报告不检查远程归档状态，Drive 中的完成目录须另行核对。\n\n'
    text += '| 来源 ID | 资料名 | PDF 页数 | 解析状态 | 非空文本页 | 去重图像 | 待复核页 |\n'
    text += '| --- | --- | ---: | --- | ---: | ---: | ---: |\n'
    text += '\n'.join(rows) + '\n\n'
    text += '''## 如何理解结果

- done 表示解析工具报告机械处理完成；内容核对和公开状态仍独立保存。
- 页数是包含封面等页面的 PDF 物理页数。印刷页码应以逐页记录及人工核对为准。
- 待复核页可能包括低置信度、双栏、疑似表格或无字图片；识别分数不等于准确率。
- 图像统计是去重的嵌入位图数量，不是经过人工筛选的独立插图数量。
- 下方书目和质量备注均来自私有清单，脚本不自行确认其中的事实。

## 私有清单中的书目与质量记录

'''
    for source in catalog['sources']:
        text += f"### {source['source_id']} · {cell(source.get('title', source['source_id']))}\n\n"
        fields = [(label, source.get(key)) for key, label in BIBLIOGRAPHIC_FIELDS.items()
                  if source.get(key) is not None and source.get(key) != '']
        if fields:
            text += '| 字段 | 私有清单记录 |\n| --- | --- |\n'
            text += '\n'.join(f'| {label} | {cell(value)} |' for label, value in fields) + '\n\n'
        evidence = as_list(source.get('bibliographic_evidence'))
        if evidence:
            text += '书目证据记录：\n\n'
            for item in evidence:
                if isinstance(item, dict) and 'note' in item:
                    prefix = f"PDF 物理第 {display(item['pdf_page'])} 页：" if item.get('pdf_page') is not None else ''
                    text += '- ' + prefix + display(item['note']) + '\n'
                else:
                    text += '- ' + display(item) + '\n'
            text += '\n'
        notes = as_list(source.get('quality_notes'))
        if notes:
            text += '质量备注：\n\n' + '\n'.join('- ' + display(note) for note in notes) + '\n\n'
        if not fields and not evidence and not notes:
            text += '私有清单尚未填写书目证据或质量备注。\n\n'
    text += '''## 输出范围

本脚本只更新 site/data/catalog.local.json、本私有报告及 data/private/batches/ 下的批次 JSON。
这些文件包含真实来源的衍生资料，不应提交公共 Git，也不应打包进入公开站点。
公开 catalog.json、公开文档和远程文件不会由本脚本更新。
'''
    atomic_write(output_catalog, json.dumps(catalog, ensure_ascii=False, indent=2) + '\n')
    atomic_write(output_batch, json.dumps(batch, ensure_ascii=False, indent=2) + '\n')
    atomic_write(output_report, text)
    print(f'Updated private local report: {done}/{count} packages complete; batch={args.batch_id}.')


if __name__ == '__main__':
    main()
