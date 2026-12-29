"""Review usage accounting, including incomplete cache reporting and old checkpoints."""
def _prompt_cache_tokens(usage):
    """Read cache counters; missing cache details mean unknown, not zero hits."""
    def get(obj, name):
        return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)

    def count(value):
        return value if type(value) is int and value >= 0 else None

    total = count(get(usage, 'prompt_tokens'))
    hit = count(get(usage, 'prompt_cache_hit_tokens'))
    miss = count(get(usage, 'prompt_cache_miss_tokens'))
    if hit is None:
        hit = count(get(get(usage, 'prompt_tokens_details'), 'cached_tokens'))
    # Prefer explicit provider counters; derive the other side only when the
    # total is actually supplied and consistent with the reported counter.
    if total is not None:
        if hit is None and miss is not None and miss <= total:
            hit = total - miss
        if miss is None and hit is not None and hit <= total:
            miss = total - hit
    return hit, miss


USAGE_KEYS = ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens",
              "prompt_cache_miss_tokens", "prompt_cache_unknown_tokens")


def normalize_usage(value=None):
    value = value or {}
    result = {key: value.get(key) or 0 for key in USAGE_KEYS}
    # Old checkpoints did not record cache details; never treat them as all misses.
    if "prompt_cache_unknown_tokens" not in value:
        result["prompt_cache_unknown_tokens"] = max(
            0, result["prompt_tokens"] - result["prompt_cache_hit_tokens"] - result["prompt_cache_miss_tokens"])
    return result


def sum_usage(*values):
    result = normalize_usage()
    for value in values:
        for key, count in normalize_usage(value).items():
            result[key] += count
    return result


def response_usage(response):
    total = response.prompt_tokens
    hit, miss = _prompt_cache_tokens(response)
    # Inconsistent provider counters cannot support accurate billing attribution.
    if hit is None or miss is None or hit + miss != total:
        hit = miss = 0
    return normalize_usage({"prompt_tokens": total, "completion_tokens": response.completion_tokens,
                            "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": miss})
