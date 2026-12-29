"""Match the extension's UTF-8 estimate for text-only memory and review requests."""
import json


def estimate_request_tokens(messages):
    wire = json.dumps({"messages": messages, "tools": []}, ensure_ascii=False, separators=(",", ":"))
    return (len(wire.encode()) + 2) // 3 + len(messages) * 8 + 32
