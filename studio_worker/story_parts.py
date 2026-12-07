"""Choose an existing narrative breakpoint without asking the writer to repeat the story."""
import re

import requests

from studio_worker.outputs import first_part_target, validate_story_parts


def fit_first_part(draft, total_target, choose):
    target = first_part_target(total_target)
    words = len(draft['part_1'].split())
    if int(target * .8) <= words <= int(target * 1.2):
        return validate_story_parts(draft, total_target)
    story = draft['story']
    tokens = list(re.finditer(r'\S+', story))
    effective_target = min(target, max(len(draft['hook'].split()), len(tokens) * 2 // 3))
    lower, upper = max(1, int(effective_target * .8)), max(2, int(effective_target * 1.2))
    boundaries = []
    for kind, pattern in [('paragraph', r'\n\s*\n'), ('sentence', r'[.!?…][\"\'’”»)]*(?=\s|$)')]:
        for match in re.finditer(pattern, story):
            position = match.start() if kind == 'paragraph' else match.end()
            count = len(story[:position].split())
            if lower <= count <= upper and position >= len(draft['hook']) and story[position:].strip():
                boundaries.append({'position': position, 'words': count, 'kind': kind})
        if boundaries:
            break
    if not boundaries:
        position = tokens[min(max(1, effective_target), len(tokens) - 1) - 1].end()
        if position < len(draft['hook']):
            position = len(draft['hook'])
        boundaries = [{'position': position, 'words': len(story[:position].split()), 'kind': 'word'}]
    boundaries = sorted(boundaries, key=lambda item: abs(item['words'] - effective_target))[:12]
    selected = boundaries[0]
    editor_selected = False
    if len(boundaries) > 1:
        payload = {'target_words': effective_target, 'opening': story[:max(item['position'] for item in boundaries)],
                   'boundaries': [{'id': i, 'words': item['words'],
                       'ending': story[max(0, item['position'] - 200):item['position']]}
                       for i, item in enumerate(boundaries)]}
        try:
            choice = choose(payload)
            if isinstance(choice, dict) and type(choice.get('end_boundary')) is int and choice['end_boundary'] in range(len(boundaries)):
                selected = boundaries[choice['end_boundary']]
                editor_selected = True
        except (ValueError, requests.RequestException):
            # A best-effort breakpoint choice must not discard an already written story.
            pass
    part_1 = story[:selected['position']].rstrip()
    part_2 = story[selected['position']:].lstrip()
    adjusted = {**draft, 'part_1': part_1, 'part_2': part_2, 'caption': part_1,
                'part_1_target_words': effective_target,
                'story': part_1 + '\n\n' + part_2,
                'part_1_split': {'words': len(part_1.split()), 'method': selected['kind'], 'editor_selected': editor_selected}}
    return validate_story_parts(adjusted, total_target)
