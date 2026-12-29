"""Restricted Python snippets against the already-connected Playwright page.

Public Page methods and installed Python imports are unrestricted. Other
facades and syntax checks remain, but imports can access files/processes/network:
this is not an OS sandbox. Browser actions remain subject to the task policy.
"""
from __future__ import annotations

import ast
import asyncio
import builtins
import copy
import functools
import hashlib
import inspect
import json
import os
import sys
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .site_skills import atomic_text


_LOCATE = {
    'locator', 'get_by_role', 'get_by_text', 'get_by_label', 'get_by_placeholder',
    'get_by_test_id', 'get_by_title', 'get_by_alt_text', 'frame_locator',
}
_LOCATOR = _LOCATE | {
    'all', 'nth', 'filter', 'and_', 'or_', 'click', 'dblclick', 'hover',
    'fill', 'clear', 'press', 'press_sequentially', 'check', 'uncheck',
    'set_checked', 'select_option', 'set_input_files', 'focus', 'blur', 'drag_to',
    'scroll_into_view_if_needed', 'wait_for', 'count', 'inner_text',
    'text_content', 'input_value', 'all_inner_texts', 'all_text_contents',
    'get_attribute', 'is_visible', 'is_hidden', 'is_enabled', 'is_disabled',
    'is_checked', 'is_editable', 'bounding_box', 'evaluate', 'evaluate_all',
    'aria_snapshot',
}
_ELEMENT_WAIT_METHODS = {
    'click', 'dblclick', 'hover', 'tap', 'fill', 'clear', 'press',
    'press_sequentially', 'check', 'uncheck', 'set_checked', 'select_option',
    'set_input_files', 'focus', 'blur', 'drag_to', 'drag_and_drop',
    'scroll_into_view_if_needed', 'wait_for', 'wait_for_selector',
    'inner_text', 'inner_html', 'text_content', 'input_value', 'get_attribute',
    'is_enabled', 'is_disabled', 'is_checked', 'is_editable', 'bounding_box',
}
BROWSER_CODE_TIMEOUT_SECONDS = 6.0
_ELEMENT_TIMEOUT_MS = 3000
_MAX_CODE_CHARS = 50000
# Track dispatched Playwright interactions, not method names in snippet text.
_PAGE_CHANGE_METHODS = {
    'click', 'dblclick', 'tap', 'hover', 'focus', 'blur', 'drag_to', 'drag_and_drop',
    'fill', 'clear', 'type', 'press', 'press_sequentially', 'insert_text',
    'check', 'uncheck', 'set_checked', 'select_option', 'set_input_files', 'set_files',
    'down', 'up', 'move', 'wheel', 'scroll', 'scroll_into_view_if_needed',
    'goto', 'go_back', 'go_forward', 'reload', 'bring_to_front', 'close',
    'set_content', 'set_viewport_size', 'accept', 'dismiss',
}
_METHODS = {
    'page': None,  # Every public Page method, not a frozen subset.
    'page_result': None,  # Public methods on handles returned by Page methods.
    'frame': _LOCATE | {'title', 'goto', 'evaluate', 'select_option', 'wait_for_load_state', 'wait_for_url', 'wait_for_timeout'},
    'locator': _LOCATOR,
    'frame_locator': _LOCATE | {'nth'},
    'keyboard': {'press', 'type', 'insert_text', 'down', 'up'},
    'mouse': {'click', 'dblclick', 'move', 'down', 'up', 'wheel'},
    'response': set(),
}
_PROPERTIES = {
    'page': {'url', 'keyboard', 'mouse', 'frames', 'main_frame'},
    'frame': {'url', 'name', 'parent_frame', 'child_frames'},
    'locator': {'first', 'last'}, 'frame_locator': {'first', 'last'},
    'response': {'url', 'status', 'ok'}, 'keyboard': set(), 'mouse': set(),
    'page_result': set(),
}


class BrowserCodeError(ValueError):
    pass


_workspace_lock = threading.Lock()
_snippet = threading.local()


def _workspace_path(workspace, path):
    target = Path(path).resolve()
    if not target.is_relative_to(workspace):
        raise PermissionError(f'Path must stay inside the task workspace: {path}')
    return target


def _workspace_open(file, mode='r', buffering=-1, encoding=None, errors=None, newline=None):
    workspace = getattr(_snippet, 'workspace', None)
    if workspace is None or isinstance(file, int):
        raise BrowserCodeError('open() requires a file path in the active task workspace.')
    shared = getattr(_snippet, 'shared_root', None)
    if shared and mode in ('r', 'rb', 'rt'):
        workspace = shared
    path = _workspace_path(workspace, os.fsdecode(file))
    return builtins.open(path, mode, buffering, encoding, errors, newline)


def _check_workspace_write(event, args):
    # Guard common accidental escapes in Python file operations. The audit
    # hook is process-wide, but only the executing BrowserCode thread opts in.
    if event not in ('os.mkdir', 'os.chdir', 'open', 'os.rename'):
        return
    workspace = getattr(_snippet, 'workspace', None)
    if workspace is None:
        return
    path, dir_fd = args[0], -1
    if event == 'open':
        if isinstance(path, int) or not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            return
    elif event == 'os.mkdir':
        dir_fd = args[2]
    elif event == 'os.rename':
        path, dir_fd = args[1], args[3]
    elif isinstance(path, int):  # os.fchdir
        path = Path(f'/proc/self/fd/{path}').resolve(strict=True)
    path = Path(os.fsdecode(path))
    if not path.is_absolute() and dir_fd != -1:
        path = Path(f'/proc/self/fd/{dir_fd}').resolve(strict=True) / path
    _workspace_path(workspace, path)


sys.addaudithook(_check_workspace_write)


@contextmanager
def browser_code_workspace(workspace, *, shared_root=None):
    # Workers run one task per process. Serialize the entire synchronous
    # Playwright bridge because even async snippets share the process cwd.
    with _workspace_lock:
        previous = Path.cwd()
        workspace = Path(workspace).resolve()
        os.chdir(workspace)
        try:
            _snippet.workspace = workspace
            _snippet.shared_root = shared_root
            yield
        finally:
            _snippet.workspace = None
            _snippet.shared_root = None
            os.chdir(previous)


class _ExecutionDeadline(BaseException):
    """Internal timeout that user `except Exception` cannot swallow."""


def _as_async_target(target):
    # Reuse the same transport, page and event loop. Do not start another browser.
    from playwright.async_api import Page
    return Page(target._impl_obj)


class _Access:
    def __init__(self, deadline=None, activity=None):
        self.assigned_page = None
        self.activity = activity if activity is not None else {}
        self.activity['page_changed'] = False
        self.pending = []
        self.listeners = []
        self.routes = []
        self.route_tasks = set()
        self.deadline = deadline
        self.callback_tasks = set()
        self.callback_error = None
        self.closed = False

    def _callback_failed(self, error):
        # Never let snippet exceptions escape through Playwright's dispatcher.
        if self.callback_error is None:
            if isinstance(error, _ExecutionDeadline):
                error = asyncio.TimeoutError('BrowserCode callback deadline exceeded.')
            elif not isinstance(error, Exception):
                error = BrowserCodeError(
                    f'BrowserCode event callback raised {type(error).__name__}: {error}')
            self.callback_error = error

    def check_callback_error(self):
        if self.callback_error is not None:
            raise self.callback_error

    def listen(self, target, method, event, f):
        if method == 'remove_listener':
            # Remove only a listener owned by this invocation, using its wrapper.
            identity = getattr(target, '_impl_obj', target)
            for entry in reversed(self.listeners):
                owner, key, original, wrapped = entry
                if (getattr(owner, '_impl_obj', owner) is identity
                        and key == event and original is f):
                    owner.remove_listener(key, wrapped)
                    self.listeners.remove(entry)
                    break
            return None
        if self.closed:
            raise BrowserCodeError('BrowserCode event listener scope has ended.')
        if not callable(f):
            raise BrowserCodeError('Event listener must be callable.')

        async def consume(awaitable):
            try:
                await awaitable
            except asyncio.CancelledError:
                if not self.closed:
                    self._callback_failed(BrowserCodeError('BrowserCode event callback was cancelled.'))
            except BaseException as error:
                self._callback_failed(error)

        def wrapped(*args):
            if self.closed:
                return
            try:
                if method == 'once':
                    target.remove_listener(event, wrapped)
                    self.listeners.remove(entry)
                result = f(*(self.wrap(arg) for arg in args))
                if inspect.isawaitable(result):
                    task = asyncio.create_task(consume(result))
                    self.callback_tasks.add(task)
                    def finished(task):
                        self.callback_tasks.discard(task)
                        # Cancellation can happen before consume starts awaiting it.
                        if (inspect.iscoroutine(result)
                                and inspect.getcoroutinestate(result) == inspect.CORO_CREATED):
                            result.close()
                    task.add_done_callback(finished)
            except BaseException as error:
                self._callback_failed(error)

        entry = (target, event, f, wrapped)
        self.listeners.append(entry)
        try:
            # Implement once with our own wrapper so cleanup uses exact identity.
            target.on(event, wrapped)
        except BaseException:
            self.listeners.remove(entry)
            raise
        return None

    async def _release_route(self, route, facade):
        # fallback preserves older runtime handlers; continue_ would bypass them.
        # Playwright has no public is_handled API. This is the same sentinel its
        # own _check_not_handled uses. Never replay an already completed request.
        if route._impl_obj._handling_future is facade._handling_future:
            if facade._fetched_response is not None:
                await route.fulfill(response=facade._fetched_response)
            elif facade._fetch_started:
                # A failed/cancelled fetch may already have reached the server.
                # Do not send a second POST/payment while trying to recover.
                await route.abort('failed')
            else:
                await route.fallback()

    async def route(self, target, url, handler, *, times=None):
        if self.closed:
            raise BrowserCodeError('BrowserCode route scope has ended.')
        if not callable(handler):
            raise BrowserCodeError('Route handler must be callable.')
        signature = inspect.signature(handler)
        try:
            signature.bind(None, None)
            nargs = 2
        except TypeError:
            signature.bind(None)
            nargs = 1

        async def wrapped(route, request):
            task = asyncio.current_task()
            facade = _RouteFacade(route, self)
            try:
                if not self.closed:
                    async def invoke():
                        args = (facade, self.wrap(request))[:nargs]
                        result = handler(*args)
                        if inspect.isawaitable(result):
                            await result
                    remaining = (None if self.deadline is None else
                                 max(0, self.deadline - time.monotonic()))
                    await asyncio.wait_for(invoke(), timeout=remaining)
                    if route._impl_obj._handling_future is facade._handling_future:
                        self._callback_failed(BrowserCodeError(
                            'Route handler returned without handling the request; request released.'))
            except asyncio.CancelledError:
                if not self.closed:
                    self._callback_failed(BrowserCodeError('BrowserCode route callback was cancelled.'))
            except BaseException as error:
                self._callback_failed(error)
            finally:
                try:
                    await self._release_route(route, facade)
                except Exception as error:
                    self._callback_failed(BrowserCodeError(f'Failed to release BrowserCode route: {error}'))
                finally:
                    self.route_tasks.discard(task)

        def dispatch(route, request):
            # The shared transport may have a synchronous dispatcher, which
            # ignores returned coroutines. Schedule explicitly in either mode;
            # Playwright still waits for the route's handling future.
            from playwright.async_api import Route, Request
            # Construct local wrappers directly. Async API mapping would cache
            # an async Route on the shared implementation and break older sync
            # runtime handlers when we fall back to them.
            task = asyncio.create_task(wrapped(Route(route), Request(request)))
            self.route_tasks.add(task)
            return None

        entry = (target, url, handler, dispatch)
        self.routes.append(entry)
        # Keep ownership even if registration is cancelled while awaiting the
        # transport: Playwright may already have installed the handler locally.
        await target._impl_obj.route(url, dispatch, times=times)

    async def unroute(self, target, url=None, handler=None, *, behavior=None, all_owned=False):
        identity = getattr(target, '_impl_obj', target)
        for entry in list(reversed(self.routes)):
            owner, pattern, original, wrapped = entry
            if (getattr(owner, '_impl_obj', owner) is identity
                    and (all_owned or (pattern == url and (handler is None or handler is original)))):
                await owner._impl_obj.unroute(pattern, wrapped)
                self.routes.remove(entry)
        # Never call unroute_all on the real page: it also removes runtime routes.

    async def close(self):
        self.closed = True  # Also neutralizes callbacks already queued for delivery.
        for entry in list(reversed(self.routes)):
            target, pattern, original, wrapped = entry
            try:
                await target._impl_obj.unroute(pattern, wrapped)
                self.routes.remove(entry)
            except Exception as error:
                self._callback_failed(BrowserCodeError(f'Failed to remove BrowserCode route: {error}'))
        # Let queued dispatch tasks enter their try/finally before cancellation.
        # Since closed is set, they only release the request, never user code.
        if self.route_tasks:
            await asyncio.sleep(0)
        route_tasks = list(self.route_tasks)
        for task in route_tasks:
            task.cancel()
        if route_tasks:
            await asyncio.gather(*route_tasks, return_exceptions=True)
        for target, event, original, wrapped in reversed(self.listeners):
            try:
                target.remove_listener(event, wrapped)
            except Exception as error:
                self._callback_failed(BrowserCodeError(
                    f'Failed to remove BrowserCode {event!r} listener: {error}'))
        self.listeners.clear()
        tasks = list(self.callback_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.callback_tasks.clear()

    def wrap(self, value):
        from playwright import async_api as api
        from playwright import sync_api
        if self.assigned_page is not None and isinstance(value, (api.Page, sync_api.Page)):
            if value._impl_obj is not self.assigned_page:
                raise BrowserCodeError('Only the assigned branch tab is accessible.')
        for cls, kind in ((api.Page, 'page'), (api.Frame, 'frame'),
                          (api.Locator, 'locator'), (api.FrameLocator, 'frame_locator'),
                          (api.Keyboard, 'keyboard'), (api.Mouse, 'mouse'),
                          (api.Response, 'response'),
                          (api.ElementHandle, 'page_result'), (api.JSHandle, 'page_result')):
            if isinstance(value, cls):
                return _Facade(value, kind, self)
            if isinstance(value, getattr(sync_api, cls.__name__)):
                # Sync and async mappings share the implementation's API cache.
                # Normalize only allowlisted objects into a local async wrapper;
                # never replace the cached wrapper used by the GUI executor.
                return _Facade(cls(value._impl_obj), kind, self)
        # Page methods such as wait_for_selector/evaluate_handle return handles;
        # screenshot/pdf return bytes. Keep these usable inside the snippet,
        # while retaining the JSON-only final-result check below.
        from playwright._impl._async_base import AsyncBase, AsyncEventContextManager
        from playwright._impl._sync_base import SyncBase
        page_result_types = {
            'Download', 'FileChooser', 'Worker', 'Dialog', 'ConsoleMessage',
            'Request', 'Route', 'WebSocket', 'WebSocketRoute', 'Video',
        }
        if (isinstance(value, (AsyncBase, SyncBase))
                and value.__class__.__name__ in page_result_types):
            cls = getattr(api, value.__class__.__name__, None)
            if cls is not None:
                return _Facade(cls(value._impl_obj), 'page_result', self)
        if isinstance(value, AsyncEventContextManager):
            return self._event_context(value)
        if value is None or type(value) in (str, bool, int, float, bytes):
            return value
        if isinstance(value, (list, tuple)):
            return [self.wrap(item) for item in value]
        if isinstance(value, dict):
            return {key: self.wrap(item) for key, item in value.items()}
        raise BrowserCodeError('This Playwright return type is not exposed; return plain data instead.')

    @asynccontextmanager
    async def _event_context(self, manager):
        # expect_* delivers a Playwright object through "await info.value".
        # Apply the same restrictions as wait_for_event, including on popup Pages.
        async with manager as info:
            yield _EventInfo(info, self)

    def unwrap(self, value):
        if isinstance(value, _Facade):
            return value._target
        if isinstance(value, (list, tuple)):
            return [self.unwrap(item) for item in value]
        if isinstance(value, dict):
            return {key: self.unwrap(item) for key, item in value.items()}
        return value

    def cleanup(self):
        missing = False
        for coroutine in self.pending:
            if inspect.getcoroutinestate(coroutine) == inspect.CORO_CREATED:
                coroutine.close()
                missing = True
        return missing


class _EventInfo:
    def __init__(self, info, access):
        self._info = info
        self._access = access

    @property
    async def value(self):
        return self._access.wrap(await self._info.value)

    def is_done(self):
        return self._info.is_done()


class _Facade:
    __slots__ = ('_target', '_kind', '_access')

    def __init__(self, target, kind, access):
        self._target, self._kind, self._access = target, kind, access

    def __getattr__(self, name):
        if name in _PROPERTIES[self._kind]:
            if (self._kind == 'page' and name == 'main_frame') or (
                self._kind == 'frame' and name in ('parent_frame', 'child_frames')
            ):
                from playwright.async_api import Frame
                # Preserve the shared sync/async API cache, as for page.frames.
                value = getattr(self._target._impl_obj, name)
                if name == 'child_frames':
                    return [self._access.wrap(Frame(impl)) for impl in value]
                return self._access.wrap(Frame(value)) if value is not None else None
            if self._kind == 'page' and name == 'frames':
                from playwright.async_api import Frame
                # Avoid populating/replacing the shared sync/async API cache.
                return [self._access.wrap(Frame(impl))
                        for impl in self._target._impl_obj.frames]
            if self._kind == 'page' and name in ('mouse', 'keyboard'):
                from playwright import async_api as api
                cls = api.Mouse if name == 'mouse' else api.Keyboard
                # Bypass mapping.from_impl: it can return a cached sync object,
                # or cache an async object that later breaks sync GUI actions.
                impl = getattr(self._target._impl_obj, name)
                return self._access.wrap(cls(impl))
            return self._access.wrap(getattr(self._target, name))
        if name.startswith('_'):
            raise BrowserCodeError('Private Playwright attributes are not exposed.')
        allowed = _METHODS[self._kind]
        if self._kind == 'page':
            from playwright.async_api import Page
            if self._access.assigned_page is not None and name in ('opener', 'close', 'expect_popup'):
                raise BrowserCodeError('A branch must stay on its assigned tab.')
            # Permit methods, not additional Page properties such as context.
            exposed = callable(getattr(Page, name, None))
        else:
            exposed = allowed is None or name in allowed
        if not exposed:
            raise BrowserCodeError(f'Playwright {self._kind}.{name} is not exposed by BrowserCode.')
        method = getattr(self._target, name)
        if not callable(method):
            if self._kind == 'page_result':
                return self._access.wrap(method)
            raise BrowserCodeError(f'Playwright {self._kind}.{name} is not an exposed method.')

        def call(*args, **kwargs):
            if name == 'goto':
                url = args[0] if args else kwargs.get('url', '')
                if urlsplit(str(url)).scheme not in ('http', 'https'):
                    raise BrowserCodeError('BrowserCode navigation requires an http(s) URL.')
            args = self._access.unwrap(args)
            kwargs = self._access.unwrap(kwargs)
            # Some Playwright writes run on a different thread or in the driver.
            # Resolve the destination before handing it off.
            workspace = getattr(_snippet, 'workspace', None)
            if workspace is not None and name in ('screenshot', 'pdf', 'save_as'):
                if name == 'save_as' and args:
                    args = (_workspace_path(workspace, args[0]), *args[1:])
                elif kwargs.get('path') is not None:
                    kwargs['path'] = _workspace_path(workspace, kwargs['path'])
            # Per-call default: do not change shared Page/Context settings or
            # navigation waits. Some similarly named APIs have no timeout option.
            if name in _ELEMENT_WAIT_METHODS and kwargs.get('timeout') is None:
                if 'timeout' in inspect.signature(method).parameters:
                    kwargs['timeout'] = _ELEMENT_TIMEOUT_MS
            if name in ('on', 'once', 'remove_listener'):
                return self._access.listen(self._target, name, *args, **kwargs)
            if self._kind == 'page' and name in ('route', 'unroute', 'unroute_all'):
                if name == 'route':
                    coroutine = self._access.route(self._target, *args, **kwargs)
                else:
                    coroutine = self._access.unroute(
                        self._target, *args, all_owned=name == 'unroute_all', **kwargs)
                self._access.pending.append(coroutine)
                return coroutine

            def dispatch():
                # Mark before dispatch: a navigation can take effect even if the
                # call times out or a dialog interrupts the rest of the snippet.
                if name in _PAGE_CHANGE_METHODS:
                    self._access.activity['page_changed'] = True
                return method(*args, **kwargs)

            if asyncio.iscoroutinefunction(method):
                async def invoke():
                    if name == 'save_as' and self._target.__class__.__name__ == 'Download':
                        from .workspace_downloads import save_browser_code_download
                        return await save_browser_code_download(self._target, *args, **kwargs)
                    return self._access.wrap(await dispatch())
                coroutine = invoke()
                self._access.pending.append(coroutine)
                return coroutine
            return self._access.wrap(dispatch())
        return call


class _RouteFacade(_Facade):
    __slots__ = ('_fetch_started', '_fetched_response', '_handling_future')

    def __init__(self, target, access):
        super().__init__(target, 'page_result', access)
        self._fetch_started = False
        self._fetched_response = None
        # fallback can already have started an older handler by the time our
        # callback returns. Only release our own invocation's handling future.
        self._handling_future = target._impl_obj._handling_future

    def __getattr__(self, name):
        if name == 'request':
            from playwright.async_api import Request
            return self._access.wrap(Request(self._target._impl_obj.request))
        if name != 'fetch':
            return super().__getattr__(name)

        def fetch(*args, **kwargs):
            async def invoke():
                self._fetch_started = True
                self._fetched_response = await self._target.fetch(
                    *self._access.unwrap(args), **self._access.unwrap(kwargs))
                return _Facade(self._fetched_response, 'page_result', self._access)
            coroutine = invoke()
            self._access.pending.append(coroutine)
            return coroutine
        return fetch


class _Validate(ast.NodeVisitor):
    _forbidden = (ast.ClassDef, ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom)
    _reserved = {'_run', '_checkpoint', '_sync_checkpoint', '_track_helper', '_type_name'}

    def generic_visit(self, node):
        if isinstance(node, self._forbidden):
            raise BrowserCodeError(f'{type(node).__name__} is not supported in BrowserCode. '
                                   'Write an async Python body using the provided page.')
        super().generic_visit(node)

    def visit_Name(self, node):
        self._check_name(node.id)

    def visit_Import(self, node):
        for alias in node.names:
            self._check_name(alias.asname or alias.name.split('.')[0])

    def visit_ImportFrom(self, node):
        for alias in node.names:
            self._check_name(alias.asname or alias.name)

    def _check_name(self, name):
        if name.startswith('__') or name in self._reserved:
            raise BrowserCodeError(f'Reserved Python name {name!r}. Choose a different local name.')

    def visit_arg(self, node):
        self._check_name(node.arg)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self._check_name(node.name)
        if node.decorator_list:
            raise BrowserCodeError('Function decorators are not supported in BrowserCode.')
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Attribute(self, node):
        # Only this exact idiom is lowered to a string by _Checkpoints. Never
        # expose a type object or permit __name__ on arbitrary objects.
        if (node.attr == '__name__' and isinstance(node.ctx, ast.Load)
                and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                and node.value.func.id == 'type' and len(node.value.args) == 1
                and not isinstance(node.value.args[0], ast.Starred) and not node.value.keywords):
            self.visit(node.value.args[0])
            return
        # format/format_map can traverse attributes inside a format string.
        if node.attr.startswith('_') or node.attr in ('format', 'format_map', 'mro'):
            hint = ' Use an f-string instead.' if node.attr in ('format', 'format_map') else ''
            raise BrowserCodeError(f'Line {node.lineno}: attribute {node.attr!r} is not available.{hint}')
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            raise BrowserCodeError('Use Playwright methods instead of assigning object attributes.')
        self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        if node.type is None:
            raise BrowserCodeError('Bare except is not allowed; it would intercept cancellation.')
        if node.name:
            self._check_name(node.name)
        self.generic_visit(node)


class _Checkpoints(ast.NodeTransformer):
    """Async scopes yield; sync helpers check the same wall-clock deadline."""
    def __init__(self):
        self.is_async = True

    def tick(self):
        name = '_checkpoint' if self.is_async else '_sync_checkpoint'
        call = ast.Call(ast.Name(name, ast.Load()), [], [])
        return ast.Await(call) if self.is_async else call

    def visit_Attribute(self, node):
        if node.attr == '__name__':  # Only type(expr).__name__ passes validation.
            return ast.copy_location(ast.Call(ast.Name('_type_name', ast.Load()),
                                              [self.visit(node.value.args[0])], []), node)
        return self.generic_visit(node)

    def visit_GeneratorExp(self, node):
        # An injected await would turn a normal generator into an async
        # generator, breaking consumers such as sum(), any() and next().
        enclosing = self.is_async
        self.is_async = False
        self.generic_visit(node)
        self.is_async = enclosing
        return node

    def _function(self, node, is_async):
        # Defaults/annotations are evaluated in the enclosing scope.
        node.args = self.visit(node.args)
        if node.returns is not None:
            node.returns = self.visit(node.returns)
        enclosing = self.is_async
        self.is_async = is_async
        node.body = [self.visit(item) for item in node.body]
        node.body.insert(0, ast.Expr(self.tick()))
        self.is_async = enclosing
        if is_async:
            # Track helper coroutines as well as Playwright operations, so a
            # missing await fails cleanly and does not leak coroutine warnings.
            node.decorator_list = [ast.Name('_track_helper', ast.Load())]
        return node

    def visit_FunctionDef(self, node):
        return self._function(node, False)

    def visit_AsyncFunctionDef(self, node):
        return self._function(node, True)

    def visit_Lambda(self, node):
        node.args = self.visit(node.args)
        enclosing = self.is_async
        self.is_async = False
        body = self.visit(node.body)
        node.body = ast.Subscript(ast.Tuple([self.tick(), body], ast.Load()),
                                  ast.Constant(1), ast.Load())
        self.is_async = enclosing
        return node

    def visit_For(self, node):
        self.generic_visit(node)
        node.body.insert(0, ast.Expr(self.tick()))
        return node

    visit_While = visit_For
    visit_AsyncFor = visit_For

    def visit_comprehension(self, node):
        self.generic_visit(node)
        node.ifs.insert(0, self.tick())
        return node


def _bounded_range(*args):
    result = range(*args)
    try:
        if len(result) <= 10000:
            return result
    except OverflowError:
        pass
    raise BrowserCodeError('BrowserCode range is limited to 10000 items; narrow the operation.')


def _compile(code):
    if len(code) > _MAX_CODE_CHARS:
        raise BrowserCodeError('BrowserCode Python source exceeds 50000 characters.')
    if not code.strip():
        raise BrowserCodeError('BrowserCode must not be empty.')
    try:
        tree = ast.parse(code.strip(), filename='<browser_code>', mode='exec')
    except SyntaxError as error:
        raise BrowserCodeError(
            f'Executing JavaScript scripts is prohibited. Use Python Playwright only (line {error.lineno}).'
        ) from error
    _Validate().visit(tree)
    tree = _Checkpoints().visit(tree)
    # A single expression is convenient for simple queries; multi-line code uses return.
    if len(tree.body) == 1 and isinstance(tree.body[0], ast.Expr):
        tree.body[0] = ast.Return(tree.body[0].value)
    wrapper = ast.AsyncFunctionDef(
        name='_run', args=ast.arguments(posonlyargs=[], args=[ast.arg(arg='page'), ast.arg(arg='params')],
            kwonlyargs=[], kw_defaults=[], defaults=[]),
        body=tree.body or [ast.Pass()], decorator_list=[],
    )
    module = ast.fix_missing_locations(ast.Module(body=[wrapper], type_ignores=[]))
    return compile(module, '<browser_code>', 'exec')


def _prepare_script(code, script_path, activity):
    """Compile the exact workspace source on each call, including after edits."""
    if script_path is None:
        if code is None:
            raise BrowserCodeError('BrowserCode requires code or script_path.')
        return _compile(code)
    workspace = getattr(_snippet, 'workspace', None)
    if workspace is None:
        raise BrowserCodeError('A script_path requires an active task workspace.')
    saving = code is not None
    shared = getattr(_snippet, 'shared_root', None)
    root = shared if shared and not saving and Path(script_path).is_absolute() else workspace
    path = _workspace_path(root, workspace / script_path)
    if (not saving or path.exists()) and not path.is_file():
        raise BrowserCodeError(f'Expected a regular script file in the workspace: {script_path}')
    if not saving:
        with path.open(encoding='utf-8', newline='') as source:
            code = source.read(_MAX_CODE_CHARS + 1)
    compiled = _compile(code)
    if saving:
        # Invalid replacements leave a working script intact. A runtime failure
        # still leaves the checked source available for inspection and repair.
        atomic_text(path, code)
    activity.update(script_path=path.relative_to(root).as_posix(),
                    script_mode='saved' if saving else 'loaded',
                    script_sha256=hashlib.sha256(code.encode('utf-8')).hexdigest())
    return compiled


async def execute_python(code: str | None, target: Any, *, timeout_seconds: float = BROWSER_CODE_TIMEOUT_SECONDS,
                         activity: dict[str, Any] | None = None, script_path: str | None = None,
                         params: dict[str, Any] | None = None):
    deadline = time.monotonic() + timeout_seconds
    access = _Access(deadline=deadline, activity=activity)
    compiled = _prepare_script(code, script_path, access.activity)
    # Tests can substitute the bridge; normal execution wraps the current top-level async API Page.
    raw_page = _as_async_target(target)
    if getattr(_snippet, 'shared_root', None):
        access.assigned_page = raw_page._impl_obj
    page = access.wrap(raw_page)

    def sync_checkpoint():
        access.check_callback_error()
        if time.monotonic() >= deadline:
            raise _ExecutionDeadline()
        return True

    async def checkpoint():
        sync_checkpoint()
        await asyncio.sleep(0)
        sync_checkpoint()
        return True

    def track_helper(function):
        @functools.wraps(function)
        def call(*args, **kwargs):
            coroutine = function(*args, **kwargs)
            access.pending.append(coroutine)
            return coroutine
        return call

    namespace = {'__builtins__': {
        '__import__': builtins.__import__,
        'str': str, 'int': int, 'float': float, 'bool': bool, 'list': list,
        'dict': dict, 'tuple': tuple, 'set': set, 'len': len, 'range': _bounded_range,
        'isinstance': isinstance, 'repr': repr, 'map': map, 'filter': filter,
        'iter': iter, 'next': next, 'frozenset': frozenset, 'slice': slice,
        'bytes': bytes, 'bytearray': bytearray, 'ord': ord, 'chr': chr, 'divmod': divmod,
        'open': _workspace_open,
        'enumerate': enumerate, 'zip': zip, 'sorted': sorted, 'reversed': reversed,
        'min': min, 'max': max, 'sum': sum, 'abs': abs, 'round': round,
        'any': any, 'all': all, 'Exception': Exception, 'ValueError': ValueError,
        'RuntimeError': RuntimeError, 'TypeError': TypeError, 'TimeoutError': TimeoutError,
        'LookupError': LookupError, 'KeyError': KeyError, 'IndexError': IndexError,
        'OSError': OSError, 'FileNotFoundError': FileNotFoundError, 'PermissionError': PermissionError,
        'AttributeError': AttributeError, 'StopIteration': StopIteration, 'AssertionError': AssertionError,
    }, '_checkpoint': checkpoint, '_sync_checkpoint': sync_checkpoint,
        '_track_helper': track_helper, '_type_name': lambda obj: type(obj).__name__}
    exec(compiled, namespace)
    try:
        # Checkpoints alone cannot interrupt a pending Playwright read or a long await.
        timer = asyncio.timeout(max(0, deadline - time.monotonic()))
        try:
            async with timer:
                result = await namespace['_run'](page, copy.deepcopy(params) if params is not None else {})
                await access.close()
                sync_checkpoint()
        except TimeoutError:
            if not timer.expired():
                raise
            raise _ExecutionDeadline() from None
        if access.cleanup():
            raise BrowserCodeError('A Playwright operation or async helper was not awaited. '
                                   'Use await for async helpers, actions and reads.')
        if isinstance(result, _Facade) and result._kind == 'response':
            # A single `await page.goto(...)` should report navigation success,
            # not fail after navigation merely because Playwright returns Response.
            result = {key: getattr(result, key) for key in ('url', 'status', 'ok')}
        try:
            json.dumps(result, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise BrowserCodeError('Return JSON-serializable data, not a Locator, coroutine, or browser handle.') from error
        return result
    except _ExecutionDeadline:
        raise asyncio.TimeoutError(f'BrowserCode execution deadline exceeded after {timeout_seconds:g}s.') from None
    finally:
        try:
            await access.close()
        finally:
            access.cleanup()
