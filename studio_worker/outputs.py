"""Validate model results before changing a saved draft."""


def opening_view(draft):
    explicit_hook = draft.get('hook')
    if isinstance(explicit_hook, str) and explicit_hook.strip() and draft['story'].startswith(explicit_hook):
        return {'title': draft['title'], 'hook': explicit_hook}
    hook = draft.get("caption")
    if not isinstance(hook, str) or not hook.strip() or not draft["story"].startswith(hook):
        hook = draft["story"].split("\n\n")[0]
    return {"title": draft["title"], "hook": hook}


def validate_opening_qa(value):
    if not isinstance(value, dict) or value.get("status") not in {"pass", "issues"}:
        raise ValueError("Invalid opening QA status")
    issues = value.get("issues")
    if not isinstance(issues, list) or len(issues) > 3:
        raise ValueError("Opening QA requires at most three issues")
    if (value["status"] == "pass") != (len(issues) == 0):
        raise ValueError("Opening QA status contradicts its issues")
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("field") not in {"title", "hook"}:
            raise ValueError("Opening QA can only assess title and hook")
        if not all(isinstance(issue.get(key), str) and issue[key].strip()
                   for key in ("code", "quote", "reason", "fix")):
            raise ValueError("Opening QA issue requires evidence and repair guidance")
    return value


def apply_opening_repair(draft, result):
    if not isinstance(result, dict) or any(
        not isinstance(result.get(key), str) or not result[key].strip() for key in ("title", "hook")
    ):
        raise ValueError("Opening repair requires nonempty title and hook")
    old_hook = opening_view(draft)["hook"]
    hook = result["hook"].strip()
    # Slice the exact prefix once; never search/replace occurrences in the body.
    updated = {**draft, "title": result["title"].strip(), "caption": hook,
               "story": hook + draft["story"][len(old_hook):]}
    if 'part_1' in draft:
        if not draft['part_1'].startswith(old_hook):
            raise ValueError('The saved hook must start Part 1')
        updated['hook'] = hook
        updated['part_1'] = hook + draft['part_1'][len(old_hook):]
        updated['caption'] = updated['part_1']
    return updated


def first_part_target(total_words):
    return max(1, min(1000, int(total_words) * 2 // 3))


def validate_story_parts(draft, target_words, check_length=True):
    part_1, part_2 = draft.get('part_1'), draft.get('part_2')
    if not all(isinstance(part, str) and part.strip() for part in (part_1, part_2)):
        raise ValueError('The story requires nonempty Part 1 and Part 2')
    if draft['story'] != part_1 + '\n\n' + part_2 or draft.get('caption') != part_1:
        raise ValueError('Part 1 must be the exact caption and prefix of the complete story')
    hook = draft.get('hook')
    if not isinstance(hook, str) or not hook.strip() or not part_1.startswith(hook):
        raise ValueError('Part 1 must begin with the selected hook')
    target = first_part_target(target_words)
    if 'part_1_target_words' in draft:
        effective = draft['part_1_target_words']
        if type(effective) is not int or not 1 <= effective <= target:
            raise ValueError('Invalid first-installment target')
        target = effective
    if check_length and not max(1, int(target * .8)) <= len(part_1.split()) <= max(2, int(target * 1.2)):
        raise ValueError(f'Part 1 has {len(part_1.split())} words; expected approximately {target}')
    return draft


def compose_story_parts(outline, result, target_words, check_length=True):
    if not isinstance(result, dict) or not all(
        isinstance(result.get(field), str) and result[field].strip() for field in ('title', 'part_1', 'part_2')
    ):
        raise ValueError('Writer must return title, part_1 and part_2')
    hook = outline['hooks'][outline['selected_hook']]
    part_1, part_2 = result['part_1'].strip(), result['part_2'].strip()
    if not part_1.startswith(hook):
        part_1 = hook + '\n\n' + part_1
    draft = {'title': result['title'].strip(), 'hook': hook, 'part_1': part_1, 'part_2': part_2,
             'story': part_1 + '\n\n' + part_2, 'caption': part_1}
    return validate_story_parts(draft, target_words, check_length=check_length)


def validate_outline(value):
    hooks = value.get("hooks")
    selected = value.get("selected_hook")
    if not value.get("outline") or not isinstance(hooks, list) or len(hooks) != 3:
        raise ValueError("Outline requires exactly three hooks")
    if any(not isinstance(h, str) or not h.strip() for h in hooks):
        raise ValueError("Hooks must be nonempty text")
    if type(selected) is not int or selected not in range(3):
        raise ValueError("Selected hook must be between zero and two")
    return value


def validate_draft(value):
    for field in ("title", "story"):
        if not isinstance(value.get(field), str) or not value[field].strip():
            raise ValueError("Draft requires title and story")
    caption = value.get("caption", "")
    if not isinstance(caption, str):
        raise ValueError("Caption must be text")
    if not caption or not value["story"].startswith(caption):
        value = {**value, "caption": value["story"].split("\n\n")[0]}
    return value


def validate_qa(value):
    if value.get("status") not in {"pass", "issues"} or not isinstance(value.get("issues"), list):
        raise ValueError("Invalid QA result")
    if len(value["issues"]) > 3 or type(value.get("rebuild")) is not bool:
        raise ValueError("QA result exceeds allowed issues or lacks rebuild decision")
    for issue in value["issues"]:
        if not all(isinstance(issue.get(key), str) for key in ("code", "quote", "reason", "fix")):
            raise ValueError("QA issue lacks location and repair guidance")
    if value["status"] == "pass" and value["issues"]:
        raise ValueError("Passing QA cannot contain issues")
    return value


def validate_technique(value, valid_source_ids):
    if not isinstance(value, dict):
        raise ValueError("Technique must be an object")
    for key in ("id", "group", "technique", "question", "payoff"):
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError("Technique fields must be nonempty text")
    sources = value.get("source_ids")
    if not isinstance(sources, list) or not sources:
        raise ValueError("Technique must reference source stories")
    if any(not isinstance(source, str) or source not in valid_source_ids for source in sources):
        raise ValueError("Technique has invalid source references")
    return value


def compose_draft(outline, result):
    hook = outline["hooks"][outline["selected_hook"]]
    continuation = result.get("continuation", result.get("story"))
    if not isinstance(continuation, str) or not continuation.strip():
        raise ValueError("Writer must return a complete continuation")
    story = continuation if continuation.startswith(hook) else hook + "\n\n" + continuation
    return validate_draft({"title": result.get("title"), "story": story, "caption": hook})
