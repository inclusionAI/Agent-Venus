"""Native function-tool schemas for the unified browser cowork agent."""

from __future__ import annotations

from typing import Any


def _function_tool(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str],
    *,
    definitions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "strict": False,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
                **({"$defs": definitions} if definitions else {}),
            },
        },
    }


def build_native_tools(
    *,
    coordinate_mode: str,
    coordinate_norm: int,
    screenshot_width: int,
    screenshot_height: int,
    allow_code: bool = True,
) -> list[dict[str, Any]]:
    """Build the native tools published to the OpenAI-compatible API."""
    if coordinate_mode == "pixel":
        coordinate_max = max(screenshot_width - 1, screenshot_height - 1)
        point_description = (
            "A screenshot raw pixel coordinate [x, y]. "
            f"x must be 0..{screenshot_width - 1}; "
            f"y must be 0..{screenshot_height - 1}. "
        )
    else:
        coordinate_max = coordinate_norm
        point_description = (
            "A normalized screenshot coordinate [x, y], with both values in "
            f"the inclusive range 0..{coordinate_norm}."
        )

    point = {
        "type": "array",
        "description": point_description,
        "items": {"type": "number", "minimum": 0, "maximum": coordinate_max},
        "minItems": 2,
        "maxItems": 2,
    }
    code = {
        "type": "string",
        "description": (
            "Python Playwright async code using the provided page (always the current top-level Page). "
            "Use await for actions and reads, e.g. await page.get_by_role('button', name='Save', exact=True).click(). "
            "Write an async function body directly; top-level await and return are supported. "
            "Helper def/async def functions and lambda expressions are supported. Await async helper calls. "
            "Normal Python async-function-body syntax and the other tool limits still apply. "
            "Do not use decorators, start Playwright, or connect another browser. "
            "Prefer get_by_role/get_by_label and observed locators; never guess selectors. "
            "JavaScript is not allowed "
            "Return compact JSON-serializable Python data directly, not json.dumps, a Locator, or a coroutine. "
            "Raise on failure. Whole snippet timeout: 60 seconds; synchronous imported code may block cooperative cancellation. "
            "Imports are not sandboxed. Keep file operations within the task workspace and follow task security rules. "
            "The provided page still does not expose private attributes, browser context or request-client properties. "
            "Use command/review_file/upload_file and dedicated tab tools for those operations."
        ),
    }
    content = {"type": "string"}
    plan_node = {
        "type": "object",
        "properties": {
            "task": {"type": "string", "minLength": 1},
            "children": {"type": "array", "items": {"$ref": "#/$defs/plan_node"}},
        },
        "required": ["task"],
        "additionalProperties": False,
    }
    evidence = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "minLength": 1},
                "summary": {"type": "string", "minLength": 1},
            },
            "required": ["ref", "summary"],
            "additionalProperties": False,
        },
    }
    plan_operations = {
        "type": "array",
        "minItems": 1,
        "items": {"anyOf": [
            {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": ["update_node"]},
                    "node_id": {"type": "string"},
                    "task": {"type": "string", "minLength": 1},
                    "status": {"type": "string", "enum": [
                        "pending", "in_progress", "blocked", "completed",
                    ]},
                    "result": {"type": "string"},
                    "evidence": evidence,
                },
                "required": ["op", "node_id"],
                "additionalProperties": False,
            },
            {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": ["add_child"]},
                    "parent_id": {"type": "string"},
                    **plan_node["properties"],
                },
                "required": ["op", "parent_id", "task"],
                "additionalProperties": False,
            },
            {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": ["remove_subtree"]},
                    "node_id": {"type": "string"},
                    "reason": {"type": "string", "minLength": 1},
                },
                "required": ["op", "node_id", "reason"],
                "additionalProperties": False,
            },
        ]},
    }

    tools = [
        _function_tool(
            "click",
            "GUI Tools: Click a visible page target once. Use for ordinary mouse interaction at a known screenshot coordinate.",
            {"point": point},
            ["point"],
        ),
        _function_tool(
            "double_click",
            "GUI Tools: Double-click a visible page target. Use only when the interface specifically requires a double-click.",
            {"point": point},
            ["point"],
        ),
        _function_tool(
            "triple_click",
            "GUI Tools: Click the left mouse button three times consecutively at a known screenshot coordinate.",
            {"point": point},
            ["point"],
        ),
        _function_tool(
            "long_press",
            "GUI Tools: Press and hold a visible target. Use for controls or gestures that react to a sustained mouse press.",
            {
                "point": point,
                "duration": {
                    "type": "number",
                    "description": "Hold duration in seconds.",
                    "exclusiveMinimum": 0,
                },
            },
            ["point", "duration"],
        ),
        _function_tool(
            "drag",
            "GUI Tools: Drag from one screenshot coordinate to another. Use for scrolling, moving items, rearranging items and drag-and-drop.",
            {"start": point, "end": point},
            ["start", "end"],
        ),
        _function_tool(
            "scroll",
            "GUI Tools: Send mouse wheel events to scroll the current page or view. Actual movement depends on the website. Use repeat when increasing pixels does not increase movement",
            {
                "direction": {
                    "type": "string",
                    "enum": ["up", "down", "left", "right"],
                },
                "pixels": {
                    "type": "integer",
                    "description": "Positive wheel delta for each event, in viewport CSS pixels. Actual content displacement may differ.",
                    "minimum": 1,
                },
                "point": {
                    **point,
                    "description": (
                        point_description
                        + " Optional mouse hover position for scrolling; defaults to the viewport center. "
                        "Choose a point inside the intended scrollable panel or iframe editor when "
                        "the page has multiple scrolling regions. All repeat events are sent at this position."
                    ),
                },
                "repeat": {
                    "type": "integer",
                    "description": (
                        "Number of separate wheel events to send, 1-20; defaults to 1. "
                        "Some websites read the legacy wheelDelta field, so increasing pixels "
                        "may not increase the actual scroll distance. In that case, use repeat "
                        "to send multiple wheel events and accumulate movement. Each event uses "
                        "the specified pixels value, with an 80 ms interval between events. "
                    ),
                    "minimum": 1,
                    "maximum": 20,
                    "default": 1,
                },
            },
            ["direction", "pixels"],
        ),
        _function_tool(
            "type",
            "GUI Tools: Type content into the currently focused element at the current cursor or selection.",
            {"content": content},
            ["content"],
        ),
        _function_tool(
            "hotkey",
            "GUI Tools: Send a keyboard shortcut to the active page. Supply each key as a separate element in keys and include repeat. If the browser platform is macOS, do not mistake Control for Meta.",
            {
                "keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "repeat": {"type": "integer", "minimum": 1},
            },
            ["keys", "repeat"],
        ),
        _function_tool(
            "wait",
            "GUI Tools: Wait briefly for the current page to settle. Use only when an asynchronous UI update is still in progress.",
            {},
            [],
        ),
        _function_tool(
            "tab_select",
            "Select an existing browser tab by the index shown in runtime_state.tabs.",
            {"index": {"type": "integer", "minimum": 0}},
            ["index"],
        ),
        _function_tool(
            "tab_close",
            "Close the current browser tab and switch to an adjacent remaining tab. Refuses to close the only open tab.",
            {},
            [],
        ),
        _function_tool(
            "save_as_pdf",
            "Save the current page as a PDF artifact in the task workspace.",
            {
                "filename": {
                    "type": "string",
                    "description": "Workspace-relative PDF filename.",
                    "minLength": 1,
                }
            },
            ["filename"],
        ),
        _function_tool(
            "press_back",
            "Navigate the current tab back by one entry in its browser history.",
            {},
            [],
        ),
        _function_tool(
            "upload",
            "Click a visible upload control at point and upload one or more workspace files through the resulting file chooser.",
            {
                "point": point,
                "filenames": {
                    "type": "array",
                    "description": "One or more workspace-relative file paths. A one-item array uploads one file.",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                }
            },
            ["point", "filenames"],
        ),
        _function_tool(
            "select_dropdown",
            "Select an existing option in a native HTML <select>, identified by a ref from the latest snapshot/find_pattern result or by a unique CSS selector. "
            "Only use this tool when the target option is already present. Not for Select2 or other custom/dynamic dropdowns. "
            "For those widgets, click the visible dropdown, type into its search field if available, and click the observed visible option using GUI tools or browser_code.",
            {
                "ref": {"type": "string", "minLength": 1},
                "val": {"type": "string"},
            },
            ["ref", "val"],
        ),
        _function_tool(
            "screenshot",
            "Capture a fresh screenshot of the current page after preceding actions. Returns the image as the next visual observation.",
            {},
            [],
        ),
        _function_tool(
            "snapshot",
            "Page Exploring Tools, used to list all elements and locators under a ref(if provided). "
            "Checks native browser dialogs before traversing the DOM. Pending dialogs appear first; "
            "DOM capture is deferred until handle_dialog resolves them. "
            "Capture a semantic DOM tree with roles, states and available locator attributes inline: "
            "label, placeholder, text, id, name, type, title, alt, ARIA labels and test IDs. "
            "Names already covered by these attributes are omitted; derived-name preserves otherwise missing inferred names, not guaranteed accessible names. "
            "Use a non-exact role name match, a text locator, or other observed attributes; disambiguate multiple matches with scope. "
            "Custom select buttons may include control-label, control-id, selected-options and control-options from an explicitly associated native select. "
            "These control-* fields describe the associated select, not attributes of the visible button; interact with the visible button and opened options. "
            "Each element is listed once. Use observed locator attributes; do not guess selectors. "
            "Expansion is limited to 5 levels. Regions (dialogs, forms, tables, etc.) and collapsed containers expose ref values. "
            "Use snapshot(ref='e...') to expand a region or find_pattern to search collapsed descendants. "
            "A scoped snapshot reads only that region's subtree in its owning frame. "
            "Refs are observation handles, not Playwright selectors. Use refs from the latest snapshot/find_pattern; refresh after page changes. "
            "Never guess refs. Missing, hidden or ambiguous refs fail without whole-page fallback. ",
            {
                "ref": {
                    "type": "string",
                    "description": "Optional region ref shown in the latest snapshot/find_pattern, e.g. e41; expands only that region.",
                    "pattern": "^e[0-9]+$",
                },
            },
            [],
        ),
        _function_tool(
            "handle_dialog",
            "Accept or dismiss a pending native alert, confirm, prompt, or beforeunload dialog using its observed id. "
            "For an accepted prompt, prompt_text supplies the response; null keeps its default value. Otherwise use null. "
            "After handling, inspect the page before continuing. An interrupted browser_code cancels remaining Python statements; "
            "the triggering browser action is not rolled back and must not be blindly repeated.",
            {
                "id": {"type": "string", "pattern": "^d[0-9]+$"},
                "accept": {"type": "boolean"},
                "prompt_text": {"type": ["string", "null"]},
            },
            ["id", "accept", "prompt_text"],
        ),
        _function_tool(
            "find_pattern",
            "Page Exploring Tools, used to find elements and locators matching a pattern. "
            "Search the full semantic DOM tree with a case-insensitive regular expression, "
            "including descendants collapsed in snapshot. Return matching nodes once, "
            "with inline locator attributes, states, their ancestors and owning frame. "
            "Ancestor regions include refs; use snapshot(ref='e...') to inspect the matching region in detail.",
            {
                "regex": {
                    "type": "string",
                    "minLength": 1,
                }
            },
            ["regex"],
        ),
        _function_tool(
            "launch",
            "Open a URL in a new browser tab and switch to it.",
            {"url": {"type": "string", "minLength": 1}},
            ["url"],
        ),
        _function_tool(
            "browser_code",
            (
                "Execute Python Playwright code against the already connected top-level page."
                "Used for batch DOM interactions with known locators."
                "page.request is unavailable; use batched Playwright UI actions for repetitive operations. "
                "Use await for actions and async helpers, and return for compact results. "
                "Use task-workspace-relative paths for local directories and files. "
                "page always refers to the current top-level Page; use page.frame_locator(...) for iframes. "
                "Frame traversal is available through page.main_frame, page.frames, frame.parent_frame, and frame.child_frames. "
                "Never guess backend APIs, never try to access or use the key, cookies, tokens or local storage. "
                "Never guess elements; use id/role/label/placeholder/text info provided by snapshot to locate elements. "
            ),
            {"code": code},
            ["code"],
        ),
        _function_tool(
            "command",
            "Execute a necessary shell command to inspect, create, transform, or organize files in the task workspace. Do not use it for browser interaction.",
            {
                "cmd": {
                    "type": "string",
                    "description": "A shell command required for task workspace file operations.",
                    "minLength": 1,
                }
            },
            ["cmd"],
        ),
        _function_tool(
            "review_file",
            (
                "Review a file present in the task workspace. file_name may be "
                "an absolute path or a path relative to the task workspace. "
                "PDF defaults to layout-preserving text, with OCR for pages without text. "
                "Use pages (1-based, at most 5) to select pages; omitted pages reads the first 5. "
                "Use mode='image' for PNG document previews with longest edge 1080 pixels. "
                "Office documents default to image mode; mode='text' extracts their converted PDF text. "
                "OCR may misread amounts or columns: verify important values in image mode. "
                "Text is limited to 5000 characters with explicit truncation notices. "
                "Image files are attached directly; CSV, JSON, TXT and similar files return text. "
                "pages only applies to PDF/Office documents."
            ),
            {
                "file_name": {
                    "type": "string",
                    "description": (
                        "Absolute path or task-workspace-relative path to a file "
                        "inside the task workspace."
                    ),
                    "minLength": 1,
                },
                "pages": {
                    "type": "array", "items": {"type": "integer", "minimum": 1},
                    "minItems": 1, "maxItems": 5, "uniqueItems": True,
                    "description": "PDF/Office page numbers, starting at 1, in requested order. Default: first 5 pages.",
                },
                "mode": {
                    "type": "string", "enum": ["auto", "text", "image"], "default": "auto",
                    "description": "auto: PDF text (OCR fallback), Office images. text: extracted text. image: 1080px-long-edge PNG document pages. Image files remain direct attachments.",
                },
            },
            ["file_name"],
        ),
        _function_tool(
            "create_plan",
            (
                "Create the initial task tree in plan.json. Supply task and optional "
                "recursive children; the runtime assigns stable IDs, pending status, "
                "empty result and evidence. The root preserves the user's goal and "
                "constraints; children cover all work including verification/delivery. "
                "Start with a coarse decomposition and refine later. Simple tasks do "
                "not need a plan. Returns revision and added nodes keyed by stable ID, "
                "including parent_id and ordered child_ids. Plan results remain in context."
            ),
            plan_node["properties"],
            ["task"],
            definitions={"plan_node": plan_node},
        ),
        _function_tool(
            "update_plan",
            (
                "Atomically apply ordered operations to the existing task tree. "
                "update_node changes only supplied fields (evidence replaces that "
                "node's evidence array); only leaf status is writable. add_child "
                "adds a task or subtree with runtime IDs. remove_subtree requires a "
                "scope-change reason and cannot remove the root. Parent statuses "
                "are computed from children, and completed parents reopen when "
                "unfinished work is added. Descendant changes clear ancestor result "
                "and evidence; write refreshed parent summaries last in the batch. "
                "Returns compact committed changes: revision, added nodes, changed "
                "fields keyed by node ID, and removed IDs. Missing fields are unchanged; "
                "empty values clear fields. Includes computed ancestor changes. "
                "Results remain in context; full plan checkpoints are periodic. "
                "Record verified results and sources."
            ),
            {"operations": plan_operations},
            ["operations"],
            definitions={"plan_node": plan_node},
        ),
        _function_tool(
            "call_user",
            "Pause and ask the user for essential input that cannot be inferred or obtained safely through the available tools.",
            {"content": content},
            ["content"],
        ),
        _function_tool(
            "finished",
            "Finish the task and return its final result. Use only after the requested work is complete.",
            {"content": content},
            ["content"],
        ),
    ]
    if not allow_code:
        tools = [tool for tool in tools if tool["function"]["name"] not in {"command", "browser_code"}]
    return tools
