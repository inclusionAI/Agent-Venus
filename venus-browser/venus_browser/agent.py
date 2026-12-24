"""Unified GUI/Code/CLI browser cowork agent."""

from __future__ import annotations

import json
import logging
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError

from .api import Agent, Result
from .browser import VIEWPORT, chromium, capture_page_screenshot
from .dialogs import DialogInterrupted
from .executor import screenshot_geometry
from .context_compiler import BrowserObservation, ContextCompiler
from .llm_client import MAX_OUTPUT_TOKENS, LLMClient, LLMToolCall
from .progress import print_progress
from .redaction import redact_text
from .tool_definitions import build_native_tools
from .runtime_state import (
    BrowserState,
    BrowserTabState,
    EventStore,
    TaskState,
    TaskStatus,
)
from .url_cleaner import clean_tool_call_arguments, clean_url
from .browser_session import BrowserSession
from .workspace_downloads import BLOB_DOWNLOAD_INIT
from .unified_tools import (
    ActionOutcome,
    ActionRouter,
    ToolAction,
    parse_native_tool_call,
)

logger = logging.getLogger(__name__)


# Pre-rendered native-tool policy from unified_core_policy_1.txt.
# The task stays in its own user message, including after compaction.
SYSTEM_PROMPT = Path(__file__).with_name("system.txt").read_text(encoding="utf-8").strip()


class BrowserAgent(BrowserSession):
    """One runtime per task. All browser operations run on the same thread."""

    def __init__(self, options: Agent, client: LLMClient, task_dir: Path):
        self.options = options
        self.llm_client = client
        self.task_dir = task_dir
        self.trajectory_dir = task_dir / "trajectory"
        self.workspace_dir = str(task_dir / "workspace")
        self._page_ids: dict[int, str] = {}

    def run(self) -> Result:
        options = self.options
        self.trajectory_dir.mkdir(parents=True, exist_ok=False)
        state = TaskState(
            task_id=self.task_dir.name,
            goal=options.task,
            website=options.url or "",
            max_steps=options.max_steps,
            workspace_path=self.workspace_dir,
        )
        store = EventStore(
            self.task_dir, state.task_id, state.run_id,
            on_event=print_progress if options.verbose else None,
        )
        store.emit("task.created", step=0, payload={
            "goal": state.goal, "website": state.website, "model": self.llm_client.model,
        })
        try:
            self._startup_started = time.monotonic()
            with ExitStack() as stack:
                context = stack.enter_context(chromium(options.headless, cdp_url=options.cdp_url))
                self._run_steps(context, stack, state, store)
        except Exception as error:
            state.status = TaskStatus.FAILED
            state.error = redact_text(str(error).strip() or type(error).__name__)
            store.emit("task.failed", step=state.step, payload={"error": state.error})
        store.checkpoint(state)
        result = Result(
            status=state.status, answer=redact_text(state.final_answer),
            steps=state.step, error=state.error,
            output_dir=self.task_dir if options.output_dir is not None else None,
        )
        if result.output_dir:
            (self.task_dir / "result.json").write_text(json.dumps({
                "status": result.status, "answer": result.answer, "steps": result.steps,
                "error": result.error, "prompt_tokens": state.prompt_tokens,
                "completion_tokens": state.completion_tokens,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

    def _run_steps(self, context, stack: ExitStack, state: TaskState, store: EventStore):
        platform = "mac" if sys.platform == "darwin" else sys.platform
        compiler = ContextCompiler(
            max_history_steps=400, browser_platform=platform,
            observation_mode="adaptive", contain_action=1, compact_intervals=30,
            plan_cpkt_step=self.options.plan_cpkt_step, context_window=131072,
            context_headroom_tokens=65536, context_output_tokens=MAX_OUTPUT_TOKENS,
        )
        coordinates = dict(coordinate_norm=1000, coordinate_mode="pixel")
        router = ActionRouter(
            workspace=self.workspace_dir, session_name=state.task_id,
            command_timeout=120, max_output_chars=30000,
            window_width=VIEWPORT["width"], window_height=VIEWPORT["height"],
            platform=platform, open_links_in_new_tab=False,
            allow_code=self.options.allow_code, **coordinates,
        )
        stack.callback(router.dialogs.close)
        router.dialogs.attach(context)
        stack.callback(self._install_workspace_download_handlers(context))
        screenshot_size = (VIEWPORT["width"], VIEWPORT["height"])
        native_tools = None
        action_feedback = ""
        try:
            current_page = router.dialogs.unwrap(self._prepare_page(router.dialogs.wrap(context)))
        except DialogInterrupted:
            current_page = context.pages[-1]
        known_pages = list(context.pages)
        store.emit(
            "browser.started",
            step=0,
            payload={
                "mode": "cdp" if self.options.cdp_url else "local",
                "page_count": len(known_pages),
                "duration_seconds": time.monotonic() - self._startup_started,
            },
        )

        while state.status == TaskStatus.RUNNING and state.step < state.max_steps:
            state.step += 1
            observation_started = time.monotonic()
            current_page = self._select_active_page(
                context, current_page, known_pages
            )
            known_pages = list(context.pages)
            observation = self._capture_observation(
                context=context,
                page=current_page,
                state=state,
                router=router,
                action_feedback=action_feedback,
            )
            action_feedback = ""
            store.emit(
                "observation.captured",
                step=state.step,
                payload={
                    **observation.event_payload(),
                    "duration_seconds": time.monotonic() - observation_started,
                },
            )
            store.checkpoint(state)

            # Attached Chrome tabs can have different viewport sizes and DPI.
            width, height = screenshot_size
            if self.options.cdp_url and not router.dialogs.pending_text():
                try:
                    _, _, width, height = screenshot_geometry(router.dialogs.wrap(current_page))
                except (DialogInterrupted, PlaywrightError):
                    # A dialog or navigation can interrupt the viewport query.
                    logger.debug("Keeping the last known screenshot size")
            if native_tools is None or (width, height) != screenshot_size:
                screenshot_size = (width, height)
                native_tools = build_native_tools(
                    allow_code=self.options.allow_code, screenshot_width=width,
                    screenshot_height=height, **coordinates,
                )
            actions, response_content, _ = self._decide_action(
                compiler=compiler,
                static_prompt=SYSTEM_PROMPT,
                state=state,
                observation=observation,
                store=store,
                native_tools=native_tools,
            )
            if not actions:
                action_feedback = (
                    "The previous model response did not contain a valid action "
                    "or sequential action batch."
                )
                store.emit(
                    "action.parse_failed",
                    step=state.step,
                    payload={"response": response_content},
                )
                store.checkpoint(state)
                continue

            batch_failed = False
            for action in actions:
                state.last_action = action.to_dict()
                store.emit("action.proposed", step=state.step, payload=state.last_action)

                if batch_failed and not (
                    action.kind in {
                        "browser.snapshot", "browser.find_pattern", "browser.screenshot"
                    }
                    and action is actions[-1]
                ):
                    skipped = ActionOutcome(
                        ok=False,
                        error=(
                            "Skipped because an earlier tool call in the same "
                            "sequential batch failed or was interrupted by a dialog."
                        ),
                    )
                    skipped_payload = skipped.to_event_payload(action)
                    skipped_payload.update({
                        "page_id": self._page_id(current_page),
                        "url": clean_url(getattr(current_page, "url", "")),
                        "duration_seconds": 0.0,
                    })
                    store.emit(
                        "action.failed",
                        step=state.step,
                        payload=skipped_payload,
                    )
                    continue

                action_page_id = self._page_id(current_page)
                action_page_url = clean_url(
                    getattr(current_page, "url", "")
                )
                pages_before_action = list(context.pages)
                action_started = time.monotonic()
                outcome = router.execute(
                    action,
                    page=current_page,
                    observation=observation,
                    state=state,
                )
                action_duration = round(
                    time.monotonic() - action_started, 3
                )
                outcome_payload = outcome.to_event_payload(action)
                outcome_payload.update({
                    "page_id": action_page_id,
                    "url": action_page_url,
                    "duration_seconds": action_duration,
                })
                state.last_action_result = outcome_payload
                event_type = (
                    "action.completed" if outcome.ok else "action.failed"
                )
                store.emit(
                    event_type,
                    step=state.step,
                    payload=outcome_payload,
                )
                self._apply_outcome(state, action, outcome)
                for artifact in outcome.artifacts:
                    state.add_artifact(
                        str(Path(self.workspace_dir) / artifact),
                        kind="workspace_file",
                    )
                    store.emit(
                        "artifact.created",
                        step=state.step,
                        payload={"path": artifact, "kind": "workspace_file"},
                    )
                current_page = self._page_after_action(
                    context, current_page, outcome
                )
                if outcome.ok:
                    current_page = self._select_new_page_after_action(
                        context, current_page, pages_before_action
                    )
                # Planning and snapshot failures remain visible to the model,
                # but do not block subsequent actions in this batch.
                batch_failed = batch_failed or (
                    not outcome.ok
                    and action.kind not in {"task.update_plan", "browser.snapshot"}
                ) or outcome.metadata.get("interrupted_by_dialog", False)
            store.checkpoint(state)

        if state.status == TaskStatus.RUNNING:
            state.status = TaskStatus.FAILED
            state.error = f"Maximum step count reached: {state.max_steps}"
            store.emit(
                "task.failed",
                step=state.step,
                payload={"error": state.error},
            )
        elif state.status == TaskStatus.COMPLETED:
            store.emit(
                "task.completed",
                step=state.step,
                payload={"final_answer": state.final_answer},
            )
        elif state.status == TaskStatus.WAITING_USER:
            store.emit(
                "task.waiting_user",
                step=state.step,
                payload={"message": state.last_action_result},
            )

    def _prepare_page(self, context):
        if self.options.cdp_url and not self.options.url:
            for page in reversed(context.pages):
                if page.url.startswith(("http://", "https://")):
                    page.bring_to_front()
                    # Context init scripts only run on future navigations.
                    for frame in page.frames:
                        try:
                            frame.evaluate(BLOB_DOWNLOAD_INIT)
                        except Exception:
                            logger.debug("Frame navigated before download tracking started")
                    return page
        page = context.new_page()
        if self.options.url:
            page.goto(self.options.url, timeout=60000, wait_until="domcontentloaded")
        return page

    def _capture_observation(
        self,
        *,
        context,
        page,
        state: TaskState,
        router: ActionRouter,
        action_feedback: str,
    ) -> BrowserObservation:
        router.dialogs.attach(context)
        # Later turns use tool observations, including explicit screenshots.
        screenshot_path = ""
        if state.step == 1 and not router.dialogs.pending_text():
            try:
                path = self.trajectory_dir / "screenshot0.png"
                capture_page_screenshot(router.dialogs.wrap(page), path=str(path))
                screenshot_path = str(path)
            except DialogInterrupted:
                pass
        pages = list(context.pages)
        if page not in pages:
            raise RuntimeError("Cannot capture observation: current page is closed.")
        image_data_url = (
            LLMClient.encode_image(screenshot_path)
            if screenshot_path else ""
        )
        tabs = self._tab_states(context, page, router=router)
        try:
            title = "" if router.dialogs.pending_text() else router.dialogs.wrap(page).title()
        except (Exception, DialogInterrupted):
            title = ""
        # A dialog can arrive during a title read after the initial observation.
        if router.dialogs.pending_text():
            action_feedback = "\n".join(filter(None, (action_feedback, router.dialogs.pending_text())))
            image_data_url = ""
        observation_id = f"obs_{state.run_id[:8]}_{state.step:04d}"
        observation = BrowserObservation(
            observation_id=observation_id,
            step=state.step,
            page_id=self._page_id(page),
            url=clean_url(page.url),
            title=title,
            screenshot_path=screenshot_path,
            image_data_url=image_data_url,
            tabs=tabs,
            action_feedback=action_feedback,
        )
        state.browser = BrowserState(
            observation_id=observation_id,
            page_id=observation.page_id,
            url=observation.url,
            title=observation.title,
            screenshot_path=observation.screenshot_path,
            snapshot_path=observation.snapshot_path,
            tabs=[BrowserTabState(**tab) for tab in tabs],
        )
        return observation

    def _decide_action(
        self,
        *,
        compiler: ContextCompiler,
        static_prompt: str,
        state: TaskState,
        observation: BrowserObservation,
        store: EventStore,
        native_tools: list[dict[str, Any]],
    ) -> tuple[list[ToolAction], str, list[dict[str, Any]]]:
        compile_started = time.monotonic()
        compiled = compiler.compile(
            static_prompt=static_prompt,
            state=state,
            observation=observation,
            event_store=store,
            native_tools=native_tools,
        )
        if compiled.manifest.get("pressure_compaction"):
            logger.info("Context pressure compaction: step=%s tokens=%s -> %s threshold=%s; window reset to %s",
                         state.step, compiled.manifest["context_estimated_tokens_before"],
                         compiled.manifest["context_estimated_tokens"], compiled.manifest["context_threshold_tokens"],
                         compiled.manifest["compaction_window_step"])
        store.emit(
            "context.compiled",
            step=state.step,
            payload={**compiled.manifest, "duration_seconds": time.monotonic() - compile_started},
        )
        request_started = time.monotonic()
        response = self.llm_client.call(compiled.messages, tools=native_tools)
        request_duration = time.monotonic() - request_started
        if response is not None:
            state.prompt_tokens += response.prompt_tokens
            state.completion_tokens += response.completion_tokens
            from .context_budget import record_context_usage
            if compiler.context_threshold is not None:
                record_context_usage(compiled, state=state, response=response, tools=native_tools)
        if response is None or (not response.content and not response.tool_calls):
            return [], "", compiled.messages
        content = response.content.strip()
        calls = response.tool_calls
        # Native tool calls are parsed by the provider. Do not execute markup
        # returned as ordinary text: it can hide a misconfigured server parser.
        effective_calls = []
        observation_tools = {"snapshot", "find_pattern", "screenshot"}
        for call in calls:
            if (call.name in observation_tools and effective_calls
                    and effective_calls[-1].name == call.name):
                # Keep the last call (including its arguments and ID), so the
                # final observation and replayed tool/result pairs stay aligned.
                logger.info("Collapsed consecutive %s observation at step %d",
                             call.name, state.step)
                effective_calls[-1] = call
            else:
                effective_calls.append(call)
        default_observation = (
            bool(effective_calls)
            and not any(call.name in {"finished", "call_user"} for call in effective_calls)
            and (not effective_calls or effective_calls[-1].name not in {
                "snapshot", "find_pattern", "screenshot"
            })
        )
        if default_observation:
            effective_calls.append(LLMToolCall(
                id=f"auto_snapshot_{state.run_id[:8]}_{state.step}",
                name="snapshot",
                arguments="{}",
            ))
            logger.info("Appended default snapshot observation to step %d", state.step)
        tool_calls = []
        for call in effective_calls:
            saved_call = call.to_dict()
            saved_call["arguments"] = clean_tool_call_arguments(
                call.name, call.arguments
            )
            tool_calls.append(saved_call)
        history_content = content
        if tool_calls and not history_content:
            history_content = json.dumps(
                {"native_tool_calls": tool_calls}, ensure_ascii=False, sort_keys=True,
            )
        store.emit(
            "model.response",
            step=state.step,
            payload={
                "content": history_content,
                "duration_seconds": request_duration,
                "reasoning_content": response.reasoning_content,
                "tool_calls": tool_calls,
                "runtime_default_observation": "snapshot" if default_observation else None,
                "prompt_tokens": response.prompt_tokens,
                "completion_tokens": response.completion_tokens,
            },
        )
        actions = [
            parse_native_tool_call(
                call.name,
                call.arguments,
                thought=response.reasoning_content if index == 0 else None,
                tool_call_id=call.id,
                call_index=index,
            )
            for index, call in enumerate(effective_calls)
        ]
        parsed_actions = [action for action in actions if action is not None]
        batch_error = self._validate_sequential_batch(
            parsed_actions,
        )
        if len(parsed_actions) != len(effective_calls):
            batch_error = "At least one native tool call could not be parsed."
        if batch_error:
            logger.warning("Rejected native tool-call batch: %s", batch_error)
            for index, call in enumerate(effective_calls):
                store.emit(
                    "action.failed",
                    step=state.step,
                    payload={
                        "action_kind": f"native.{call.name}",
                        "action_args": {},
                        "ok": False,
                        "execution_result": {
                            "status": "error",
                            "value": None,
                            "error": batch_error,
                        },
                        "output": "",
                        "error": batch_error,
                        "artifacts": [],
                        "metadata": {},
                        "task_status": None,
                        "final_answer": "",
                        "tool_call_id": call.id,
                        "call_index": index,
                        "page_id": observation.page_id,
                        "url": observation.url,
                    },
                )
            parsed_actions = []
        return parsed_actions, content, compiled.messages

    @staticmethod
    def _validate_sequential_batch(
        actions: list[ToolAction]
    ) -> str:
        """Return an error for a batch that cannot be executed safely."""
        if not actions:
            return "The response did not contain a tool call."
        terminal_indexes = [
            index
            for index, action in enumerate(actions)
            if action.kind in {"task.finish", "task.call_user"}
        ]
        if terminal_indexes and terminal_indexes != [len(actions) - 1]:
            return "finished or call_user may appear only once and must be last."
        if not terminal_indexes and actions[-1].kind not in {
            "browser.snapshot", "browser.find_pattern", "browser.screenshot"
        }:
            return (
                "Adaptive observation mode requires the last tool call to be "
                "snapshot, find_pattern, or screenshot. No actions were executed. "
                "Resubmit the batch with an observation tool last."
            )
        return ""

    @staticmethod
    def _apply_outcome(
        state: TaskState, action: ToolAction, outcome: ActionOutcome
    ) -> None:
        if outcome.task_status:
            state.status = outcome.task_status
            state.error = ""
        if outcome.task_status == TaskStatus.WAITING_USER:
            state.final_answer = outcome.output
        if outcome.final_answer:
            state.final_answer = outcome.final_answer
        if not outcome.ok:
            state.error = outcome.error
        state.touch()
