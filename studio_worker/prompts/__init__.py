"""Prompt loader, stable prefixes, and canonical reference data for provider caching."""
from functools import lru_cache
import json
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=None)
def _read_prompt(name: str) -> str:
    path = PROMPTS_DIR / f"{name}.md"
    return path.read_text(encoding="utf-8").strip()


def load_prompt(name: str, **replacements: str) -> str:
    """Load a markdown prompt by stem name, optionally substituting {{KEY}} placeholders."""
    text = _read_prompt(name)
    for key, value in replacements.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def compose_prompts(*parts: str) -> str:
    """Combine non-empty prompt fragments with blank-line separation."""
    return "\n\n".join(part.strip() for part in parts if part and part.strip())


SYSTEM_PROMPT = load_prompt("system")
OPENING_REVIEW_PROMPT = load_prompt("opening_review")
HOOK_REVIEW_PROMPT = load_prompt("hook_review")
HOOK_WRITING_RULES = load_prompt("hook_rules")
HOOK_CANDIDATE_RULES = load_prompt("hook_candidates")
STORY_LOCALE_RULES = load_prompt("story_locale")
TITLE_GUIDANCE = load_prompt("title_guidance")


def build_opening_review(title, hook, language):
    """A fresh reviewer context with an explicit input allowlist on every check."""
    return [{"role": "system", "content": OPENING_REVIEW_PROMPT},
            {"role": "user", "content": json.dumps(
                {"title": title, "hook": hook, "language": language},
                ensure_ascii=False, sort_keys=True, separators=(",", ":"))}]


def build_messages(instruction, payload):
    reference = {}
    task_input = dict(payload)
    for key in ("draft", "previous_draft", "techniques", "source", "sources"):
        value = task_input.pop(key, None)
        if value is None:
            continue
        if key in {"draft", "previous_draft"} and isinstance(value, dict):
            metadata = {field: item for field, item in value.items() if field not in {"title", "story", "caption"}}
            if metadata:
                task_input[key + "_metadata"] = metadata
            value = {field: value[field] for field in ("title", "story", "caption") if field in value}
        if key == "techniques":
            value = [{field: item[field] for field in ("technique", "question", "payoff") if field in item}
                     for item in value]
        reference[key] = value
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if reference:
        messages.append({"role": "user", "content": "REFERENCE_DATA\n" + json.dumps(
            reference, ensure_ascii=False, sort_keys=True, separators=(",", ":"))})
    messages.append({"role": "user", "content": "TASK\n" + json.dumps(
        {"instruction": instruction, "input": task_input},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"))})
    return messages


def build_hook_review(hook):
    return [{"role": "system", "content": HOOK_REVIEW_PROMPT},
            {"role": "user", "content": json.dumps({"hook": hook, "language": "English"}, ensure_ascii=False)}]
