"""Native browser dialogs, independent of the page's blocked JavaScript world."""

from __future__ import annotations

import asyncio
import inspect
import json

from playwright import async_api
from playwright._impl._async_base import AsyncBase, AsyncEventInfo
from playwright._impl._sync_base import SyncBase


class DialogInterrupted(BaseException):
    """Unwind a browser action without letting snippet exception handlers swallow it."""


class DialogManager:
    def __init__(self):
        self._contexts = {}
        self._pending = {}
        self._next_id = 1
        self._changed = asyncio.Event()
        self._page_handlers = []

    def attach(self, context):
        if not isinstance(context, SyncBase) or context._impl_obj in self._contexts:
            return
        # Context-level registration also covers new tabs before their first action.
        target = context

        def opened(dialog):
            # Explicit BrowserCode handlers retain ownership for their invocation.
            if dialog.page and dialog.page._impl_obj.listeners("dialog"):
                return
            dialog = async_api.Dialog(dialog._impl_obj)
            dialog_id = f"d{self._next_id}"
            self._next_id += 1
            self._pending[dialog_id] = dialog
            self._changed.set()

        def page_closed(page):
            for key, dialog in list(self._pending.items()):
                if dialog.page and dialog.page._impl_obj is page._impl_obj:
                    self._pending.pop(key, None)

        def watch_page(page):
            def closed():
                page_closed(page)
            page.on("close", closed)
            # Playwright sync/async mappings share a per-implementation cache.
            # Prime sync wrappers before using local async wrappers for actions.
            _ = page.mouse, page.keyboard, page.frames
            def frame_attached(frame):
                pass  # Sync event mapping primes the new Frame's wrapper.
            page.on("frameattached", frame_attached)
            self._page_handlers.extend([(page, "close", closed), (page, "frameattached", frame_attached)])

        target.on("dialog", opened)
        target.on("page", watch_page)
        for page in target.pages:
            watch_page(page)
        self._contexts[context._impl_obj] = (target, opened, watch_page)

    def adopt(self, dialog):
        """Expose an unresolved dialog after its snippet handler loses ownership."""
        if not dialog.page or dialog.page.is_closed():
            return
        if any(existing._impl_obj is dialog._impl_obj for existing in self._pending.values()):
            return
        dialog = async_api.Dialog(dialog._impl_obj)
        dialog_id = f"d{self._next_id}"
        self._next_id += 1
        self._pending[dialog_id] = dialog
        self._changed.set()

    def pending_text(self) -> str:
        if not self._pending:
            return ""
        rows = []
        for key, dialog in self._pending.items():
            page = dialog.page
            rows.append({
                "id": key, "type": dialog.type, "message": dialog.message,
                "default_value": dialog.default_value,
                "page_url": page.url if page else "",
                "tab_index": (page.context.pages.index(page) if page and page in page.context.pages else None),
            })
        return ("### Pending browser dialogs\n" + json.dumps(rows, ensure_ascii=False, indent=2)
                + "\nUse handle_dialog(id, accept, prompt_text) before further page actions."
                + "\nDOM capture is deferred while a native dialog blocks page execution.")

    async def run(self, awaitable, *, timeout=None):
        """Race an operation against a dialog; cancel Python continuation, never replay it."""
        operation = asyncio.ensure_future(awaitable)
        self._changed = asyncio.Event()
        signal = asyncio.create_task(self._changed.wait())
        try:
            if not self._pending:
                done, _ = await asyncio.wait({operation, signal}, timeout=timeout,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    raise asyncio.TimeoutError()
            if self._pending:
                # Cancellation cannot undo a browser-side click/evaluation already sent.
                raise DialogInterrupted()
            return await operation
        finally:
            signal.cancel()
            if not operation.done():
                operation.cancel()
            await asyncio.gather(operation, signal, return_exceptions=True)

    def handle(self, page, *, id: str, accept: bool, prompt_text: str | None = None):
        if not isinstance(id, str) or id not in self._pending:
            raise ValueError(f"No pending dialog with id {id!r}. Refresh snapshot.")
        if not isinstance(accept, bool):
            raise ValueError("accept must be a boolean.")
        dialog = self._pending[id]
        if prompt_text is not None and (not isinstance(prompt_text, str)
                                       or dialog.type != "prompt" or not accept):
            raise ValueError("prompt_text is only valid when accepting a prompt dialog.")
        # Do not race this call against the dialog it is meant to resolve.
        if accept and dialog.type == "prompt" and prompt_text is None:
            prompt_text = dialog.default_value
        page._sync(dialog.accept(prompt_text=prompt_text) if accept else dialog.dismiss())
        self._pending.pop(id, None)
        # Drain already queued events, e.g. a second alert in the same JS handler.
        page._sync(asyncio.sleep(0))

    def wrap(self, page):
        if not isinstance(page, SyncBase):
            return page
        target = getattr(async_api, type(page).__name__)(page._impl_obj)
        return _DialogAwareAPI(target, page, self)

    @staticmethod
    def unwrap(value):
        if isinstance(value, _DialogAwareAPI):
            from playwright._impl._sync_base import mapping
            return mapping.from_impl(value._target._impl_obj)
        return value

    def close(self):
        # Remove only runtime-owned handlers; never accept/dismiss on teardown.
        for target, opened, watch_page in self._contexts.values():
            target.remove_listener("dialog", opened)
            target.remove_listener("page", watch_page)
        for page, event, handler in self._page_handlers:
            page.remove_listener(event, handler)
        self._page_handlers.clear()
        self._contexts.clear()
        self._pending.clear()


class _DialogAwareAPI:
    """Synchronous adapter for native tools, with a dialog race at every async call.

    Use public async methods on the existing transport, without patching Playwright
    classes or moving its sync API to another thread. BrowserCode has its own facade.
    """
    def __init__(self, target, owner, manager):
        self._target, self._owner, self._manager = target, owner, manager

    def _wrap(self, value):
        if inspect.isawaitable(value):
            return self._wrap(self._owner._sync(self._manager.run(value)))
        if isinstance(value, SyncBase):
            value = getattr(async_api, type(value).__name__)(value._impl_obj)
        if isinstance(value, AsyncBase) or hasattr(value, "__aenter__") or isinstance(value, AsyncEventInfo):
            return _DialogAwareAPI(value, self._owner, self._manager)
        if isinstance(value, list):
            return [self._wrap(item) for item in value]
        return value

    def __getattr__(self, name):
        value = getattr(self._target, name)
        if callable(value):
            def call(*args, **kwargs):
                def unwrap(arg):
                    return arg._target if isinstance(arg, _DialogAwareAPI) else arg
                return self._wrap(value(*(unwrap(arg) for arg in args),
                                        **{key: unwrap(arg) for key, arg in kwargs.items()}))
            return call
        return self._wrap(value)

    def __enter__(self):
        return self._wrap(self._target.__aenter__())

    def __exit__(self, *args):
        # Cleanup must run even when an operation was interrupted by a dialog.
        result = self._target.__aexit__(*args)
        return self._owner._sync(result) if args[0] else self._wrap(result)

    def __eq__(self, other):
        return getattr(self._target, "_impl_obj", self._target) is getattr(other, "_impl_obj", other)
