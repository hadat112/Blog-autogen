"""Validate model results before changing a saved draft."""


def opening_view(draft):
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
    return {**draft, "title": result["title"].strip(), "caption": hook,
            "story": hook + draft["story"][len(old_hook):]}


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
