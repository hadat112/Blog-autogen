"""Canonical source components shared by editing, translation and publication."""
import hashlib
import json
import re


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def components(content):
    story = content['story']
    hook = content.get('hook') or story.split('\n\n')[0]
    part_1 = content.get('part_1') or content.get('caption') or hook
    if not story.startswith(part_1) or not part_1.startswith(hook):
        raise ValueError('The saved source has inconsistent story components')
    part_2 = content.get('part_2') or story[len(part_1):].lstrip('\n')
    return {'title': content['title'], 'hook': hook,
            'part_1_body': part_1[len(hook):], 'part_2': part_2}


def assemble(value):
    part_1 = value['hook'] + value['part_1_body']
    part_2 = value['part_2']
    return {**value, 'part_1': part_1, 'caption': part_1,
            'story': part_1 + ('\n\n' + part_2 if part_2 else '')}


def replace_hook(content, hook):
    source = components(content)
    return {**content, **assemble({**source, 'hook': hook.strip()})}


def paragraphs(text):
    return [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]


def language_key(value):
    value = value.strip().casefold()
    return {'bulgaria': 'bulgarian', 'hungary': 'hungarian', 'english (us)': 'english',
            'en': 'english', 'ro': 'romanian'}.get(value, value)
