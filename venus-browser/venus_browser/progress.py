"""Render redacted agent events on stderr without changing the answer on stdout."""
import json
import re
import sys

from .redaction import redact_sensitive
from .runtime_state import Event


def _arguments(call: dict) -> str:
    if call["name"] == "type":
        return "[input hidden]"
    try:
        args = json.loads(call["arguments"])
    except (ValueError, TypeError):
        return "[invalid arguments]"
    return json.dumps(redact_sensitive(args), ensure_ascii=False)


def print_progress(event: Event) -> None:
    data = event.payload
    elapsed = f"{data.get('duration_seconds', 0):.3f}s"
    if event.event_type == "browser.started":
        lines = [f"Startup and navigation  {elapsed}"]
    elif event.event_type == "observation.captured":
        lines = [f"\n[Step {event.step}]  Browser {elapsed}"]
    elif event.event_type == "context.compiled":
        lines = [f"  Context {elapsed}  Requesting model…"]
    elif event.event_type == "model.response":
        lines = [f"  Model request {elapsed}"]
        content = data.get("content", "")
        if content:
            lines.append(content)
        calls = data.get("tool_calls", [])
        for i, call in enumerate(calls):
            auto = i == len(calls) - 1 and data.get("runtime_default_observation")
            label = "Auto" if auto else "Call"
            lines.append(f"  {label}  {call['name']} {_arguments(call)}")
    elif event.event_type in {"action.completed", "action.failed"}:
        status = "OK" if data["ok"] else "Error"
        detail = data.get("error") or data.get("output")
        if data.get("task_status"):
            # The final answer or question already appears in the tool call.
            detail = ""
        elif not detail:
            parts = data.get("tool_message_content") or data["execution_result"].get("value") or []
            detail = "\n".join(str(part.get("text") or json.dumps(part, ensure_ascii=False)) for part in parts)
        if len(detail) > 800:
            detail = detail[:800] + "… [truncated]"
        lines = [f"  {status}  {data['action_kind']} ({elapsed}) {detail}".rstrip()]
    else:
        return
    # Page text and tool arguments can contain terminal control sequences.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", "\n".join(lines))
    print(text, file=sys.stderr, flush=True)
