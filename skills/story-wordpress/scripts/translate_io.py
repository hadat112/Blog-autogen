#!/usr/bin/env python3
"""Token-efficient extract/assemble helpers for story translation."""
import argparse
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup, Tag


def _extract_blocks(content, fmt):
    """Return (paragraphs, layout) from HTML or plain text."""
    if fmt != 'html':
        normalized = content.replace('\r\n', '\n').replace('\r', '\n')
        blocks = [b.strip() for b in re.split(r'\n[ \t]*\n', normalized) if b.strip()]
        return blocks, [{'type': 'block', 'tag': 'p'} for _ in blocks]

    soup = BeautifulSoup(content, 'html.parser')
    paragraphs = []
    layout = []
    for node in soup.contents:
        if isinstance(node, Tag):
            name = node.name.lower()
            if name == 'hr':
                layout.append({'type': 'hr'})
                continue
            inner = node.decode_contents().strip()
            if inner:
                layout.append({'type': 'block', 'tag': name})
                paragraphs.append(inner)
        else:
            text = str(node).strip()
            if text:
                layout.append({'type': 'block', 'tag': 'p'})
                paragraphs.append(text)
    return paragraphs, layout


def _build_media_fields(src, image_url_override='', image_path_override=''):
    img_path = image_path_override.strip() or str(src.get('image_path') or '').strip()
    img_url = image_url_override.strip() or str(src.get('image_url') or '').strip()
    if img_path:
        return {'image_path': img_path}
    return {'image_url': img_url}


def cmd_extract(source_path, output_path, manifest_path, chunk_size):
    if chunk_size < 0:
        raise ValueError('--chunk-size must be >= 0.')
    src = json.loads(Path(source_path).read_text(encoding='utf-8'))
    paragraphs, layout = _extract_blocks(src.get('content', ''), src.get('format', 'html'))
    compact = {'title': src.get('title', ''), 'paragraphs': paragraphs}
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(compact, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    mpath = Path(manifest_path) if manifest_path else out.with_suffix('.manifest.json')
    mpath.parent.mkdir(parents=True, exist_ok=True)
    source_words = sum(len(p.split()) for p in paragraphs)
    manifest = {'source_count': len(paragraphs), 'source_words': source_words, 'layout': layout}
    mpath.write_text(json.dumps(manifest, ensure_ascii=False) + '\n', encoding='utf-8')

    parts = []
    if chunk_size > 0 and len(paragraphs) > chunk_size:
        for i in range(0, len(paragraphs), chunk_size):
            idx = i // chunk_size + 1
            ppath = out.with_name(f'{out.stem}_part{idx}{out.suffix}')
            part_payload = {'paragraphs': paragraphs[i:i + chunk_size]}
            if idx == 1:
                part_payload = {'title': compact['title'], **part_payload}
            ppath.write_text(json.dumps(part_payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            parts.append(str(ppath))

    print(json.dumps({
        'ok': True,
        'output': str(out),
        'manifest': str(mpath),
        'paragraph_count': len(paragraphs),
        'source_words': source_words,
        'parts': parts,
    }, ensure_ascii=False))


def cmd_assemble(inputs, source_path, manifest_path, language, output_path, image_url='', image_path=''):
    lang = language.strip()
    if not lang:
        raise ValueError('Missing target language.')
    src = json.loads(Path(source_path).read_text(encoding='utf-8'))
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    expected = manifest['source_count']
    layout = manifest['layout']
    fmt = src.get('format') or 'html'
    media = _build_media_fields(src, image_url_override=image_url, image_path_override=image_path)

    title = ''
    paragraphs = []
    for path in inputs:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        if not title and isinstance(data.get('title'), str):
            title = data['title'].strip()
        if isinstance(data.get('paragraphs'), list):
            for p in data['paragraphs']:
                if not isinstance(p, str) or not p.strip():
                    raise ValueError('Each translated paragraph must be a non-empty string.')
                paragraphs.append(p.strip())
        elif isinstance(data.get('content'), str) and len(inputs) == 1:
            if not title:
                raise ValueError('Missing translated title.')
            raw_content = data['content'].strip()
            if not raw_content:
                raise ValueError('Translated content must not be empty.')
            out_data = {
                'title': title,
                'content': raw_content,
                'format': fmt,
                **media,
                'source_url': str(src.get('source_url') or ''),
                'review': {'complete': False, 'language': lang},
            }
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(out_data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(json.dumps({'ok': True, 'output': str(out), 'mode': 'raw_content'}, ensure_ascii=False))
            return

    if not title:
        raise ValueError('Missing translated title.')
    if len(paragraphs) != expected:
        raise ValueError(f'Paragraph count mismatch: got {len(paragraphs)}, expected {expected}.')

    if fmt == 'html':
        lines = []
        p_idx = 0
        for item in layout:
            if item['type'] == 'hr':
                lines.append('<hr/>')
            else:
                tag = item.get('tag', 'p')
                lines.append(f'<{tag}>{paragraphs[p_idx]}</{tag}>')
                p_idx += 1
        content = '\n'.join(lines)
    else:
        content = '\n\n'.join(paragraphs)

    out_data = {
        'title': title,
        'content': content,
        'format': fmt,
        **media,
        'source_url': str(src.get('source_url') or ''),
        'review': {'complete': False, 'language': lang},
    }
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(out_data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    output_words = sum(len(p.split()) for p in paragraphs)
    source_words = int(manifest.get('source_words') or 0)
    print(json.dumps({
        'ok': True,
        'output': str(out),
        'paragraph_count': len(paragraphs),
        'output_words': output_words,
        'word_ratio': round(output_words / source_words, 2) if source_words else None,
    }, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)

    ex = sub.add_parser('extract')
    ex.add_argument('source')
    ex.add_argument('--output', required=True)
    ex.add_argument('--manifest')
    ex.add_argument('--chunk-size', type=int, default=0)

    asm = sub.add_parser('assemble')
    asm.add_argument('inputs', nargs='+')
    asm.add_argument('--source', required=True)
    asm.add_argument('--manifest', required=True)
    asm.add_argument('--language', required=True)
    asm.add_argument('--output', required=True)
    asm.add_argument('--image-url', default='')
    asm.add_argument('--image-path', default='')

    args = p.parse_args(argv)
    try:
        if args.cmd == 'extract':
            cmd_extract(args.source, args.output, args.manifest, args.chunk_size)
        else:
            cmd_assemble(
                args.inputs, args.source, args.manifest, args.language, args.output,
                image_url=args.image_url, image_path=args.image_path,
            )
        return 0
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
