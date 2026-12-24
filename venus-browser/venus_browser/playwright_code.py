"""Restricted Python snippets against the already-connected Playwright page.

Public Page methods and installed Python imports are unrestricted. Other
facades and syntax checks remain, but imports can access files/processes/network:
this is not an OS sandbox. Browser actions remain subject to the task policy.
"""
from __future__ import annotations

import ast
import asyncio
import builtins
import functools
import inspect
import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .workspace_downloads import download_failure, save_download_as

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
_ELEMENT_TIMEOUT_MS = 3000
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
_active_workspace = None


def _check_workspace_directory(event, args):
    if event not in ('os.mkdir', 'os.chdir'):
        return
    workspace = _active_workspace
    if workspace is None:
        return
    path = args[0]
    if isinstance(path, int):  # os.fchdir
        target = Path(f'/proc/self/fd/{path}').resolve(strict=True)
    else:
        target = Path(os.fsdecode(path))
        if event == 'os.mkdir' and not target.is_absolute() and args[2] != -1:
            target = Path(f'/proc/self/fd/{args[2]}').resolve(strict=True) / target
        target = target.resolve()
    if not target.is_relative_to(workspace):
        raise PermissionError(f'Directory must stay inside the task workspace: {path}')


sys.addaudithook(_check_workspace_directory)


@contextmanager
def browser_code_workspace(workspace):
    # Each benchmark worker runs one task at a time. Serialize synchronous
    # router calls as well because the current directory is process-wide.
    global _active_workspace
    with _workspace_lock:
        previous = os.getcwd()
        os.chdir(workspace)
        _active_workspace = workspace
        try:
            yield
        finally:
            _active_workspace = None
            os.chdir(previous)


class _ExecutionDeadline(BaseException):
    """Internal timeout that user `except Exception` cannot swallow."""


def _as_async_target(target):
    # Reuse the same transport, page and event loop. Do not start another browser.
    from playwright.async_api import Page
    return Page(target._impl_obj)


class _Access:
    def __init__(self, deadline=None, dialog_manager=None, workspace=None):
        self.pending = []
        self.workspace = Path(workspace).resolve() if workspace is not None else None
        self.dialog_manager = dialog_manager
        self.owned_dialogs = {}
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
            if event == 'dialog' and self.dialog_manager is not None and args:
                dialog = args[0]
                if self.closed:
                    self.dialog_manager.adopt(dialog)
                    return
                self.owned_dialogs[dialog._impl_obj] = dialog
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
        if self.dialog_manager is not None:
            for dialog in self.owned_dialogs.values():
                self.dialog_manager.adopt(dialog)
        self.owned_dialogs.clear()

    def wrap(self, value):
        from playwright import async_api as api
        from playwright import sync_api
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
            # Context-manager syntax is still governed by _Validate.
            return value
        if value is None or type(value) in (str, bool, int, float, bytes):
            return value
        if isinstance(value, (list, tuple)):
            return [self.wrap(item) for item in value]
        if isinstance(value, dict):
            return {key: self.wrap(item) for key, item in value.items()}
        raise BrowserCodeError('This Playwright return type is not exposed; return plain data instead.')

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


class _DownloadExpectation:
    """Route downloads from expect_download through the same workspace facade."""

    def __init__(self, manager, access):
        self._manager = manager
        self._access = access

    async def __aenter__(self):
        self._event = await self._manager.__aenter__()
        return self

    async def __aexit__(self, *args):
        return await self._manager.__aexit__(*args)

    @property
    async def value(self):
        return self._access.wrap(await self._event.value)

    def is_done(self):
        return self._event.is_done()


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
            if name == 'screenshot' and kwargs.get('path') is not None and self._access.workspace is not None:
                workspace = self._access.workspace
                path = (workspace / kwargs['path']).resolve()
                if not path.is_relative_to(workspace):
                    raise BrowserCodeError('Screenshot path must stay inside the task workspace.')
                kwargs['path'] = path
            # Per-call default: do not change shared Page/Context settings or
            # navigation waits. Some similarly named APIs have no timeout option.
            if name in _ELEMENT_WAIT_METHODS and kwargs.get('timeout') is None:
                if 'timeout' in inspect.signature(method).parameters:
                    kwargs['timeout'] = _ELEMENT_TIMEOUT_MS
            if name in ('on', 'once', 'remove_listener'):
                return self._access.listen(self._target, name, *args, **kwargs)
            if self._kind == 'page' and name == 'expect_download':
                return _DownloadExpectation(method(*args, **kwargs), self._access)
            if self._kind == 'page' and name in ('route', 'unroute', 'unroute_all'):
                if name == 'route':
                    coroutine = self._access.route(self._target, *args, **kwargs)
                else:
                    coroutine = self._access.unroute(
                        self._target, *args, all_owned=name == 'unroute_all', **kwargs)
                self._access.pending.append(coroutine)
                return coroutine
            if asyncio.iscoroutinefunction(method):
                async def invoke():
                    if self._target.__class__.__name__ == 'Download':
                        if name == 'save_as':
                            return await save_download_as(self._target, *args, **kwargs,
                                                          workspace=self._access.workspace)
                        if name == 'failure':
                            return await download_failure(self._target)
                    result = await method(*args, **kwargs)
                    if self._target.__class__.__name__ == 'Dialog' and name in ('accept', 'dismiss'):
                        self._access.owned_dialogs.pop(self._target._impl_obj, None)
                    return self._access.wrap(result)
                coroutine = invoke()
                self._access.pending.append(coroutine)
                return coroutine
            return self._access.wrap(method(*args, **kwargs))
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
    _forbidden = (ast.ClassDef, ast.Global, ast.Nonlocal,
                  ast.With, ast.AsyncWith, ast.Yield, ast.YieldFrom, ast.GeneratorExp)

    def visit_AsyncWith(self, node):
        call = node.items[0].context_expr
        if (len(node.items) == 1 and isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute) and call.func.attr == 'expect_download'
                and isinstance(call.func.value, ast.Name) and call.func.value.id == 'page'):
            return super().generic_visit(node)
        self.generic_visit(node)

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

    @staticmethod
    def _check_name(name):
        if name.startswith('_') and name != '_':
            raise BrowserCodeError('Private/reserved Python names are not available.')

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
        # format/format_map can traverse attributes inside a format string.
        if node.attr.startswith('_') or node.attr in ('format', 'format_map', 'mro'):
            raise BrowserCodeError('Private attributes and Python introspection are not available.')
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
    if len(code) > 50000:
        raise BrowserCodeError('BrowserCode Python source exceeds 50000 characters.')
    try:
        tree = ast.parse(code, filename='<browser_code>', mode='exec')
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
        name='_run', args=ast.arguments(posonlyargs=[], args=[ast.arg(arg='page')],
            kwonlyargs=[], kw_defaults=[], defaults=[]),
        body=tree.body or [ast.Pass()], decorator_list=[],
    )
    module = ast.fix_missing_locations(ast.Module(body=[wrapper], type_ignores=[]))
    return compile(module, '<browser_code>', 'exec')


async def execute_python(code: str, target: Any, *, timeout_seconds: float = 60.0,
                         dialog_manager=None, workspace=None):
    deadline = time.monotonic() + timeout_seconds
    compiled = _compile(code)
    access = _Access(deadline=deadline, dialog_manager=dialog_manager, workspace=workspace)
    # Tests can substitute the bridge; normal execution wraps the current top-level async API Page.
    page = access.wrap(_as_async_target(target))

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
        'enumerate': enumerate, 'zip': zip, 'sorted': sorted, 'reversed': reversed,
        'min': min, 'max': max, 'sum': sum, 'abs': abs, 'round': round,
        'any': any, 'all': all, 'Exception': Exception, 'ValueError': ValueError,
        'RuntimeError': RuntimeError, 'TypeError': TypeError, 'TimeoutError': TimeoutError,
    }, '_checkpoint': checkpoint, '_sync_checkpoint': sync_checkpoint,
        '_track_helper': track_helper}
    exec(compiled, namespace)
    try:
        result = await namespace['_run'](page)
        await access.close()
        sync_checkpoint()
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
        raise asyncio.TimeoutError('BrowserCode execution deadline exceeded.') from None
    finally:
        try:
            await access.close()
        finally:
            access.cleanup()
