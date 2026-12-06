"""Normalize the cache counters returned by DeepSeek and OpenAI-compatible APIs."""


def prompt_cache_usage(usage):
    unknown = {"reported": False, "hit_tokens": 0, "miss_tokens": 0}
    if not isinstance(usage, dict):
        return unknown
    details = usage.get("prompt_tokens_details") or {}
    hit = usage.get("prompt_cache_hit_tokens")
    if hit is None and isinstance(details, dict):
        hit = details.get("cached_tokens")
    if hit is None:
        hit = usage.get("cached_tokens")
    if type(hit) is not int or hit < 0:
        return unknown
    miss = usage.get("prompt_cache_miss_tokens")
    if type(miss) is not int or miss < 0:
        total = usage.get("prompt_tokens")
        if type(total) is not int or total < hit:
            return unknown
        miss = total - hit
    return {"reported": True, "hit_tokens": hit, "miss_tokens": miss}
