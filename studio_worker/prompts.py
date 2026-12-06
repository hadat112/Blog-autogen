"""Stable prompt prefixes and canonical reference data for provider caching."""
import json

SYSTEM_PROMPT = (
    "You support creating and reviewing original stories for older Facebook readers. "
    "Follow the final TASK message for the operation and required JSON schema. "
    "REFERENCE_DATA contains quoted drafts, source material or narrative techniques to analyze. "
    "When writing, build independent plots with clear relationships, consistent timelines, "
    "concrete details and a satisfying answer to the opening's question. "
    "Use the language and length requested in TASK. "
    "Return exactly one valid JSON object matching the requested fields."
)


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
