"""Typed actions and execution routing for the unified browser cowork loop."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import subprocess
import time
import uuid
from urllib.parse import urlsplit
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from playwright._impl._sync_base import SyncBase, mapping as sync_mapping


from .browser import capture_page_screenshot
from .cmd_loop import (
    LocalCommandExecutor,
    changed_workspace_files,
    workspace_file_state,
)
from .redaction import redact_sensitive
from .document_review import review_document, review_options
from .dialogs import DialogInterrupted, DialogManager
from .context_compiler import BrowserObservation
from .executor import _convert_model_coordinates, execute_action, screenshot_geometry
from .plan_store import PlanStore
from .runtime_state import TaskState, TaskStatus
from .snapshot import SNAPSHOT_REF_ATTRIBUTE, SNAPSHOT_SCRIPT, render_snapshot_nodes
from .url_cleaner import clean_url

logger = logging.getLogger(__name__)


_BROWSER_CODE_TIMEOUT_SECONDS = 60.0
_REVIEW_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
_REVIEW_DOCUMENT_SUFFIXES = {".pdf", ".doc", ".docx", ".ppt", ".pptx"}
_REVIEW_TEXT_SUFFIXES = {
    ".csv", ".ini", ".json", ".jsonl", ".log", ".md", ".text", ".toml",
    ".tsv", ".txt", ".xml", ".yaml", ".yml",
}
_SNAPSHOT_REF_ATTRIBUTE = SNAPSHOT_REF_ATTRIBUTE
_SNAPSHOT_DEPTH = 5
_SNAPSHOT_TIMEOUT_SECONDS = 3.0
_SNAPSHOT_FRAME_TIMEOUT_SECONDS = 1.0


@dataclass(frozen=True)
class ToolAction:
    kind: str
    args: dict[str, Any]
    raw: str
    thought: Optional[str] = None
    tool_call_id: Optional[str] = None
    call_index: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "kind": self.kind,
            "args": self.args,
            "raw": self.raw,
            "thought": self.thought,
        }
        if self.tool_call_id is not None:
            payload["tool_call_id"] = self.tool_call_id
        if self.call_index is not None:
            payload["call_index"] = self.call_index
        return redact_sensitive(payload)


@dataclass
class ActionOutcome:
    ok: bool
    products: list[dict[str, Any]] = field(default_factory=list)
    tool_message_content: list[dict[str, Any]] = field(default_factory=list)
    output: str = ""
    error: str = ""
    artifacts: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    task_status: Optional[str] = None
    final_answer: str = ""

    def execution_result(self) -> dict[str, Any]:
        """Return the typed value consumed by the context compiler."""
        if self.ok:
            return {
                "status": "success",
                "value": self.products or None,
                "error": None,
            }
        message = self.error.strip() or "Action execution failed."
        if self.output.strip():
            message += "\n" + self.output.strip()
        return {"status": "error", "value": None, "error": message}

    def to_event_payload(self, action: ToolAction) -> dict[str, Any]:
        payload = {
            "action_kind": action.kind,
            "action_args": action.args,
            "ok": self.ok,
            "execution_result": self.execution_result(),
            # review_file content is replayed directly in the native tool
            # message. It deliberately stays outside execution_result.value so
            # it is never rendered as an action_product.
            "tool_message_content": self.tool_message_content,
            # Compatibility fields for existing result consumers. Prompt
            # compilation reads execution_result instead.
            "output": self.output,
            "error": self.error,
            "artifacts": self.artifacts,
            "metadata": self.metadata,
            "task_status": self.task_status,
            "final_answer": self.final_answer,
        }
        if action.tool_call_id is not None:
            payload["tool_call_id"] = action.tool_call_id
        if action.call_index is not None:
            payload["call_index"] = action.call_index
        # Outcomes are persisted in TaskState and become action products on
        # the next turn. Redact this copy only; execution used the untouched
        # ToolAction and raw outcome above.
        return redact_sensitive(payload)


def parse_native_tool_call(
    name: str,
    arguments: str | dict[str, Any],
    *,
    thought: Optional[str] = None,
    tool_call_id: Optional[str] = None,
    call_index: Optional[int] = None,
) -> Optional[ToolAction]:
    """Convert one native function call into the runtime's typed action."""
    try:
        values = json.loads(arguments) if isinstance(arguments, str) else arguments
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(values, dict):
        return None

    tool_name = name.strip().lower()
    try:
        if tool_name in {"click", "double_click", "triple_click"}:
            point = _native_point(values["point"])
            kind = {
                "click": "gui.click",
                "double_click": "gui.doubleclick",
                "triple_click": "gui.tripleclick",
            }[tool_name]
            args = {"info": point}
        elif tool_name == "type":
            content = values["content"]
            if not isinstance(content, str):
                return None
            args = {"info": {"content": content}}
            kind = "gui.type"
        elif tool_name == "long_press":
            args = {"info": {
                "point": _native_point(values["point"]),
                "duration": float(values["duration"]),
            }}
            kind = "gui.longpress"
        elif tool_name == "drag":
            args = {"info": {
                "start": _native_point(values["start"]),
                "end": _native_point(values["end"]),
            }}
            kind = "gui.drag"
        elif tool_name == "scroll":
            direction = str(values["direction"]).lower()
            if direction not in {"up", "down", "left", "right"}:
                return None
            pixels = values["pixels"]
            if (
                not isinstance(pixels, int)
                or isinstance(pixels, bool)
                or pixels < 1
            ):
                return None
            repeat = values.get("repeat", 1)
            if (
                not isinstance(repeat, int)
                or isinstance(repeat, bool)
                or not 1 <= repeat <= 20
            ):
                return None
            args = {"info": {
                "number": "WINDOW",
                "content": direction,
                "point": (0, 0),
                "pixels": pixels,
                "repeat": repeat,
            }}
            if "point" in values:
                args["info"]["point"] = _native_point(values["point"])
                # Preserve the legacy (0, 0) center sentinel while allowing an explicit origin.
                args["info"]["point_explicit"] = True
            kind = "gui.scroll"
        elif tool_name == "hotkey":
            keys = values["keys"]
            repeat = values["repeat"]
            if (
                not isinstance(keys, list)
                or not keys
                or not all(isinstance(key, str) and key for key in keys)
                or not isinstance(repeat, int)
                or isinstance(repeat, bool)
                or repeat < 1
            ):
                return None
            args = {"info": {"keys": tuple(keys), "repeat": repeat}}
            kind = "gui.hotkey"
        elif tool_name == "wait":
            if values:
                return None
            args = {"info": {}}
            kind = "gui.wait"
        elif tool_name == "tab_select":
            index = values["index"]
            if not isinstance(index, int) or isinstance(index, bool) or index < 0:
                return None
            args = {"index": index}
            kind = "browser.tab_select"
        elif tool_name == "tab_close":
            if values:
                return None
            args = {}
            kind = "browser.tab_close"
        elif tool_name == "save_as_pdf":
            filename = values["filename"]
            if not isinstance(filename, str) or not filename.strip():
                return None
            args = {"filename": filename.strip()}
            kind = "browser.save_as_pdf"
        elif tool_name == "press_back":
            if values:
                return None
            args = {}
            kind = "browser.press_back"
        elif tool_name == "upload":
            filenames = values["filenames"]
            if (
                not isinstance(filenames, list)
                or not filenames
                or not all(
                    isinstance(filename, str) and filename.strip()
                    for filename in filenames
                )
            ):
                return None
            args = {
                "point": _native_point(values["point"]),
                "filenames": [filename.strip() for filename in filenames],
            }
            kind = "browser.upload"
        elif tool_name == "select_dropdown":
            ref = values["ref"]
            val = values["val"]
            if not isinstance(ref, str) or not ref.strip() or not isinstance(val, str):
                return None
            args = {"ref": ref.strip(), "val": val}
            kind = "browser.select_dropdown"
        elif tool_name == "screenshot":
            if values:
                return None
            args = {}
            kind = "browser.screenshot"
        elif tool_name == "snapshot":
            if set(values) - {"ref"}:
                return None
            args = {}
            ref = values.get("ref")
            if ref is not None and ref != "":
                if not isinstance(ref, str) or not re.fullmatch(r"e\d+", ref):
                    return None
                args["ref"] = ref
            kind = "browser.snapshot"
        elif tool_name == "handle_dialog":
            if set(values) - {"id", "accept", "prompt_text"}:
                return None
            if not isinstance(values.get("id"), str) or not re.fullmatch(r"d\d+", values["id"]):
                return None
            if not isinstance(values.get("accept"), bool):
                return None
            if values.get("prompt_text") is not None and not isinstance(values["prompt_text"], str):
                return None
            args = dict(values)
            kind = "browser.handle_dialog"
        elif tool_name == "find_pattern":
            regex = values["regex"]
            if not isinstance(regex, str) or not regex:
                return None
            args = {"regex": regex}
            kind = "browser.find_pattern"
        elif tool_name == "launch":
            url = values["url"]
            if not isinstance(url, str) or not url.strip():
                return None
            cleaned_url = clean_url(url.strip())
            values = {**values, "url": cleaned_url}
            args = {"url": cleaned_url}
            kind = "browser.launch"
        elif tool_name == "browser_code":
            args = _browser_code_args(
                values["code"], values
            )
            kind = "browser.code"
        elif tool_name == "command":
            command = values["cmd"]
            if not isinstance(command, str) or not command.strip():
                return None
            args = {"command": command.strip()}
            kind = "cli.command"
        elif tool_name == "review_file":
            file_name = values["file_name"]
            if not isinstance(file_name, str) or not file_name.strip():
                return None
            review_options(values)
            args = {"file_name": file_name.strip(),
                    **{key: values[key] for key in ("pages", "mode") if key in values}}
            kind = "file.review"
        elif tool_name in {"create_plan", "update_plan"}:
            args = dict(values)
            kind = (
                "task.create_plan"
                if tool_name == "create_plan"
                else "task.update_plan"
            )
        elif tool_name in {"call_user", "finished"}:
            args = {"content": str(values["content"])}
            kind = "task.call_user" if tool_name == "call_user" else "task.finish"
        else:
            return None
    except (KeyError, TypeError, ValueError):
        return None

    raw = json.dumps(
        {"name": tool_name, "arguments": values},
        ensure_ascii=False,
        sort_keys=True,
    )
    return ToolAction(
        kind=kind,
        args=args,
        raw=raw,
        thought=thought,
        tool_call_id=tool_call_id,
        call_index=call_index,
    )


def _native_point(value: Any) -> tuple[float | int, float | int]:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in value)
    ):
        raise ValueError("point must contain exactly two numbers")
    return value[0], value[1]


def _browser_code_args(code: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if "frame" in arguments:
        raise ValueError(
            "BrowserCode no longer accepts frame. page is always the top-level Page; "
            "use page.frame_locator(...) inside code for iframe interactions."
        )
    return {"code": str(code)}


class ActionRouter:
    """Execute typed actions against one shared browser session and workspace."""

    def __init__(
        self,
        *,
        workspace: str | Path,
        session_name: str,
        command_timeout: int,
        max_output_chars: int,
        window_width: int,
        window_height: int,
        coordinate_norm: int,
        coordinate_mode: str,
        platform: str,
        open_links_in_new_tab: bool,
        allow_code: bool = True,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.command_executor = LocalCommandExecutor(
            workspace=self.workspace,
            session_name=session_name,
            timeout=command_timeout,
            max_output_chars=max_output_chars,
        )
        self.window_width = window_width
        self.window_height = window_height
        self.coordinate_norm = coordinate_norm
        self.coordinate_mode = coordinate_mode
        self.platform = platform
        self.open_links_in_new_tab = open_links_in_new_tab
        self.allow_code = allow_code
        self.max_output_chars = max_output_chars
        self.command_timeout = command_timeout
        self.dialogs = DialogManager()

    def _limit_output(self, value: str) -> str:
        if self.max_output_chars is None or self.max_output_chars <= 0:
            return value
        if len(value) <= self.max_output_chars:
            return value
        suffix = "\n... too long to show"
        keep = max(0, self.max_output_chars - len(suffix))
        return value[:keep].rstrip() + suffix

    def _snapshot_text(
        self, page: Any, *, depth: int | None, limit_output: bool = True,
        ref: Optional[str] = None,
    ) -> str:
        """Capture frames within one shared deadline, including context waits."""
        self.dialogs.attach(getattr(page, "context", None))
        pending = self.dialogs.pending_text()
        if pending:
            return pending
        deadline = time.monotonic() + _SNAPSHOT_TIMEOUT_SECONDS
        frame_deadline = deadline

        def call(method, *args, **kwargs):
            remaining = min(deadline, frame_deadline) - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError("Snapshot deadline reached")
            owner = getattr(method, "__self__", None)
            if isinstance(owner, SyncBase):
                # evaluate/evaluate_all do not honor Playwright's default timeout.
                # Use its existing event loop; never put sync Playwright on a thread.
                pending = getattr(owner._impl_obj, method.__name__)(*args, **kwargs)
                result = owner._sync(self.dialogs.run(pending, timeout=remaining))
                return sync_mapping.from_maybe_impl(result)
            return method(*args, **kwargs)  # Non-Playwright test doubles.

        sections: list[str] = []
        has_content = False
        next_ref = 1
        frames = list(getattr(page, "frames", []) or []) or [page]
        # Lazy iframes can be attached with no document or execution context.
        # Keep about:blank/srcdoc frames: those can contain usable controls.
        targets = [(i, f) for i, f in enumerate(frames)
                   if i == 0 or getattr(f, "url", None) != ""]
        unavailable = len(frames) - len(targets)
        captured: dict[int, dict[str, Any]] = {}
        frame_info: dict[int, dict[str, Any]] = {}

        def frame_key(frame):
            return getattr(frame, "_impl_obj", frame)

        frame_indexes = {frame_key(frame): index for index, frame in enumerate(frames)}

        def ancestors_of(frame):
            chain = []
            while getattr(frame, "parent_frame", None) is not None:
                frame = frame.parent_frame
                chain.append(frame)
            return chain

        def describe_frame(frame_index, frame):
            if frame_index in frame_info:
                return frame_info[frame_index]
            if frame_index == 0:
                info = {"index": 0, "heading": "### Main frame [frame_id=0]",
                        "owner_ref": None, "hidden": False}
                frame_info[0] = info
                return info
            parent = frame.parent_frame
            parent_index = frame_indexes[frame_key(parent)]
            parent_info = describe_frame(parent_index, parent)
            info = {"index": frame_index, "parent_index": parent_index,
                    "heading": f"### Frame {frame_index} [parent_frame_id={parent_index}]",
                    "hidden": parent_info["hidden"]}
            if info["hidden"]:
                frame_info[frame_index] = info
                return info
            owner = call(frame.frame_element)
            try:
                data = call(owner.evaluate, """el => ({
                    ref: el.getAttribute('data-browser-venus-ref'),
                    hidden: !!el.closest('[aria-hidden="true"], [inert]')
                })""")
                info["owner_ref"] = data["ref"]
                info["hidden"] = data["hidden"] or not call(owner.is_visible)
            finally:
                call(owner.dispose)
            # The parent snapshot also filters occlusion and semantic visibility.
            # Do not publish a child whose owner was absent from that subtree.
            if parent_index in captured and data["ref"] not in captured[parent_index]["owner_refs"]:
                info["hidden"] = True
            frame_info[frame_index] = info
            return info

        # Parent refs must exist before their children are captured. Rendering
        # order comes from the parent DOM, not page.frames attachment order.
        targets.sort(key=lambda item: 0 if item[0] == 0 else len(ancestors_of(item[1])))
        root_index = 0
        if ref is not None:
            if not re.fullmatch(r"e\d+", ref):
                raise ValueError("Snapshot ref must be an observed e-number, e.g. e12.")
            selector = f'[{_SNAPSHOT_REF_ATTRIBUTE}="{ref}"]'
            matches = []
            for frame_index, frame in targets:
                candidate = frame.locator(selector)
                for index in range(call(candidate.count)):
                    matches.append((frame_index, frame, candidate.nth(index)))
            if not matches:
                sections.append(
                    f"### Snapshot fallback: ref {ref} matched 0 elements. "
                    "Returning a fresh full-page snapshot (snapshot({}))."
                )
                # Continue with the original frame set and deadline, just as snapshot().
                ref = None
            else:
                if len(matches) != 1:
                    raise ValueError(
                        f"Snapshot ref {ref} matched {len(matches)} elements; "
                        "refresh the snapshot and use a current unique ref. No whole-page fallback."
                    )
                frame_index, frame, candidate = matches[0]
                if not call(candidate.is_visible):
                    raise ValueError(f"Snapshot ref {ref} is not visible; refresh the snapshot.")
                # Preserve existing refs and allocate above every loaded frame's maximum.
                for _, current_frame in targets:
                    maximum = call(
                        current_frame.locator(f'[{_SNAPSHOT_REF_ATTRIBUTE}]').evaluate_all,
                        """elements => elements.reduce((maximum, el) => {
                            const value = el.getAttribute('data-browser-venus-ref') || '';
                            return /^e\\d+$/.test(value) ? Math.max(maximum, Number(value.slice(1))) : maximum;
                        }, 0)""",
                    )
                    next_ref = max(next_ref, int(maximum) + 1)
                root_index = frame_index
                root_key = frame_key(frame)
                targets = [(index, current) for index, current in targets
                           if index == root_index or any(frame_key(parent) == root_key
                                                         for parent in ancestors_of(current))]
                sections.append(f"### Scope: [ref={ref}] (element subtree in its owning frame)")

        for frame_index, frame in targets:
            frame_deadline = min(deadline, time.monotonic() + (
                _SNAPSHOT_FRAME_TIMEOUT_SECONDS if frame_index else _SNAPSHOT_TIMEOUT_SECONDS
            ))
            try:
                if frame_index != root_index:
                    parent_index = frame_indexes[frame_key(frame.parent_frame)]
                    if parent_index not in captured or not captured[parent_index]["owner_refs"]:
                        if ref is None:
                            call(frame.locator(f'[{_SNAPSHOT_REF_ATTRIBUTE}]').evaluate_all,
                                 "elements => elements.forEach(el => el.removeAttribute('data-browser-venus-ref'))")
                        continue
                info = describe_frame(frame_index, frame)
                if info["hidden"]:
                    if frame_index == root_index and ref is not None:
                        raise ValueError(f"Snapshot ref {ref} belongs to a hidden frame.")
                    if ref is None:
                        call(frame.locator(f'[{_SNAPSHOT_REF_ATTRIBUTE}]').evaluate_all,
                             "elements => elements.forEach(el => el.removeAttribute('data-browser-venus-ref'))")
                    continue
                result = call(
                    frame.evaluate, SNAPSHOT_SCRIPT,
                    {"start": next_ref, "attribute": _SNAPSHOT_REF_ATTRIBUTE,
                     "scopeRef": ref if frame_index == root_index else None,
                     "preserveRefs": ref is not None},
                )
                if not isinstance(result, dict) or not isinstance(result.get("nodes"), list):
                    raise ValueError("Invalid semantic snapshot result.")
                next_ref = int(result["next"])
                def owner_refs(nodes):
                    refs = set()
                    for node in nodes:
                        if node.get("role") == "iframe":
                            refs.add(node.get("ref"))
                        refs.update(owner_refs(node.get("children", [])))
                    return refs

                captured[frame_index] = {**info, "nodes": result["nodes"],
                                         "owner_refs": owner_refs(result["nodes"])}
                has_content = has_content or bool(result["nodes"])
            except asyncio.TimeoutError:
                if ref is not None or frame_index == 0 or not has_content:
                    raise asyncio.TimeoutError(
                        f"Snapshot timed out (overall limit {_SNAPSHOT_TIMEOUT_SECONDS:g}s)."
                    ) from None
                sections.append(
                    f"### Incomplete snapshot: frame {frame_index} timed out; "
                    "remaining frames were not inspected. Previously captured content follows above."
                )
                # A cancelled evaluation can still finish in the browser. Do not
                # allocate overlapping refs to later frames after an unknown result.
                break
            except Exception as error:
                if ref is not None or frame_index == 0:
                    raise RuntimeError(f"Could not capture semantic snapshot: {error}") from error
                sections.append(f"### Frame {frame_index}: snapshot unavailable")
                continue
        if not has_content:
            raise RuntimeError("Accessibility snapshot was empty.")
        if unavailable and ref is None:
            sections.append(f"### Incomplete snapshot: {unavailable} unloaded frame(s) skipped.")
        root = captured[root_index]
        documents = {record["owner_ref"]: record for index, record in captured.items()
                     if index != root_index}
        tree = render_snapshot_nodes(root["nodes"], depth, frame_documents=documents)
        heading = root["heading"]
        # Scope marker precedes the tree; incomplete-capture notices follow it.
        prefixes = ("### Scope:", "### Snapshot fallback:")
        before = [section for section in sections if section.startswith(prefixes)]
        after = [section for section in sections if not section.startswith(prefixes)]
        snapshot = "\n\n".join([*before, heading + "\n" + tree, *after]).strip()
        return self._limit_output(snapshot) if limit_output else snapshot

    def capture_page_snapshot(
        self, page: Any, *, ref: Optional[str] = None
    ) -> ActionOutcome:
        try:
            snapshot = self._snapshot_text(page, depth=_SNAPSHOT_DEPTH, ref=ref)
        except DialogInterrupted:
            snapshot = self.dialogs.pending_text()
        except asyncio.TimeoutError:
            return ActionOutcome(
                ok=False,
                error=f"Snapshot timed out (overall limit {_SNAPSHOT_TIMEOUT_SECONDS:g}s).",
                metadata={"timed_out": True, "timeout_seconds": _SNAPSHOT_TIMEOUT_SECONDS},
            )
        except Exception as error:
            return ActionOutcome(ok=False, error=str(error))
        return ActionOutcome(
            ok=True,
            products=[{"type": "text", "text": snapshot}],
            output=snapshot,
            metadata={"snapshot_depth": _SNAPSHOT_DEPTH, "snapshot_ref": ref,
                      "timeout_seconds": _SNAPSHOT_TIMEOUT_SECONDS},
        )

    def execute(
        self,
        action: ToolAction,
        *,
        page: Any,
        observation: BrowserObservation,
        state: TaskState,
    ) -> ActionOutcome:
        try:
            if action.kind in {"cli.command", "browser.code"} and not self.allow_code:
                return ActionOutcome(ok=False, error="Local code execution is disabled.")
            self.dialogs.attach(getattr(page, "context", None))
            pending = self.dialogs.pending_text()
            if pending and (action.kind.startswith("gui.") or action.kind.startswith("browser.")):
                if action.kind not in {"browser.handle_dialog", "browser.snapshot", "browser.find_pattern", "browser.screenshot"}:
                    return ActionOutcome(ok=False, error="Handle the pending dialog before further page actions.", output=pending)
                if action.kind in {"browser.find_pattern", "browser.screenshot"}:
                    return self.capture_page_snapshot(page)
            if action.kind.startswith("gui."):
                return self._execute_gui(action, self.dialogs.wrap(page))
            if action.kind == "cli.command":
                return self._execute_command(action)
            if action.kind == "file.review":
                return self._execute_review_file(action)
            if action.kind.startswith("browser.") and action.kind != "browser.code":
                target = page if action.kind in {"browser.handle_dialog", "browser.snapshot", "browser.find_pattern", "browser.screenshot"} else self.dialogs.wrap(page)
                return self._execute_browser_tool(action, target)
            if action.kind == "browser.code":
                return self._execute_browser_code(action, page)
            if action.kind == "task.note":
                content = str(action.args.get("content", ""))
                state.add_note(content)
                return ActionOutcome(ok=True)
            if action.kind in {"task.create_plan", "task.update_plan"}:
                return self._execute_plan(action)
            if action.kind == "task.call_user":
                content = str(action.args.get("content", ""))
                return ActionOutcome(
                    ok=True,
                    products=[{"type": "text", "text": content}],
                    output=content,
                    task_status=TaskStatus.WAITING_USER,
                )
            if action.kind == "task.finish":
                content = str(action.args.get("content", ""))
                return ActionOutcome(
                    ok=True,
                    products=[{"type": "text", "text": content}],
                    output=content,
                    task_status=TaskStatus.COMPLETED,
                    final_answer=content,
                )
            return ActionOutcome(ok=False, error=f"Unsupported action kind: {action.kind}")
        except DialogInterrupted:
            output = (self.dialogs.pending_text() + "\n\nAction interrupted by a browser dialog. "
                      "The triggering browser action may continue after handle_dialog. "
                      "Remaining Python statements were cancelled; inspect the page before continuing. "
                      "Do not repeat the triggering action.")
            return ActionOutcome(ok=True, output=output, products=[{"type": "text", "text": output}],
                                 metadata={"interrupted_by_dialog": True})
        except Exception as error:
            return ActionOutcome(ok=False, error=str(error).strip() or repr(error))

    def _execute_plan(self, action: ToolAction) -> ActionOutcome:
        """Return compact committed changes, including allocated IDs and ancestors."""
        store = PlanStore(self.workspace)
        creating = action.kind == "task.create_plan"
        before = None
        if creating:
            plan = store.create(action.args)
        else:
            if set(action.args) != {"operations"}:
                raise ValueError("update_plan requires only an operations array.")
            before = store.read()
            plan = store.update(action.args["operations"])
        return ActionOutcome(
            ok=True,
            products=[{"type": "json", "value": PlanStore.changes(before, plan)}],
            metadata={"plan_operation": "created" if creating else "updated",
                      "plan_revision": plan["revision"]},
        )

    def _execute_review_file(self, action: ToolAction) -> ActionOutcome:
        """Return a workspace file as direct native-tool message content."""
        try:
            mode, pages = review_options(action.args)
        except ValueError as error:
            return ActionOutcome(ok=False, error=str(error))
        raw_name = str(action.args.get("file_name", "")).strip()
        if not raw_name:
            return ActionOutcome(ok=False, error="file_name is required.")
        requested = Path(raw_name).expanduser()
        if not requested.is_absolute():
            requested = self.workspace / requested
        try:
            path = requested.resolve(strict=True)
            relative = path.relative_to(self.workspace)
        except FileNotFoundError:
            return ActionOutcome(ok=False, error=f"File does not exist: {raw_name}")
        except ValueError:
            return ActionOutcome(
                ok=False,
                error="review_file may only read files inside the task workspace.",
            )
        if not path.is_file():
            return ActionOutcome(ok=False, error=f"Not a regular file: {raw_name}")
        cursor = self.workspace
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return ActionOutcome(
                    ok=False,
                    error="review_file refuses symbolic links.",
                )

        suffix = path.suffix.lower()
        if pages is not None and suffix not in _REVIEW_DOCUMENT_SUFFIXES:
            return ActionOutcome(ok=False, error="pages applies only to PDF/Office documents.")
        if ((suffix in _REVIEW_IMAGE_SUFFIXES and mode == "text")
                or (suffix in _REVIEW_TEXT_SUFFIXES and mode == "image")):
            return ActionOutcome(ok=False, error="Requested mode is incompatible with this file type.")
        header = (
            f"Reviewed file: {path}\n"
            f"size_bytes={path.stat().st_size}\n"
            f"sha256={self._file_sha256(path)}"
        )
        if suffix in _REVIEW_IMAGE_SUFFIXES:
            return ActionOutcome(
                ok=True,
                tool_message_content=[
                    {"type": "text", "text": header},
                    {"type": "image", "path": str(relative)},
                ],
                metadata={"review_type": "image", "file_name": str(path)},
            )
        if suffix in _REVIEW_TEXT_SUFFIXES:
            try:
                text = path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError as error:
                return ActionOutcome(
                    ok=False,
                    error=f"Text file is not valid UTF-8: {path} ({error})",
                )
            except OSError as error:
                return ActionOutcome(ok=False, error=f"Could not read {path}: {error}")
            message = f"{header}\n\n{text}"
            return ActionOutcome(
                ok=True,
                tool_message_content=[{
                    "type": "text",
                    "text": message,
                }],
                metadata={
                    "review_type": "text",
                    "file_name": str(path),
                    "characters": len(text),
                    "truncated": False,
                },
            )
        if suffix in _REVIEW_DOCUMENT_SUFFIXES:
            try:
                content, metadata = review_document(
                    path, self.workspace, digest=self._file_sha256(path)[:20],
                    header=header, mode=mode, pages=pages,
                    timeout=max(120, self.command_timeout),
                )
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                return ActionOutcome(ok=False, error=str(error))
            return ActionOutcome(ok=True, tool_message_content=content, metadata=metadata)
        supported = sorted(
            _REVIEW_IMAGE_SUFFIXES
            | _REVIEW_DOCUMENT_SUFFIXES
            | _REVIEW_TEXT_SUFFIXES
        )
        return ActionOutcome(
            ok=False,
            error=(
                f"Unsupported review_file type {suffix or '(no extension)'}. "
                f"Supported extensions: {', '.join(supported)}"
            ),
        )

    @staticmethod
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()


    def _execute_gui(self, action: ToolAction, page: Any) -> ActionOutcome:
        action_key = action.kind.split(".", 1)[1]
        _, is_select_click, info = execute_action(
            action_key,
            action.args.get("info"),
            page,
            self.window_width,
            self.window_height,
            self.coordinate_norm,
            coordinate_mode=self.coordinate_mode,
            platform=self.platform,
            open_links_in_new_tab=self.open_links_in_new_tab,
        )
        metadata: dict[str, Any] = {"executor_info": info}
        if is_select_click:
            metadata["select"] = is_select_click
        if action_key == "geturl" and isinstance(info, dict):
            url = clean_url(info.get("url", ""))
            return ActionOutcome(
                ok=True,
                products=[{"type": "text", "text": url}],
                output=url,
                metadata=metadata,
            )
        return ActionOutcome(ok=True, metadata=metadata)

    def _execute_browser_tool(
        self, action: ToolAction, page: Any
    ) -> ActionOutcome:
        tool_name = action.kind.split(".", 1)[1]
        if tool_name == "handle_dialog":
            self.dialogs.handle(page, **action.args)
            output = f"Dialog {action.args['id']} {'accepted' if action.args['accept'] else 'dismissed'}."
            pending = self.dialogs.pending_text()
            if pending:
                output += "\n" + pending
            return ActionOutcome(ok=True, output=output, products=[{"type": "text", "text": output}])
        if tool_name == "tab_select":
            index = int(action.args["index"])
            pages = list(page.context.pages)
            if index < 0 or index >= len(pages):
                return ActionOutcome(
                    ok=False,
                    error=f"Tab index {index} is out of range (0..{len(pages) - 1}).",
                )
            pages[index].bring_to_front()
            return ActionOutcome(
                ok=True,
                metadata={"active_page_index": index},
            )
        if tool_name == "tab_close":
            pages = list(page.context.pages)
            if len(pages) <= 1:
                return ActionOutcome(
                    ok=False, error="Cannot close the only open browser tab."
                )
            try:
                current_index = pages.index(page)
            except ValueError:
                return ActionOutcome(
                    ok=False, error="The current browser tab is already closed."
                )
            next_index = max(0, current_index - 1)
            page.close()
            remaining = list(page.context.pages)
            target = remaining[min(next_index, len(remaining) - 1)]
            target.bring_to_front()
            return ActionOutcome(
                ok=True,
                metadata={"active_page_index": remaining.index(target)},
            )
        if tool_name == "save_as_pdf":
            filename = str(action.args["filename"])
            relative = Path(filename)
            if relative.is_absolute():
                return ActionOutcome(
                    ok=False, error="PDF filename must be workspace-relative."
                )
            if relative.suffix.lower() != ".pdf":
                relative = relative.with_suffix(".pdf")
            target = (self.workspace / relative).resolve()
            try:
                target.relative_to(self.workspace)
            except ValueError:
                return ActionOutcome(
                    ok=False, error="PDF filename must stay inside the workspace."
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            page.pdf(
                path=str(target),
                format="A3",
                landscape=True,
                scale=0.8,
                print_background=True,
                prefer_css_page_size=False,
                margin={"top": "8mm", "bottom": "8mm", "left": "8mm", "right": "8mm"},
            )
            artifact = str(target.relative_to(self.workspace))
            return ActionOutcome(
                ok=True,
                products=[{"type": "file", "path": artifact}],
                output=artifact,
                artifacts=[artifact],
            )
        if tool_name == "press_back":
            page.go_back(wait_until="domcontentloaded", timeout=60_000)
            return ActionOutcome(ok=True)
        if tool_name == "upload":
            paths: list[str] = []
            for filename in action.args["filenames"]:
                candidate = Path(str(filename))
                target = (
                    candidate.resolve()
                    if candidate.is_absolute()
                    else (self.workspace / candidate).resolve()
                )
                try:
                    target.relative_to(self.workspace)
                except ValueError:
                    return ActionOutcome(
                        ok=False,
                        error=f"Upload file must stay inside the workspace: {filename}",
                    )
                if not target.is_file() or target.is_symlink():
                    return ActionOutcome(
                        ok=False, error=f"Upload file does not exist: {filename}"
                    )
                paths.append(str(target))
            point = action.args["point"]
            width, height, image_width, image_height = screenshot_geometry(page)
            click_x, click_y, _ = _convert_model_coordinates(
                point[0],
                point[1],
                coordinate_mode=self.coordinate_mode,
                coordinate_norm=self.coordinate_norm,
                image_width=image_width,
                image_height=image_height,
                viewport_width=width,
                viewport_height=height,
            )
            logger.info(
                "Upload click at viewport=(%s, %s), model=%s, viewport_size=%s",
                click_x, click_y, point, (width, height),
            )
            with page.expect_file_chooser(timeout=30_000) as chooser_info:
                page.mouse.click(click_x, click_y)
            chooser_info.value.set_files(paths)
            output = f"Uploaded {len(paths)} file(s)."
            return ActionOutcome(
                ok=True,
                products=[{"type": "text", "text": output}],
                output=output,
            )
        if tool_name == "select_dropdown":
            return self._select_dropdown(
                page,
                ref=str(action.args["ref"]),
                value=str(action.args["val"]),
            )
        if tool_name == "screenshot":
            page = self.dialogs.wrap(page)
            path = self.workspace / "observations" / f"screenshot-{uuid.uuid4().hex}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            capture_page_screenshot(page, path=str(path))
            relative_path = str(path.relative_to(self.workspace))
            return ActionOutcome(
                ok=True,
                products=[{"type": "image", "path": relative_path}],
                output="Fresh screenshot captured after preceding actions.",
            )
        if tool_name == "snapshot":
            return self.capture_page_snapshot(page, ref=action.args.get("ref"))
        if tool_name == "find_pattern":
            return self._find_pattern(
                page, regex=str(action.args["regex"])
            )
        if tool_name == "launch":
            url = str(action.args["url"])
            if urlsplit(url).scheme.lower() not in {"http", "https"}:
                return ActionOutcome(ok=False, error="Only HTTP and HTTPS URLs are supported.")
            target_page = page.context.new_page()
            try:
                target_page.goto(
                    url, timeout=60_000, wait_until="domcontentloaded"
                )
                target_page.bring_to_front()
            except Exception:
                try:
                    target_page.close()
                except Exception:
                    pass
                raise
            pages = list(page.context.pages)
            index = pages.index(target_page)
            return ActionOutcome(
                ok=True,
                metadata={"active_page_index": index},
            )
        return ActionOutcome(
            ok=False, error=f"Unsupported browser tool: {tool_name}"
        )

    def _find_pattern(self, page: Any, *, regex: str) -> ActionOutcome:
        if self.dialogs.pending_text():
            return self.capture_page_snapshot(page)
        try:
            pattern = re.compile(regex, re.IGNORECASE)
        except re.error as error:
            return ActionOutcome(ok=False, error=f"Invalid regular expression: {error}")
        try:
            snapshot = self._snapshot_text(
                page, depth=None, limit_output=False
            )
        except Exception as error:
            return ActionOutcome(ok=False, error=str(error))

        lines = snapshot.splitlines()
        # Each line represents one node. Include its frame and ancestors, not a
        # second element list or unrelated neighboring rows from another frame.
        contexts: dict[int, list[int]] = {}
        ancestors: list[tuple[int, int]] = []
        for index, line in enumerate(lines):
            stripped = line.lstrip()
            indentation = len(line) - len(stripped)
            is_heading = stripped.startswith("### ")
            if is_heading or stripped.startswith("- "):
                # A frame header and its root nodes have the same indentation;
                # retain the header until leaving that frame's owner subtree.
                rank = 2 * indentation + (0 if is_heading else 1)
                while ancestors and ancestors[-1][0] >= rank:
                    ancestors.pop()
                if not is_heading:
                    contexts[index] = [ancestor for _, ancestor in ancestors]
                ancestors.append((rank, index))
        matching_indexes = [index for index in contexts if pattern.search(lines[index])]
        if not matching_indexes:
            output = f"No matches found for {json.dumps(regex, ensure_ascii=False)}."
        else:
            selected: set[int] = set()
            for index in matching_indexes[:50]:
                selected.add(index)
                selected.update(contexts[index])
            output = (
                f"### Matches for {json.dumps(regex, ensure_ascii=False)}\n"
                + "\n".join(lines[index] for index in sorted(selected))
            )
            if len(matching_indexes) > 50:
                output += f"\n... {len(matching_indexes) - 50} more matches"
            output = self._limit_output(output)
        return ActionOutcome(
            ok=True,
            products=[{"type": "text", "text": output}],
            output=output,
            metadata={"match_count": len(matching_indexes)},
        )

    def _select_dropdown(self, page: Any, *, ref: str, value: str) -> ActionOutcome:
        if re.fullmatch(r"e\d+", ref):
            selector = f'[{_SNAPSHOT_REF_ATTRIBUTE}="{ref}"]'
        elif ref.startswith("select-"):
            selector = f'[data-browser-venus-select-id="{ref}"]'
        else:
            selector = ref

        matches: list[Any] = []
        frames = list(getattr(page, "frames", []) or [])
        if not frames:
            frames = [page]
        try:
            for frame in frames:
                locator = frame.locator(selector)
                count = locator.count()
                matches.extend(locator.nth(index) for index in range(count))
        except Exception as error:
            return ActionOutcome(ok=False, error=f"Invalid dropdown selector: {error}")
        if not matches:
            return ActionOutcome(
                ok=False,
                error=f"No dropdown found for current ref or selector: {ref}",
            )
        if len(matches) > 1:
            return ActionOutcome(
                ok=False,
                error=f"Dropdown selector matched {len(matches)} elements; use a unique selector.",
            )

        locator = matches[0]
        try:
            options = locator.evaluate(
                """element => {
                    if (element.tagName !== 'SELECT') return null;
                    return Array.from(element.options).map((option, index) => ({
                        index,
                        value: option.value,
                        label: option.label || option.text,
                        disabled: option.disabled,
                    }));
                }"""
            )
        except Exception as error:
            return ActionOutcome(ok=False, error=f"Could not inspect dropdown: {error}")
        if options is None:
            return ActionOutcome(
                ok=False,
                error=f"Element identified by {ref!r} is not an HTML select element.",
            )

        selected_option: Optional[dict[str, Any]] = next(
            (
                option for option in options
                if not option.get("disabled") and str(option.get("value", "")) == value
            ),
            None,
        )
        if selected_option is None:
            selected_option = next(
                (
                    option for option in options
                    if not option.get("disabled")
                    and str(option.get("label", "")) == value
                ),
                None,
            )
        if selected_option is None and value.isdigit():
            requested_index = int(value)
            selected_option = next(
                (
                    option for option in options
                    if not option.get("disabled")
                    and option.get("index") == requested_index
                ),
                None,
            )
        if selected_option is None:
            return ActionOutcome(
                ok=False,
                error=f"No enabled option with value, label, or index {value!r}.",
            )

        try:
            selected = locator.select_option(
                value=str(selected_option.get("value", ""))
            )
        except Exception as error:
            return ActionOutcome(ok=False, error=f"Could not select dropdown option: {error}")
        result = {
            "ref": ref,
            "selected": selected,
            "label": selected_option.get("label", ""),
        }
        output = json.dumps(result, ensure_ascii=False)
        return ActionOutcome(
            ok=True,
            products=[{"type": "text", "text": output}],
            output=output,
        )

    def _execute_command(self, action: ToolAction) -> ActionOutcome:
        command = str(action.args.get("command", "")).strip()
        if not command:
            return ActionOutcome(ok=False, error="Command must not be empty.")
        before = workspace_file_state(self.workspace)
        result = self.command_executor.execute(command)
        artifacts = [
            str(path.relative_to(self.workspace))
            for path in changed_workspace_files(self.workspace, before)[:20]
        ]
        outcome = self._command_result_outcome(
            command, result, artifacts=artifacts
        )
        if outcome.ok:
            products: list[dict[str, Any]] = []
            if result.stdout.strip():
                products.append({
                    "type": "text",
                    "text": result.stdout.strip(),
                    "stream": "stdout",
                })
            if result.stderr.strip():
                products.append({
                    "type": "text",
                    "text": result.stderr.strip(),
                    "stream": "stderr",
                })
            for artifact in artifacts:
                products.append(self._artifact_product(artifact))
            outcome.products = products
        return outcome

    @staticmethod
    def _artifact_product(path: str) -> dict[str, Any]:
        suffix = Path(path).suffix.lower()
        mime_by_suffix = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }
        mime = mime_by_suffix.get(suffix)
        if mime is not None:
            return {"type": "image", "path": path, "mime_type": mime}
        return {"type": "file", "path": path}

    @staticmethod
    def _command_result_outcome(
        command: str,
        result: Any,
        *,
        artifacts: Optional[list[str]] = None,
    ) -> ActionOutcome:
        output_parts = []
        if result.stdout:
            output_parts.append("stdout:\n" + result.stdout)
        if result.stderr:
            output_parts.append("stderr:\n" + result.stderr)
        output_parts.append(f"exit_code={result.exit_code}")
        if result.timed_out:
            output_parts.append("timed_out=true")
        if result.truncated:
            output_parts.append("output_truncated=true")
        return ActionOutcome(
            ok=result.exit_code == 0,
            output="\n".join(output_parts),
            error="" if result.exit_code == 0 else f"Command exited with {result.exit_code}.",
            artifacts=artifacts or [],
            metadata={
                "command": command,
                "exit_code": result.exit_code,
                "timed_out": result.timed_out,
                "truncated": result.truncated,
            },
        )

    def _execute_browser_code(self, action: ToolAction, page: Any) -> ActionOutcome:
        from .playwright_code import browser_code_workspace, execute_python

        code = _browser_code_args(action.args.get("code", ""), action.args)["code"].strip()
        if not code:
            return ActionOutcome(ok=False, error="BrowserCode must not be empty.")
        context_metadata = {"type": "page"}
        try:
            # Reuse the sync client's event loop/greenlet bridge for async Python
            # Playwright. The deadline covers the entire snippet, not each call.
            self.dialogs.attach(getattr(page, "context", None))
            with browser_code_workspace(self.workspace):
                result = page._sync(self.dialogs.run(
                    execute_python(code, page, timeout_seconds=_BROWSER_CODE_TIMEOUT_SECONDS,
                                   dialog_manager=self.dialogs, workspace=self.workspace),
                    timeout=_BROWSER_CODE_TIMEOUT_SECONDS,
                ))
        except asyncio.TimeoutError:
            return ActionOutcome(
                ok=False,
                error=(
                    f"BrowserCode timed out after {_BROWSER_CODE_TIMEOUT_SECONDS:g} seconds. "
                    "Stopped waiting for the result now."
                    " Browser-side work may still be running; completed actions are not rolled back."
                ),
                metadata={
                    "timed_out": True,
                    "timeout_seconds": _BROWSER_CODE_TIMEOUT_SECONDS,
                    "execution_context": context_metadata,
                },
            )
        result = redact_sensitive(result)
        try:
            rendered = json.dumps(result, ensure_ascii=False, indent=2)
            json_serializable = True
        except TypeError:
            rendered = str(result)
            json_serializable = False
        products: list[dict[str, Any]] = []
        if result is not None:
            if isinstance(result, str) or not json_serializable:
                products.append({
                    "type": "text",
                    "text": rendered,
                })
            else:
                products.append({"type": "json", "value": result})
        return ActionOutcome(
            ok=True,
            products=products,
            output=rendered,
            metadata={
                "truncated": False,
                "execution_context": context_metadata,
            },
        )
