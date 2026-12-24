"""Context compilation for the unified GUI/Code/CLI browser agent."""

from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import math
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .plan_store import PlanStore
from .redaction import redact_sensitive, redact_text
from .runtime_state import Event, EventStore, TaskState
from .url_cleaner import clean_url
from .context_budget import compaction_threshold, estimate_request_tokens, estimate_context_input
from .midtrain_messages import prepare_midtrain_messages


LEGACY_TASK_PREFIX = "【deepseek-v4.1-flash-1017】"
MAX_ACTION_RESULT_CHARS = 5_000
LIMITED_ACTION_KINDS = frozenset({"browser.code", "cli.command"})
OBSERVATION_ACTION_KINDS = frozenset({
    "browser.snapshot", "browser.find_pattern", "browser.screenshot",
})


def _limit_action_feedback(
    content: list[dict[str, Any]], *, action_kind: str | None = None,
) -> list[dict[str, Any]]:
    """Bound one action's model-visible text, including headers and products.

    Keep durable events/products untouched and preserve all image parts. The
    budget is shared across text parts, not applied separately to each product.
    """
    if action_kind not in LIMITED_ACTION_KINDS:
        return content
    text = "\n".join(str(item.get("text", "")) for item in content
                     if item.get("type") == "text")
    if len(text) <= MAX_ACTION_RESULT_CHARS:
        return content
    notice = (
        f"\n[TRUNCATED: action output was {len(text)} characters; "
        f"limited to {MAX_ACTION_RESULT_CHARS} characters including this notice. "
        "Narrow the query or read a smaller section.]"
    )
    limited = text[:MAX_ACTION_RESULT_CHARS - len(notice)] + notice
    result: list[dict[str, Any]] = []
    inserted = False
    for item in content:
        if item.get("type") == "text":
            if not inserted:
                result.append({"type": "text", "text": limited})
                inserted = True
        else:
            result.append(item)
    return result


@dataclass
class BrowserObservation:
    observation_id: str
    step: int
    page_id: str
    url: str
    title: str
    screenshot_path: str
    image_data_url: str
    tabs: list[dict[str, Any]]
    page_snapshot: str = ""
    snapshot_path: str = ""
    action_feedback: str = ""

    def event_payload(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "page_id": self.page_id,
            "url": clean_url(self.url),
            "title": self.title,
            "screenshot_path": self.screenshot_path,
            "snapshot_path": self.snapshot_path,
            "tabs": [
                {**tab, "url": clean_url(tab.get("url", ""))}
                for tab in self.tabs
            ],
            "action_feedback": self.action_feedback,
        }


@dataclass(frozen=True)
class CompiledContext:
    messages: list[dict[str, Any]]
    manifest: dict[str, Any]


class ContextCompiler:
    """Compile durable state and recent events instead of replaying raw chat."""

    def __init__(
        self,
        *,
        max_history_steps: Optional[int],
        max_event_chars: Optional[int] = None,
        max_notes: int = 30,
        contain_action: int | bool = 3,
        compact_intervals: int = 10,
        history_images: int = 0,
        browser_platform: str = "linux",
        observation_mode: str = "screenshot",
        plan_cpkt_step: int = 5,
        context_window: int | None = None,
        context_threshold_ratio: float = 0.8,
        context_headroom_tokens: int = 65536,
        context_output_tokens: int = 16384,
    ) -> None:
        if type(plan_cpkt_step) is not int or plan_cpkt_step < 1:
            raise ValueError("plan_cpkt_step must be a positive integer")
        self.context_window = context_window
        self.context_output_tokens = context_output_tokens
        self.context_threshold_ratio = context_threshold_ratio
        self.context_headroom_tokens = context_headroom_tokens
        self.context_threshold = compaction_threshold(context_window, context_threshold_ratio, context_output_tokens, context_headroom_tokens)
        self.plan_cpkt_step = plan_cpkt_step
        self.max_history_steps = max_history_steps
        self.max_event_chars = max_event_chars
        self.max_notes = max_notes
        self.contain_action = self._normalize_action_count(contain_action)
        if type(compact_intervals) is not int or compact_intervals < 1:
            raise ValueError("compact_intervals must be a positive integer")
        self.compact_intervals = compact_intervals
        self.history_images = max(0, history_images)
        self.observation_mode = observation_mode.strip().lower()
        self.browser_platform = {
            "mac": "macOS", "macos": "macOS", "darwin": "macOS",
            "linux": "Linux", "windows": "Windows", "win32": "Windows",
        }.get(browser_platform.lower(), browser_platform)

    def compile(self, *, static_prompt, state, observation, event_store, native_tools=None):
        # Pressure checkpoints are durable. They reset the origin of periodic compaction.
        origin = 0
        summary_cutoff = 0
        last_summary_step = 0
        for event in event_store.recent(event_types={'context.compacted'}):
            if event.run_id == state.run_id and event.step <= observation.step:
                cutoff = event.payload.get('last_compacted_step')
                if type(cutoff) is int and 0 <= cutoff < observation.step:
                    origin = max(origin, cutoff)
                    text_cutoff = event.payload.get("summary_compacted_through_step", 0)
                    if type(text_cutoff) is int and 0 <= text_cutoff <= cutoff:
                        summary_cutoff = max(summary_cutoff, text_cutoff)
                        if text_cutoff:
                            last_summary_step = max(last_summary_step, event.step)
        elapsed = observation.step - 1 - origin
        cutoff = origin + (elapsed // self.compact_intervals) * self.compact_intervals
        kwargs = dict(static_prompt=static_prompt, state=state, observation=observation, event_store=event_store)
        compiled = self._compile(**kwargs, last_compacted_step=cutoff, summary_compacted_through_step=summary_cutoff)
        if self.context_threshold is None:
            return compiled
        raw = estimate_request_tokens(compiled.messages, tools=native_tools)
        before = estimate_context_input(compiled, state=state, tools=native_tools)
        triggered = before > self.context_threshold
        if triggered and cutoff < observation.step - 1:
            cutoff = observation.step - 1
            event_store.emit('context.compacted', step=observation.step, payload={
                'reason': 'token_pressure', 'last_compacted_step': cutoff,
                'estimated_tokens_before': before, 'threshold_tokens': self.context_threshold,
                'context_window': self.context_window, 'output_tokens': self.context_output_tokens,
                'headroom_tokens': self.context_headroom_tokens,
            })
            compiled = self._compile(**kwargs, last_compacted_step=cutoff, summary_compacted_through_step=summary_cutoff)
            raw = estimate_request_tokens(compiled.messages, tools=native_tools)
        estimated = estimate_context_input(compiled, state=state, tools=native_tools)
        # At a checkpoint, budget one more batch the size of the tool results
        # just received. The reserve triggers summary trimming, not a hard error.
        tool_reserve = 0
        if observation.step > 1 and cutoff == observation.step - 1:
            tool_reserve = self._tool_result_token_estimate(event_store, state, cutoff)
        projected = estimated + tool_reserve
        summary_triggered = False
        if estimated > self.context_threshold or (
            projected > self.context_threshold and last_summary_step < observation.step
        ):
            # Only summaries still present in this request count. On a later
            # pressure event the remaining window can be reduced again.
            summary_steps = compiled.manifest['summary_history_steps']
            keep = (len(summary_steps) + 2) // 3
            if len(summary_steps) > keep:
                summary_cutoff = summary_steps[-keep - 1]
                summary_triggered = True
                event_store.emit('context.compacted', step=observation.step, payload={
                    'reason': 'summary_pressure', 'last_compacted_step': cutoff,
                    'summary_compacted_through_step': summary_cutoff,
                    'summary_steps_before': len(summary_steps), 'summary_steps_kept': keep,
                    'estimated_tokens_before': estimated, 'threshold_tokens': self.context_threshold,
                    'tool_result_reserve_tokens': tool_reserve, 'projected_tokens': projected,
                })
                compiled = self._compile(**kwargs, last_compacted_step=cutoff,
                                         summary_compacted_through_step=summary_cutoff)
                raw = estimate_request_tokens(compiled.messages, tools=native_tools)
                estimated = estimate_context_input(compiled, state=state, tools=native_tools)
        compiled.manifest.update(
            summary_pressure_compaction=summary_triggered,
            context_tool_result_reserve_tokens=tool_reserve,
            context_projected_tokens_before_summary=projected,
            context_window=self.context_window,
            context_threshold_ratio=self.context_threshold_ratio,
            context_output_tokens=self.context_output_tokens,
            context_headroom_tokens=self.context_headroom_tokens,
            context_threshold_tokens=self.context_threshold,
            context_unscaled_tokens=raw,
            context_estimated_tokens=estimated,
            context_estimated_tokens_before=before,
            context_token_estimator='previous_usage_plus_delta_v1',
            pressure_compaction=triggered,
            compaction_window_step=observation.step - cutoff,
        )
        if estimated > self.context_threshold:
            raise ValueError(
                f'Context remains above budget after compaction: estimated {estimated} tokens > '
                f'{self.context_threshold}; retained summaries/update_plan/current observation '
                'still exceed the budget after retaining only the latest third of summaries; '
                'update_plan and current state are preserved.'
            )
        return compiled

    def _tool_result_token_estimate(self, event_store, state, step):
        replies = []
        for event in event_store.recent(event_types={"action.completed", "action.failed"}):
            if event.run_id != state.run_id or event.step != step:
                continue
            payload = event.payload
            call = {"id": payload.get("tool_call_id", ""), "function": {"name": payload.get("action_kind", "")}}
            reply = self._native_tool_reply(call, event, None, state.workspace_path)
            self._serialize_tool_reply(reply)
            replies.append(reply)
        if not replies:
            return 0
        return estimate_request_tokens(replies) - estimate_request_tokens([])

    def _compile(
        self,
        *,
        static_prompt: str,
        state: TaskState,
        observation: BrowserObservation,
        event_store: EventStore,
        last_compacted_step: int,
        summary_compacted_through_step: int = 0,
    ) -> CompiledContext:
        system_prompt = static_prompt
        task = state.goal
        if task.startswith(LEGACY_TASK_PREFIX):
            task = task[len(LEGACY_TASK_PREFIX):].removeprefix("\r\n").removeprefix("\n")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task},
        ]

        # A step's tool results first enter the next model request. Reconstruct
        # the last completed compaction from the step number, so discarded results
        # never reappear between checkpoints or after a compiler/process restart.
        first_result_step = last_compacted_step + 1
        selected_events = self._select_turn_events(
            event_store, run_id=state.run_id, before_step=observation.step)
        retained_events = [event for event in event_store.recent(
            event_types={"action.completed", "action.failed"})
            if event.run_id == state.run_id and event.step < observation.step
            and (event.step >= first_result_step or str(event.payload.get("action_kind", "")).startswith("task."))]
        # History budgets apply to compacted text, never to live call/result
        # pairs or task.* calls, which are exempt from compaction.
        all_turns = self._select_turn_events(
            event_store, run_id=state.run_id, before_step=observation.step, unlimited=True)
        turns = {response.step: (response, results, reflections)
                 for response, results, reflections in selected_events}
        plan_steps = {event.step for event in retained_events
                      if str(event.payload.get("action_kind", "")).startswith("task.")}
        for response, results, reflections in all_turns:
            if response.step >= first_result_step or response.step in plan_steps:
                turns[response.step] = (response, results, reflections)
        # Under summary pressure retain task.* call/result pairs, without old text.
        turns = {step: turn for step, turn in turns.items()
                 if step > summary_compacted_through_step or step in plan_steps}
        selected_events = [turns[step] for step in sorted(turns)]
        plan_events = [event for event in retained_events if event.payload.get("action_kind")
                       in {"task.create_plan", "task.update_plan"}]
        separate_observations = self.observation_mode == "adaptive"
        retained_by_step: dict[int, list[Event]] = {}
        for event in retained_events:
            retained_by_step.setdefault(event.step, []).append(event)
        rendered_results: set[int] = set()
        rendered_reflections: set[int] = set()
        compact_result_events: list[Event] = []

        def retain_result(event):
            content = result_content(event)
            if event.payload.get("action_kind") not in {"task.create_plan", "task.update_plan"}:
                content = [{"type": "text", "text": f'<tool_result step="{event.step}" event="{event.seq}" />'}, *content]
            messages.append({"role": "user", "content": content})
            rendered_results.add(event.seq)
            compact_result_events.append(event)

        action_steps = {response.step for response, _, _ in selected_events
                        if response.step >= first_result_step or response.step in plan_steps}
        tool_observations = [event for event in retained_events
                             if event.payload.get("action_kind") in OBSERVATION_ACTION_KINDS]
        # Keep historical snapshots verbatim until the regular context boundary.
        # Rebasing old snapshots on each new observation breaks the cached prefix.
        snapshot_compression = []

        def result_content(event, reflection=None):
            content = self._past_step_feedback(
                result_event=event, reflection_event=reflection,
                workspace_path=state.workspace_path,
                include_typed_images=True, include_action_products=True)
            return content

        # Replay the state as it was at each live turn. Reconstructing it from
        # today's TaskState would leak later artifacts/feedback into earlier turns.
        runtime_by_step = {
            event.step: re.sub(
                r"\s*<current_page_snapshot>.*?</current_page_snapshot>",
                "", event.payload["runtime_text"], flags=re.DOTALL,
            )
            for event in event_store.recent(event_types={"context.compiled"})
            if event.run_id == state.run_id and first_result_step <= event.step < observation.step
            and (event.step > first_result_step or (
                event.payload.get("compaction_checkpoint") and event.payload.get("plan_checkpoint_included")
            ))
            and isinstance(event.payload.get("runtime_text"), str)
        }
        image_steps = set()
        if self.history_images:
            image_steps.update(response.step for response, _, _ in selected_events[-self.history_images:]
                               if response.step >= first_result_step)
        if separate_observations:
            image_steps.add(first_result_step)
        observation_events = []
        images_by_step = {}
        for event in event_store.recent(event_types={"observation.captured"}):
            if event.run_id == state.run_id and event.step in image_steps and event.step < observation.step:
                item = self._observation_image_content(event)
                if item is not None:
                    images_by_step[event.step] = item
                    observation_events.append(event)
        history_image_steps = set(images_by_step)
        if observation.image_data_url:
            images_by_step[observation.step] = {
                "type": "image_url", "image_url": {"url": observation.image_data_url},
            }

        def add_runtime(step, runtime):
            image = images_by_step.get(step)
            if not runtime and not image:
                return  # A pre-upgrade event log may lack the historical state.
            if messages[-1]["role"] != "tool":
                return
            previous = messages[-1]
            if image:
                marker = self._attach_tool_image(previous, image)
                runtime += "\n" + marker
            previous["content"]["result"]["runtime_state"] = runtime

        used_call_ids: set[str] = set()
        history_steps = (turns.keys() | retained_by_step.keys() | runtime_by_step.keys()) - {observation.step}
        summary_steps = []
        for history_step in sorted(history_steps):
            if history_step == first_result_step and history_step in runtime_by_step:
                # Replay the original post-compaction tree, not today's plan.json.
                messages.append({"role": "user", "content": runtime_by_step[history_step]})
            elif history_step > first_result_step:
                add_runtime(history_step, runtime_by_step.get(history_step, ""))
            if history_step not in turns:
                for event in retained_by_step.get(history_step, []):
                    retain_result(event)
                continue
            response_event, result_events, reflection_events = turns[history_step]
            if response_event.step not in action_steps:
                summary = self._history_response_text(response_event, compacted=True)
                if summary:
                    summary_steps.append(history_step)
                    messages.append({"role": "assistant", "content": summary})
                continue
            native_tool_calls = self._native_tool_calls(response_event)
            pairs = []
            for index, call in enumerate(native_tool_calls):
                call_id = call["id"]
                event = self._event_for_tool_call(result_events, call_id, index)
                if history_step < first_result_step and (
                    event is None or not str(event.payload.get("action_kind", "")).startswith("task.")
                ):
                    continue
                reflection = self._event_for_tool_call(reflection_events, call_id, index)
                if call_id in used_call_ids:
                    replay_id = f"{call_id}__step_{history_step}_{index}"
                    while replay_id in used_call_ids:
                        replay_id += "_"
                    call = {**call, "id": replay_id}
                used_call_ids.add(call["id"])
                pairs.append((call, event, reflection if history_step >= first_result_step else None))
            if history_step < first_result_step:
                result_events = [event for event in result_events if str(event.payload.get("action_kind", "")).startswith("task.")]
                reflection_events = []
            raw_response = self._history_response_text(
                response_event, compacted=history_step < first_result_step,
            )
            if history_step <= summary_compacted_through_step:
                raw_response = ""
            elif history_step < first_result_step and raw_response:
                summary_steps.append(history_step)
            if pairs:
                messages.append({
                    "role": "assistant",
                    "content": raw_response,
                    "tool_calls": [call for call, _, _ in pairs],
                })
                for tool_call, result_event, reflection_event in pairs:
                    if result_event is not None:
                        rendered_results.add(result_event.seq)
                    if reflection_event is not None:
                        rendered_reflections.add(reflection_event.seq)
                    messages.append(self._native_tool_reply(
                        tool_call, result_event, reflection_event, state.workspace_path,
                    ))
            else:
                if raw_response:
                    messages.append({"role": "assistant", "content": raw_response})
                feedback_content: list[dict[str, Any]] = []
                result_count = max(len(result_events), len(reflection_events), 1)
                for index in range(result_count):
                    result_event = (
                        result_events[index] if index < len(result_events) else None
                    )
                    reflection_event = (
                        reflection_events[index]
                        if index < len(reflection_events)
                        else None
                    )
                    if result_event is not None:
                        rendered_results.add(result_event.seq)
                    if reflection_event is not None:
                        rendered_reflections.add(reflection_event.seq)
                    if result_event is not None and result_event.payload.get("action_kind") not in {"task.create_plan", "task.update_plan"}:
                        feedback_content.append({"type": "text", "text":
                            f'<tool_result step="{result_event.step}" event="{result_event.seq}" />'})
                    feedback_content.extend(result_content(result_event, reflection_event))
                if feedback_content:
                    messages.append({
                        "role": "user",
                        "content": feedback_content,
                    })

        # Also retain recorded results that have no matching native call.
        for events in retained_by_step.values():
            for event in events:
                if event.seq not in rendered_results:
                    retain_result(event)

        # The first turn of a window has no live tool result. Never attach a
        # plan or runtime state to a task.* call retained through compaction.
        has_live_result = observation.step > first_result_step and messages[-1]["role"] == "tool"
        compaction_checkpoint = observation.step > 1 and observation.step == first_result_step
        plan_checkpoint = compaction_checkpoint or (observation.step - 1) % self.plan_cpkt_step == 0
        plan_tree = ""
        if plan_checkpoint and (has_live_result or compaction_checkpoint):
            plan_tree = self._read_plan_tree(state.workspace_path)
        current_state = self._current_state(
            state, observation,
            plan_tree=plan_tree,
            include_action_feedback=observation.step - 1 > last_compacted_step,
            tab_snapshot_find_counts=self._tab_snapshot_find_counts(event_store),
        )
        if has_live_result:
            add_runtime(observation.step, current_state)
        elif compaction_checkpoint and plan_tree:
            messages.append({"role": "user", "content": current_state})
        for message in messages:
            if message["role"] == "tool":
                self._serialize_tool_reply(message)
        messages = prepare_midtrain_messages(messages)

        event_sequences = sorted(
            {response.seq for response, _, _ in selected_events}
            | {event.seq for event in retained_events}
            | rendered_reflections
            | {event.seq for event in observation_events}
        )
        manifest = {
            "compiler_version": 34,
            "tool_call_transport": "native_api",
            "assistant_history_policy": "swift_merge_leading_reasoning_content",
            "runtime_state_policy": "merged_with_compaction_plan",
            "runtime_text": current_state,
            "compaction_text_policy": "conclusion_only",
            "contain_action": self.contain_action,
            "compact_intervals": self.compact_intervals,
            "compaction_checkpoint": compaction_checkpoint,
            "last_compacted_step": last_compacted_step,
            "tool_result_first_step": first_result_step,
            "tool_result_steps": sorted({event.step for event in retained_events}),
            "tool_result_event_sequences": [event.seq for event in retained_events],
            "compact_result_event_sequences": [event.seq for event in compact_result_events],
            "plan_cpkt_step": self.plan_cpkt_step,
            "plan_checkpoint": plan_checkpoint,
            "plan_checkpoint_included": bool(plan_tree),
            "plan_update_event_sequences": [event.seq for event in plan_events],
            "action_history_steps": sorted(action_steps),
            "max_action_result_chars": MAX_ACTION_RESULT_CHARS,
            "limited_action_kinds": sorted(LIMITED_ACTION_KINDS),
            "observation_id": observation.observation_id,
            "selected_event_sequences": event_sequences,
            "history_steps": len(selected_events),
            "summary_compacted_through_step": summary_compacted_through_step,
            "summary_history_steps": summary_steps,
            "history_image_steps": sorted(history_image_steps),
            "observation_mode": self.observation_mode,
            "observation_delivery": "tool",
            "tool_observation_event_sequences": [event.seq for event in tool_observations],
            "observation_window": None,
            "observation_event_sequences": [event.seq for event in observation_events],
            "snapshot_compression": snapshot_compression,
            "message_count": len(messages),
            "estimated_text_chars": self._message_chars(messages),
            "system_prompt_sha256": hashlib.sha256(
                system_prompt.encode("utf-8")
            ).hexdigest(),
            "compiled_messages_sha256": hashlib.sha256(
                json.dumps(messages, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "current_page_snapshot": (
                "screenshot"
                if observation.image_data_url
                else "unavailable"
            ),
        }
        return CompiledContext(messages=messages, manifest=manifest)

    @staticmethod
    def _plan_result_content(event: Event) -> list[dict[str, Any]]:
        """One compact, durable result; do not repeat the operation arguments."""
        execution = ContextCompiler._normalized_execution_result(event)
        value = None
        if execution.get("status") == "success":
            for product in execution.get("value") or []:
                if product.get("type") == "json":
                    value = product.get("value")
                    break
            if value is None:
                # Older events have no committed delta. Keep their reported
                # status explicitly; never invent node changes from the call.
                value = {"revision": event.payload.get("metadata", {}).get("plan_revision"),
                         "changes": "unavailable in this recorded event"}
        else:
            value = {"error": execution.get("error")}
        body = json.dumps(redact_sensitive(value), ensure_ascii=False, separators=(",", ":"))
        action = event.payload.get("action_kind", "").removeprefix("task.")
        return [{"type": "text", "text": (
            f'<plan_update step="{event.step}" event="{event.seq}" action="{action}" '
            f'status="{execution.get("status")}">{body}</plan_update>'
        )}]

    @staticmethod
    def _native_tool_reply(
        call: dict[str, Any], event: Optional[Event], reflection: Optional[Event], workspace_path: str,
    ) -> dict[str, Any]:
        if event is None:
            execution = {"status": "error", "error": "Tool call was not executed.", "value": None}
        else:
            execution = redact_sensitive(ContextCompiler._normalized_execution_result(event))
        value = execution["value"]
        if event and event.payload.get("action_kind") == "file.review" and execution["status"] == "success":
            value = redact_sensitive(event.payload.get("tool_message_content")) or value

        images = []
        image_markers = []
        for product in value or []:
            if isinstance(product, dict) and product.get("type") == "image":
                image = ContextCompiler._workspace_image_content(workspace_path, product.get("path"))
                if image:
                    product.pop("path", None)
                    marker = f"__venus_image_{uuid.uuid4().hex}__"
                    product["images"] = marker
                    images.append(image)
                    image_markers.append(marker)
        error = execution["error"]
        if event and event.payload.get("action_kind") in LIMITED_ACTION_KINDS:
            # Preserve the output budget without truncating the outer JSON.
            if error:
                error = _limit_action_feedback([{"type": "text", "text": error}],
                    action_kind=event.payload["action_kind"])[0]["text"]
            if value:
                # Image placeholders must survive truncation with their image parts.
                image_products = [p for p in value if isinstance(p, dict) and p.get("type") == "image"]
                text_products = [p for p in value if not (isinstance(p, dict) and p.get("type") == "image")]
                serialized = json.dumps(text_products, ensure_ascii=False, separators=(",", ":"))
                if len(serialized) > MAX_ACTION_RESULT_CHARS:
                    value = _limit_action_feedback([{"type": "text", "text": serialized}],
                        action_kind=event.payload["action_kind"]) + image_products
        result = {"value": value, "error": error}
        if reflection:
            result["reflection"] = {"verdict": reflection.payload.get("verdict"),
                                    "judgment": reflection.payload.get("judgment", {})}
        return {
            "role": "tool", "tool_call_id": call["id"],
            "content": {"name": call["function"]["name"],
                        "status": "success" if execution["status"] == "success" else "error",
                        "result": result},
            "images": images,
            "image_markers": image_markers,
        }

    @staticmethod
    def _attach_tool_image(message: dict[str, Any], image: dict[str, Any]) -> str:
        marker = f"__venus_image_{uuid.uuid4().hex}__"
        message["images"].append(image)
        message["image_markers"].append(marker)
        return marker

    @staticmethod
    def _serialize_tool_reply(message: dict[str, Any]) -> None:
        """Put native image parts at the <image> placeholders."""
        body = json.dumps(message["content"], ensure_ascii=False, separators=(",", ":"))
        images = message.pop("images")
        markers = message.pop("image_markers")
        if not images:
            message["content"] = body
            return
        by_marker = dict(zip(markers, images, strict=True))
        parts = []
        cursor = 0
        for match in re.finditer("|".join(map(re.escape, markers)), body):
            if match.start() > cursor:
                parts.append({"type": "text", "text": body[cursor:match.start()]})
            parts.append(by_marker[match.group()])
            cursor = match.end()
        if cursor < len(body):
            parts.append({"type": "text", "text": body[cursor:]})
        message["content"] = parts

    @staticmethod
    def _native_tool_calls(response_event: Event) -> list[dict[str, Any]]:
        """Normalize archived native calls to Chat Completions function calls."""
        raw_calls = response_event.payload.get("tool_calls")
        if not isinstance(raw_calls, list) or not raw_calls:
            try:
                wrapper = json.loads(str(response_event.payload.get("content", "")))
            except (TypeError, ValueError, json.JSONDecodeError):
                wrapper = None
            raw_calls = (
                wrapper.get("native_tool_calls")
                if isinstance(wrapper, dict)
                else None
            )
        if not isinstance(raw_calls, list):
            return []

        normalized: list[dict[str, Any]] = []
        for index, raw_call in enumerate(raw_calls):
            if not isinstance(raw_call, dict):
                continue
            function = raw_call.get("function")
            if isinstance(function, dict):
                name = function.get("name")
                arguments = function.get("arguments", "{}")
            else:
                name = raw_call.get("name")
                arguments = raw_call.get("arguments", "{}")
            if not isinstance(name, str) or not name:
                continue
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments, ensure_ascii=False)
            call_id = raw_call.get("id")
            if not isinstance(call_id, str) or not call_id:
                call_id = f"history_call_{response_event.step}_{index}"
            normalized.append({
                "id": call_id,
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": arguments,
                },
            })
        return normalized

    @staticmethod
    def _event_for_tool_call(
        events: list[Event], tool_call_id: str, call_index: int
    ) -> Optional[Event]:
        """Match a result/reflection to one call, including legacy event logs."""
        matches = [event for event in events if event.payload.get("tool_call_id") == tool_call_id]
        if len(matches) == 1:
            return matches[0]
        if matches:
            return next((event for event in matches if event.payload.get("call_index") == call_index),
                        events[call_index] if call_index < len(events) and events[call_index] in matches else None)
        for event in events:
            if not event.payload.get("tool_call_id") and event.payload.get("call_index") == call_index:
                return event
        if call_index < len(events):
            candidate = events[call_index]
            if not candidate.payload.get("tool_call_id") and candidate.payload.get("call_index") is None:
                return candidate
        return None

    @staticmethod
    def _is_native_tool_calls_wrapper(content: str) -> bool:
        if not content:
            return False
        try:
            parsed = json.loads(content)
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        return (
            isinstance(parsed, dict)
            and isinstance(parsed.get("native_tool_calls"), list)
        )

    @staticmethod
    def _observation_image_content(
        event: Optional[Event],
    ) -> Optional[dict[str, Any]]:
        if event is None:
            return None
        raw_path = event.payload.get("screenshot_path")
        if not isinstance(raw_path, str) or not raw_path:
            return None
        path = Path(raw_path)
        mime_by_suffix = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }
        mime = mime_by_suffix.get(path.suffix.lower())
        if mime is None or not path.is_file() or path.is_symlink():
            return None
        try:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError:
            return None
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{encoded}"},
        }

    @classmethod
    def _history_response_text(cls, response: Event, *, compacted: bool) -> str:
        """Match Kimi traces: full live text, conclusion-only compacted history."""
        content = str(response.payload.get("content") or "").strip()
        if cls._is_native_tool_calls_wrapper(content):
            content = ""
        # Never interpret tags in serialized action arguments as a summary.
        prefix = re.split(r"<(?:action|tool_call)(?:\s|>)", content,
                          maxsplit=1, flags=re.IGNORECASE)[0]
        if compacted:
            conclusions = re.findall(r"<conclusion\s*>(.*?)</conclusion\s*>",
                                     prefix, flags=re.IGNORECASE | re.DOTALL)
            conclusion = next((text.strip() for text in conclusions if text.strip()), "")
            if not conclusion:
                return ""
            return f"<think>\n\n</think>\n<conclusion>{conclusion}</conclusion>"

        reasoning = str(response.payload.get("reasoning_content") or "").strip()
        inline = re.match(r"^<think>(.*?)</think>\s*", content, re.DOTALL)
        if inline:
            embedded = inline.group(1).strip()
            if reasoning and embedded and embedded != reasoning:
                reasoning += "\n\n" + embedded
            elif not reasoning:
                reasoning = embedded
            content = content[inline.end():]
        elif reasoning and content == reasoning:
            content = ""
        if not reasoning and not content:
            return "<think>\n\n</think>\n" if response.payload.get("tool_calls") else ""
        return f"<think>\n{reasoning}\n</think>\n{content}"

    def _select_turn_events(
        self, event_store: EventStore, *, run_id: str | None = None, before_step: int | None = None, unlimited: bool = False
    ) -> list[tuple[Event, list[Event], list[Event]]]:
        if not unlimited and self.max_history_steps is not None and self.max_history_steps <= 0:
            return []
        def eligible(event):
            return ((run_id is None or event.run_id == run_id)
                    and (before_step is None or event.step < before_step))

        responses = [event for event in event_store.recent(event_types={"model.response"}) if eligible(event)]
        results_by_step: dict[int, list[Event]] = {}
        for event in event_store.recent(
            event_types={"action.completed", "action.failed"}
        ):
            if eligible(event):
                results_by_step.setdefault(event.step, []).append(event)
        reflections_by_step: dict[int, list[Event]] = {}
        for event in event_store.recent(event_types={"reflection.judged"}):
            if eligible(event):
                reflections_by_step.setdefault(event.step, []).append(event)
        selected: list[tuple[Event, list[Event], list[Event]]] = []
        used_chars = 0
        for response in reversed(responses):
            results = results_by_step.get(response.step, [])
            reflections = reflections_by_step.get(response.step, [])
            # Budgets count the retained conclusions. Live turns and task.*
            # pairs are added back by compile(), independently of these limits.
            pair_chars = len(self._history_response_text(response, compacted=True))
            if (
                not unlimited and self.max_event_chars is not None
                and selected
                and used_chars + pair_chars > self.max_event_chars
            ):
                break
            selected.append((response, results, reflections))
            used_chars += pair_chars
            if (
                not unlimited and self.max_history_steps is not None
                and len(selected) >= self.max_history_steps
            ):
                break
        selected.reverse()
        return selected

    @staticmethod
    def _normalize_action_count(value: int | bool) -> int:
        if isinstance(value, bool):
            return int(value)
        if not isinstance(value, int) or value < 0:
            raise ValueError("contain_action must be a non-negative integer")
        return value

    @staticmethod
    def _read_plan_tree(workspace_path: str) -> str:
        if not workspace_path:
            return ""
        try:
            plan = PlanStore(workspace_path).read()
            return html.escape(PlanStore.render(plan), quote=False) if plan else ""
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            logging.warning("Skipping unreadable plan.json checkpoint (%s)", type(exc).__name__)
            return ""

    def _current_state(
        self,
        state: TaskState,
        observation: BrowserObservation,
        *,
        tab_snapshot_find_counts: Optional[dict[tuple[str, str], int]] = None,
        include_action_feedback: bool = True,
        plan_tree: str = "",
    ) -> str:
        query_counts = tab_snapshot_find_counts or {}
        artifacts = state.artifacts[-20:]
        artifact_lines = [
            f"- kind={item.kind} path={item.path!r}" for item in artifacts
        ]
        tab_lines: list[str] = []
        for tab in observation.tabs:
            page_key = (
                str(tab.get("page_id") or ""),
                clean_url(tab.get("url") or ""),
            )
            tab_lines.append(
                f"- index={tab.get('index')} page_id={tab.get('page_id')} "
                f"active={tab.get('active')} "
                f"url={clean_url(tab.get('url', ''))!r} "
                f"title={tab.get('title', '')!r} "
                "this page has been snapshot or searched for "
                f"{query_counts.get(page_key, 0)} times."
            )
        tabs = "\n".join(tab_lines) or "- (none)"
        feedback = _limit_action_feedback([{
            "type": "text", "text": redact_text(
                observation.action_feedback
                if include_action_feedback and observation.action_feedback
                else "(none)"
            )
        }], action_kind=(state.last_action_result or {}).get("action_kind")
            or (state.last_action or {}).get("kind"))[0]["text"]
        plan_block = f"<current_plan>\n{plan_tree}\n</current_plan>\n" if plan_tree else ""
        return redact_text(
            "<runtime_state>\n"
            f"Browser platform: {self.browser_platform}.\n"
            f"status={state.status} step={state.step}/{state.max_steps}\n"
            f"workspace_path:{state.workspace_path}\n"
            f"runtime_feedback={feedback}\n"
            "tabs:\n"
            f"{tabs}\n"
            "artifacts:\n"
            f"{chr(10).join(artifact_lines) if artifact_lines else '- (none)'}\n"
            f"{plan_block}"
            "</runtime_state>"
        )

    @staticmethod
    def _tab_snapshot_find_counts(
        event_store: EventStore,
    ) -> dict[tuple[str, str], int]:
        """Count snapshot/find attempts for each tab's current URL."""
        page_by_step: dict[int, tuple[str, str]] = {}
        for event in event_store.recent(event_types={"observation.captured"}):
            page_id = str(event.payload.get("page_id") or "")
            url = clean_url(event.payload.get("url") or "")
            if page_id:
                page_by_step[event.step] = (page_id, url)

        counts: dict[tuple[str, str], int] = {}
        for event in event_store.recent(
            event_types={"action.completed", "action.failed"}
        ):
            if event.payload.get("action_kind") not in {
                "browser.snapshot",
                "browser.find_pattern",
            }:
                continue
            action_page_id = str(event.payload.get("page_id") or "")
            action_url = clean_url(event.payload.get("url") or "")
            page_key = (
                (action_page_id, action_url)
                if action_page_id
                else page_by_step.get(event.step)
            )
            if page_key is not None:
                counts[page_key] = counts.get(page_key, 0) + 1
        return counts

    @staticmethod
    def _past_step_feedback(
        *,
        result_event: Optional[Event],
        reflection_event: Optional[Event],
        workspace_path: str,
        include_typed_images: bool,
        include_action_products: bool,
    ) -> list[dict[str, Any]]:
        content: list[dict[str, Any]] = []
        if result_event is not None:
            if result_event.payload.get("action_kind") in {"task.create_plan", "task.update_plan"}:
                return ContextCompiler._plan_result_content(result_event)
            review_content = ContextCompiler._review_tool_message_content(
                result_event=result_event,
                workspace_path=workspace_path,
                include_content=include_action_products,
                include_images=include_typed_images,
            )
            if review_content is not None:
                content.extend(review_content)
            else:
                content.extend(ContextCompiler._action_result_content(
                    result_event=result_event,
                    workspace_path=workspace_path,
                    include_images=include_typed_images,
                    include_action_products=include_action_products,
                ))
        if reflection_event is not None:
            content.extend(ContextCompiler._reflection_content(reflection_event))
        return _limit_action_feedback(
            content, action_kind=result_event.payload.get("action_kind")
            if result_event is not None else None,
        )

    @staticmethod
    def _reflection_content(reflection_event: Event) -> list[dict[str, Any]]:
        payload = redact_sensitive(reflection_event.payload)
        rendered = {
            "reflection": {
                "verdict": payload.get("verdict"),
                "judgment": payload.get("judgment", {}),
            }
        }
        return [{
            "type": "text",
            "text": "<previous_step_reflection>\n"
            + json.dumps(rendered, ensure_ascii=False, indent=2)
            + "\n</previous_step_reflection>",
        }]

    @staticmethod
    def _review_tool_message_content(
        *,
        result_event: Optional[Event],
        workspace_path: str,
        include_content: bool,
        include_images: bool,
    ) -> Optional[list[dict[str, Any]]]:
        """Build review_file's direct tool-message body without action products."""
        if (
            result_event is None
            or result_event.payload.get("action_kind") != "file.review"
            or result_event.event_type != "action.completed"
        ):
            return None
        raw_content = redact_sensitive(
            result_event.payload.get("tool_message_content")
        )
        if not isinstance(raw_content, list):
            return None
        if not include_content:
            return [{
                "type": "text",
                "text": (
                    "review_file completed earlier; its file content is omitted "
                    "from older context. Call review_file again if needed."
                ),
            }]

        content: list[dict[str, Any]] = []
        for item in raw_content:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type", "")).lower()
            if item_type == "text":
                content.append({
                    "type": "text",
                    "text": str(item.get("text", "")),
                })
            elif item_type == "image" and include_images:
                image = ContextCompiler._workspace_image_content(
                    workspace_path, item.get("path")
                )
                if image is not None:
                    content.append(image)
        if content:
            return content
        return [{
            "type": "text",
            "text": "review_file completed; visual content omitted from older context.",
        }]

    @staticmethod
    def _action_result_content(
        *,
        result_event: Event,
        workspace_path: str,
        include_images: bool,
        include_action_products: bool,
    ) -> list[dict[str, Any]]:
        payload = redact_sensitive(result_event.payload)
        execution = redact_sensitive(
            ContextCompiler._normalized_execution_result(result_event)
        )
        products = execution.get("value")
        descriptors: Optional[list[dict[str, Any]]] = None
        if isinstance(products, list):
            descriptors = []
            for product in products:
                if not isinstance(product, dict):
                    continue
                descriptors.append({
                    key: value
                    for key, value in product.items()
                    if key not in {"text", "value"}
                })
        header = {
            "event": result_event.event_type,
            "step": result_event.step,
            "action_kind": payload.get("action_kind"),
            "status": execution.get("status"),
            "value": descriptors if products is not None else None,
            "error": execution.get("error"),
        }
        if (
            str(header["action_kind"] or "").startswith("gui.")
            and header["status"] == "success"
            and products is None
        ):
            return [{
                "type": "text",
                "text": (
                    "<previous_action_result "
                    f'step="{result_event.step}" '
                    f'action="{header["action_kind"]}" '
                    'status="success" />'
                ),
            }]
        content: list[dict[str, Any]] = [{
            "type": "text",
            "text": "<previous_action_result>\n"
            + json.dumps(header, ensure_ascii=False, separators=(",", ":"))
            + "\n</previous_action_result>",
        }]
        if not include_action_products or not isinstance(products, list):
            return content
        for product in products:
            if not isinstance(product, dict):
                continue
            product_type = str(product.get("type", "")).lower()
            if product_type == "text":
                content.append({
                    "type": "text",
                    "text": "<action_product type=\"text\">\n"
                    + str(product.get("text", ""))
                    + "\n</action_product>",
                })
            elif product_type == "json":
                content.append({
                    "type": "text",
                    "text": "<action_product type=\"json\">\n"
                    + json.dumps(
                        product.get("value"), ensure_ascii=False, separators=(",", ":"))
                    + "\n</action_product>",
                })
            elif product_type in {"file", "image"}:
                path = product.get("path")
                content.append({
                    "type": "text",
                    "text": "<action_product "
                    f"type={json.dumps(product_type)} "
                    f"path={json.dumps(path, ensure_ascii=False)} />",
                })
                if product_type == "image" and include_images:
                    image_item = ContextCompiler._workspace_image_content(
                        workspace_path, path
                    )
                    if image_item is not None:
                        content.append(image_item)
        return content

    @staticmethod
    def _normalized_execution_result(event: Event) -> dict[str, Any]:
        """Read the typed result, with compatibility for older event logs."""
        payload = event.payload
        execution = payload.get("execution_result")
        if isinstance(execution, dict):
            status = str(execution.get("status", "success"))
            value = execution.get("value")
            return {
                "status": status,
                "value": (
                    value
                    if status == "success" and isinstance(value, list)
                    else None
                ),
                "error": execution.get("error"),
            }
        ok = bool(payload.get("ok", event.event_type == "action.completed"))
        if not ok:
            message = str(payload.get("error", "Action execution failed."))
            output = str(payload.get("output", "")).strip()
            if output:
                message += "\n" + output
            return {"status": "error", "value": None, "error": message}
        products: list[dict[str, Any]] = []
        output = str(payload.get("output", "")).strip()
        if output:
            products.append({"type": "text", "text": output})
        metadata = payload.get("metadata", {})
        legacy_images = set(
            metadata.get("image_artifacts", [])
            if isinstance(metadata, dict)
            else []
        )
        for artifact in payload.get("artifacts", []):
            product_type = "image" if artifact in legacy_images else "file"
            products.append({"type": product_type, "path": str(artifact)})
        return {
            "status": "success",
            "value": products or None,
            "error": None,
        }

    @staticmethod
    def _workspace_image_content(
        workspace_path: str, artifact: Any
    ) -> Optional[dict[str, Any]]:
        """Encode a verified workspace image as a multimodal prompt item."""
        if not workspace_path or not isinstance(artifact, str) or not artifact:
            return None
        root = Path(workspace_path).resolve()
        path = (root / artifact).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            return None
        mime_by_suffix = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }
        mime = mime_by_suffix.get(path.suffix.lower())
        if mime is None or not path.is_file() or path.is_symlink():
            return None
        try:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError:
            return None
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{encoded}"},
        }

    @staticmethod
    def _message_chars(messages: list[dict[str, Any]]) -> int:
        total = 0
        for message in messages:
            total += len(message.get("reasoning_content") or "")
            content = message.get("content", "")
            if isinstance(content, str):
                total += len(content)
                continue
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    total += len(str(item.get("text", "")))
        return total
