"""Conservative request sizing; estimates, not provider tokenizer counts."""
from __future__ import annotations
import hashlib
import base64
import io
import json
import math
import os
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _text_tokenizer():
    """Load the local Qwen3.8 tokenizer once per worker; never fetch remotely."""
    path = Path(os.environ.get(
        "BROWSER_VENUS_QWEN38_TOKENIZER",
        str(Path(__file__).resolve().parent / "assets/qwen38/tokenizer.json"),
    )).expanduser()
    if path.is_dir():
        path = path / "tokenizer.json"
    try:
        from tokenizers import Tokenizer
        tokenizer = Tokenizer.from_file(str(path))
    except Exception as exc:
        raise RuntimeError(
            f"Cannot load Qwen3.8 context tokenizer at {path}. "
            "Install tokenizers and provide the local tokenizer.json via "
            "BROWSER_VENUS_QWEN38_TOKENIZER."
        ) from exc
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


def compaction_threshold(window, ratio, output, headroom):
    if window is None:
        return None
    if type(window) is not int or window <= 0:
        raise ValueError("context_window must be a positive integer or null")
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not 0 < ratio <= 1:
        raise ValueError("context_threshold_ratio must be in (0, 1]")
    if type(output) is not int or output <= 0:
        raise ValueError("context output budget must be a positive integer")
    if type(headroom) is not int or headroom < 0:
        raise ValueError("context_headroom_tokens must be a non-negative integer")
    threshold = math.floor(min(window * ratio, window - output - headroom))
    if threshold <= 0:
        raise ValueError("context_window must exceed output budget plus headroom")
    return threshold


def estimate_request_tokens(messages, tools=None):
    # Count serialized structure and schema overhead; never count base64 as text.
    # Tokenize JSON text with Qwen3.8; image patches and chat framing remain estimates.
    images = 0
    def sanitize(value):
        nonlocal images
        if isinstance(value, dict):
            if value.get('type') == 'image_url':
                url = value.get('image_url', {})
                url = url.get('url', '') if isinstance(url, dict) else str(url)
                cost = 16384  # Unknown remote image: reserve the configured large-image scale.
                if url.startswith('data:image/'):
                    try:
                        from PIL import Image
                        with Image.open(io.BytesIO(base64.b64decode(url.split(',', 1)[1]))) as image:
                            cost = math.ceil(image.width / 28) * math.ceil(image.height / 28) + 32
                    except (ValueError, OSError, ImportError):
                        pass
                images += cost
                return {'type': 'image_url', 'image_url': '<image>'}
            return {k: sanitize(v) for k, v in value.items()}
        if isinstance(value, list):
            return [sanitize(v) for v in value]
        return value
    wire = sanitize({'messages': messages, 'tools': tools or []})
    text = json.dumps(wire, ensure_ascii=False, separators=(',', ':'))
    text_tokens = len(_text_tokenizer().encode(text, add_special_tokens=False).ids)
    return text_tokens + images + len(messages) * 8 + 32


def usage_scale(event_store, run_id, before_step):
    """Use the latest matching request/usage pair, never reduce the base estimate."""
    estimates = {}
    scale = 1.0
    for event in event_store.events:
        if event.run_id != run_id or event.step >= before_step:
            continue
        if event.event_type == 'context.compiled':
            estimates[event.step] = event.payload.get('context_unscaled_tokens')
        elif event.event_type == 'model.response':
            measured = event.payload.get('prompt_tokens')
            estimate = estimates.get(event.step)
            if isinstance(measured, (int, float)) and isinstance(estimate, (int, float)) and estimate > 0:
                scale = max(scale, measured / estimate)
    return scale


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _epoch(compiled, state):
    return [compiled.manifest.get("last_compacted_step", 0),
            compiled.manifest.get("summary_compacted_through_step", 0)]


def record_context_usage(compiled, *, state, response, tools=None):
    """Anchor the next estimate to the accepted actor response, not cumulative usage."""
    prompt = response.prompt_tokens or 0
    if prompt <= 0:
        state.context_usage_anchor = {}
        return
    state.context_usage_anchor = {
        "step": state.step,
        "prompt_tokens": prompt,
        "completion_tokens": response.completion_tokens or 0,
        "raw_input_tokens": estimate_request_tokens(compiled.messages, tools),
        # The previous live state now remains in the prefix, including when
        # attached to the last tool response. Count it only once.
        "history_hashes": [_fingerprint(m) for m in compiled.messages],
        "tools_hash": _fingerprint(tools or []),
        "epoch": _epoch(compiled, state),
    }


def estimate_context_input(compiled, *, state, tools=None):
    anchor = getattr(state, "context_usage_anchor", {})
    raw = estimate_request_tokens(compiled.messages, tools)
    hashes = anchor.get("history_hashes", [])
    history_unchanged = (
        len(compiled.messages) >= len(hashes)
        and all(_fingerprint(m) == h for m, h in zip(compiled.messages, hashes))
    )
    incremental = (
        anchor.get("prompt_tokens", 0) > 0
        and anchor.get("step") == state.step - 1
        and anchor.get("epoch") == _epoch(compiled, state)
        and anchor.get("tools_hash") == _fingerprint(tools or [])
        and history_unchanged
    )
    if incremental:
        added = list(compiled.messages[len(hashes):])
        # The previous output is already covered by completion_tokens. Include
        # all new tool results, images, and observations, even identical results.
        assistant_index = next((i for i, m in enumerate(added)
                                if m.get("role") == "assistant"), None)
        if assistant_index is not None:
            added.pop(assistant_index)
        delta = estimate_request_tokens(added) - estimate_request_tokens([])
        estimated = anchor["prompt_tokens"] + anchor["completion_tokens"] + delta
        method = "previous_usage_plus_delta"
    else:
        # Compression/rewrite invalidates addition. Calibrate the rebuilt input
        # against the last measured request, rather than returning to the uncalibrated estimate.
        scale = (anchor["prompt_tokens"] / anchor["raw_input_tokens"]
                 if anchor.get("raw_input_tokens", 0) > 0 else 1.0)
        estimated = math.ceil(raw * scale)
        delta = None
        method = "usage_calibrated_reset" if anchor else "initial_local_estimate"
    compiled.manifest.update(
        context_estimation_method=method,
        context_text_tokenizer="qwen3.8",
        context_previous_prompt_tokens=anchor.get("prompt_tokens", 0),
        context_previous_completion_tokens=anchor.get("completion_tokens", 0),
        context_new_content_estimated_tokens=delta,
        context_raw_estimated_input_tokens=raw,
        context_usage_scale=(anchor["prompt_tokens"] / anchor["raw_input_tokens"]
                             if anchor.get("raw_input_tokens", 0) > 0 else 1.0),
    )
    return estimated


