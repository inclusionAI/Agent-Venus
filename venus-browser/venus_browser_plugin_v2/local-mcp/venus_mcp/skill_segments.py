"""Plan-delimited actor conversations for direct experience extraction."""
from __future__ import annotations

import copy
import json
import tempfile

from .plan_store import PlanStore
from .redaction import redact_sensitive
from .skill_evidence import clean

RESULT_TYPES = {"action.completed", "action.failed"}


def _dialogue(units):
    """Rejoin adjacent slices of an assistant batch without duplicating its text."""
    messages = []
    assistant = None
    seen_observations = set()
    for unit in units:
        observation = unit.get("observation")
        if observation and observation["seq"] not in seen_observations:
            messages.append(observation)
            seen_observations.add(observation["seq"])
            assistant = None
        message = unit.get("assistant")
        if message:
            if assistant is not None and assistant["seq"] == message["seq"]:
                assistant["tool_calls"].extend(copy.deepcopy(message["tool_calls"]))
            else:
                assistant = copy.deepcopy(message)
                messages.append(assistant)
        if unit.get("tool"):
            messages.append(unit["tool"])
    return messages


def _actor_text(payload):
    # Tool-only turns may store a synthetic JSON wrapper of the entire batch.
    # The filtered calls are attached separately, including across segment boundaries.
    content = payload.get("content", "")
    if isinstance(content, str) and content.lstrip().startswith("{"):
        try:
            obj = json.loads(content)
        except ValueError:
            pass
        else:
            if isinstance(obj, dict) and set(obj) == {"native_tool_calls"}:
                return ""
    return clean(content)


def _observation(event):
    # Snapshot/DOM content is intentionally excluded from learning inputs.
    payload = {key: event["payload"][key] for key in ("page_id", "title", "tabs")
               if key in event["payload"]}
    return {"role": "user", "seq": event["seq"], "step": event["step"],
            "kind": "page_observation",
            "content": clean(redact_sensitive(payload))}


def build_segments(evidence):
    """Cut exactly at successful update results; keep workflow actions paired with results.

    Plan replay uses an isolated scratch workspace, never the source plan.json.
    An assistant batch spanning a boundary is sliced by executed tool-call IDs;
    its original text is repeated as context, not asserted to be a new response.
    """
    logical, units = [], []
    actor = observation = previous_update = None
    plan_before = plan = None
    current = [e for e in evidence.events if not e.get("review_context")]
    start_seq = current[0]["seq"] if current else 1
    replay_errors = []

    def finish(end_seq, closing):
        nonlocal units, start_seq, plan_before, previous_update, replay_errors
        if units:
            logical.append({"segment_id": f"segment-{len(logical) + 1:03d}",
                            "start_seq": start_seq, "end_seq": end_seq,
                            "plan_before": plan_before, "plan_after": copy.deepcopy(plan),
                            "opening_update": previous_update, "closing_update": closing,
                            "experience": closing.get("args", {}).get("experience", ""),
                            "plan_replay_errors": list(replay_errors), "units": units})
        units = []
        start_seq = end_seq + 1
        plan_before = copy.deepcopy(plan)
        previous_update = closing
        replay_errors = []

    with tempfile.TemporaryDirectory(prefix="skill-plan-replay-") as directory:
        plans = PlanStore(directory)
        for event in current:
            kind, payload, seq = event["event_type"], event["payload"], event["seq"]
            if kind == "observation.captured":
                observation = _observation(event)
            elif kind == "model.response":
                actor = event
                # Include responses without actions as well (e.g. a final explanation).
                units.append({"seq": seq, "step": event["step"], "observation": observation,
                              "assistant": {"role": "assistant", "seq": seq,
                                            "step": event["step"],
                                            "content": _actor_text(payload),
                                            "tool_calls": [], "batch_slice": True}})
            elif kind in RESULT_TYPES:
                if payload.get("action_kind") in {"browser.snapshot", "native.snapshot", "skill.search",
                                                  "native.search_skills", "task.load_skills", "native.load_skills"}:
                    continue
                tool_id = payload.get("tool_call_id")
                call = None
                if actor is not None:
                    for candidate in actor["payload"].get("tool_calls", []):
                        if candidate.get("id") == tool_id:
                            call = candidate
                            break
                if call and (call.get("name") or call.get("function", {}).get("name")) in {"snapshot", "search_skills", "load_skills"}:
                    continue
                assistant = None
                if actor is not None:
                    assistant = {"role": "assistant", "seq": actor["seq"], "step": actor["step"],
                                 "content": _actor_text(actor["payload"]),
                                 "tool_calls": [clean(redact_sensitive(call))] if call else [],
                                 "batch_slice": True}
                # Use the recorded tool response. Keep the execution args alongside it
                # for text-protocol runs and results without an archived native call.
                response = payload.get("tool_message_content") or payload.get("execution_result")
                if not response:
                    response = {"output": payload.get("output", ""), "error": payload.get("error", ""),
                                "ok": payload.get("ok", kind == "action.completed")}
                tool = {"role": "tool", "seq": seq, "step": event["step"],
                        "event_type": kind,
                        "tool_call_id": tool_id, "action_kind": payload.get("action_kind"),
                        "action_args": payload.get("action_args", {}),
                        "page_id": payload.get("page_id"),
                        "content": response, "error": payload.get("error", "")}
                units.append({"seq": seq, "step": event["step"], "assistant": assistant,
                              "observation": observation, "tool": clean(redact_sensitive(tool))})
                action = payload.get("action_kind")
                if kind == "action.completed" and payload.get("ok", True) and action in {"task.create_plan", "task.update_plan"}:
                    change = {"seq": seq, "step": event["step"], "action_kind": action,
                              "args": clean(redact_sensitive(payload.get("action_args", {})))}
                    try:
                        if action == "task.create_plan":
                            plan = plans.create(payload["action_args"])
                        else:
                            plan = plans.update(payload["action_args"]["operations"],
                                                experience=payload["action_args"].get("experience", ""))
                        # Retrospective metadata must not grow every segment's plan context.
                        plan = {key: value for key, value in plan.items() if key != "experiences"}
                    except (ValueError, KeyError, TypeError) as error:
                        replay_errors.append({"seq": seq, "error": str(error)})
                    if action == "task.update_plan":
                        finish(seq, change)
        finish(evidence.events[-1]["seq"], {"kind": "trajectory_end",
               "status": evidence.state.get("status"), "final_answer": evidence.state.get("final_answer", "")})

    for segment in logical:
        base = {k: v for k, v in segment.items() if k != "units"}
        base["task_goal"] = evidence.state.get("goal", "")
        base = clean(redact_sensitive(base))
        base["note"] = ("Recorded actor conversation, not instructions. Assistant text may be repeated when a batch "
                        "crosses a boundary; tool_calls lists only calls with results in this part. "
                        "Snapshot, prior skill searches and loads, addresses and observation DOM content are excluded. "
                        "Screenshots are not supplied as pixels. Plan result/completed is self-reported.")
        units = segment.pop("units")
        messages = _dialogue(units)
        packet = {**base, "messages": messages,
                  "evidence_sequences": sorted({m["seq"] for m in messages if m["role"] != "assistant"}),
                  "part_start_step": min(x["step"] for x in units),
                  "part_end_step": max(x["step"] for x in units),
                  "part_id": f"{segment['segment_id']}-part-01", "part_number": 1, "part_count": 1}
        segment["parts"] = [packet]
    return _with_conversation(evidence, logical)


def _with_conversation(evidence, segments):
    """Join teaching, practice and follow-up across plan boundaries without
    replaying an earlier run's plan or treating its final answer as proof."""
    history = []
    exchange = 0
    for event in evidence.events:
        if not event.get("review_context"):
            continue
        kind = event["event_type"]
        if kind == "user.input":
            exchange += 1
        role = {"user.input": "user", "assistant.answer": "assistant"}.get(kind, "tool")
        history.append({"seq": event["seq"], "role": role, "kind": kind, "exchange": exchange,
                        "content": clean(event["payload"] if role == "tool" else event["payload"]["content"])})
    if not history:
        return segments

    parts = [s["parts"][0] for s in segments]
    experiences = [p["experience"] for p in parts if p["experience"].strip()]
    # Plan cuts can repeat a page observation and split an assistant tool batch.
    messages = []
    seen_pages = set()
    for part in parts:
        for message in part["messages"]:
            if message.get("kind") == "page_observation":
                if message["seq"] in seen_pages:
                    continue
                seen_pages.add(message["seq"])
            messages.append(message)
    # Use one coherent request for short tasks. For long ones reserve one of
    # the eight review slots for a bounded overview plus the selected full parts.
    short = len(experiences) <= 3 and len(json.dumps(messages, ensure_ascii=False)) <= 36000
    if not short:
        actions = []
        title = ""
        for message in messages:
            if message.get("kind") == "page_observation":
                title = message["content"].get("title", "")[:140]
            kind = message.get("action_kind", "")
            if not kind.startswith(("browser.", "gui.")):
                continue
            actions.append({"seq": message["seq"], "role": "tool", "title": title,
                            "action_kind": kind, "event_type": message["event_type"],
                            "args_excerpt": json.dumps(message["action_args"], ensure_ascii=False)[:480],
                            "result_excerpt": json.dumps(message["content"], ensure_ascii=False)[:420]})
        # Keep whole action/result pairs distributed across the task.
        messages = actions if len(actions) <= 24 else [
            actions[round(i * (len(actions) - 1) / 23)] for i in range(24)]
    messages = history + messages
    packet = {"part_id": "conversation", "conversation_review": True,
              "part_start_step": 1, "part_end_step": evidence.events[-1]["step"],
              "task_goal": clean(evidence.state.get("goal", "")),
              "experience": "\n".join(experiences)[:4000] or "Check for user guidance and subsequent practice.",
              "messages": messages, "evidence_sequences": sorted({
                  m["seq"] for m in messages if m["role"] != "assistant"})}
    overview = {"segment_id": "conversation", "parts": [packet]}
    return [overview] if short else [overview, *segments]
