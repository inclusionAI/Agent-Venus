"""MCP JSON-RPC over WebSocket, plus a capability-protected CDP relay.

No browser binary or remote-debugging port is needed. The extension owns Chrome.
Execution is local, with the current user's privileges, not an OS sandbox.
"""
import argparse
import asyncio
import base64
import contextlib
import errno
import json
import logging
from logging.handlers import RotatingFileHandler
import mimetypes
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import sys
from urllib.parse import urlsplit

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed
from .file_review import REVIEW_PARAMS, review_file
from .playwright_code import BROWSER_CODE_TIMEOUT_SECONDS
from .memory_session import MemorySession
from .workspace_files import WorkspaceTracker
from .site_skills import SiteSkillStore
from .review_session import ReviewClient, learn
from .skill_search import TaskSkills
from .artifacts import inventory, artifact_status, open_folder

VERSION = '2025-11-25'
MAX_FILE = 20 * 1024 * 1024
TOOLS = [
    {'name': 'command', 'description': 'Execute a shell command in the task workspace.',
     'inputSchema': {'type': 'object', 'properties': {'cmd': {'type': 'string', 'minLength': 1}}, 'required': ['cmd'], 'additionalProperties': False}},
    {'name': 'browser_code', 'description': 'Execute an async Python function body with the connected Playwright page. Top-level await and return are supported.',
     'inputSchema': {'type': 'object', 'properties': {
         'code': {'type': 'string', 'minLength': 1}, 'script_path': {'type': 'string', 'minLength': 1},
         'params': {'type': 'object'}}, 'anyOf': [{'required': ['code']}, {'required': ['script_path']}], 'additionalProperties': False}},
]


def task_directory(root, conversation):
    if not isinstance(conversation, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', conversation):
        raise ValueError('Invalid conversation ID')
    path = root / ('task-' + conversation)
    path.mkdir(parents=True, exist_ok=True)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Workspace escapes configured root')
    return path.resolve()


def file_path(root, value):
    if not isinstance(value, str) or not value or '\\' in value or '\0' in value:
        raise ValueError('Expected a workspace path')
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    if path == root or not path.is_relative_to(root):
        raise ValueError('Path must stay within the task workspace')
    return path


def command_files(directory):
    files = {}
    for root, folders, names in os.walk(directory):
        folders[:] = [name for name in folders if name not in {'.tmp', '.playwright-cli'}]
        for name in names:
            path = Path(root) / name
            relative = path.relative_to(directory).as_posix()
            if relative in {'plan.json', 'plan.md'} or path.is_symlink() or not path.is_file():
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            files[relative] = (stat.st_mtime_ns, stat.st_size)
    return files


def command_products(directory, before, result):
    after = command_files(directory)
    changed = sorted((p for p in after if after[p] != before.get(p)), key=lambda p: after[p][0], reverse=True)[:20]
    products = [{'type': 'text', 'text': result[k].strip(), 'stream': k} for k in ('stdout', 'stderr') if result[k].strip()]
    for path in changed:
        mime = mimetypes.guess_type(path)[0]
        products.append({'type': 'image', 'path': path, 'mime_type': mime} if mime in {'image/png', 'image/jpeg', 'image/webp'} else {'type': 'file', 'path': path})
    return dict(products=products, artifactPaths=[str(directory / p) for p in changed])


async def run_process(args, cwd, *, input_data=None, timeout=3, shell=False):
    options = dict(cwd=cwd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                   stderr=asyncio.subprocess.PIPE)
    if os.name == 'posix':
        options['start_new_session'] = True
    elif os.name == 'nt':
        import subprocess
        options['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    # Snippets use this Python interpreter and can import installed packages.
    env = os.environ.copy()
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
    env['PYTHONPATH'] = str(Path(__file__).resolve().parent.parent)
    env['PYTHONIOENCODING'] = 'utf-8'
    options['env'] = env
    process = await (asyncio.create_subprocess_shell(args, **options) if shell
                     else asyncio.create_subprocess_exec(*args, **options))
    async def collect():
        stdout, stderr = await process.communicate(input=input_data or b'')
        return {'stdout': stdout.decode('utf-8', errors='replace'),
                'stderr': stderr.decode('utf-8', errors='replace'), 'exit_code': process.returncode}
    collection = asyncio.create_task(collect())
    try:
        return await asyncio.wait_for(collection, timeout)
    except TimeoutError:
        raise ValueError(f'Execution timed out after {timeout}s; earlier effects may have completed. Inspect before retrying.') from None
    finally:
        # Kill the entire group, including children left behind by a finished shell.
        if os.name == 'posix':
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        elif process.returncode is None:
            killer = await asyncio.create_subprocess_exec('taskkill', '/PID', str(process.pid), '/T', '/F', stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await killer.wait()
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
        await process.wait()
        collection.cancel()
        await asyncio.gather(collection, return_exceptions=True)


class Peer:
    def __init__(self, service, ws):
        self.service, self.ws = service, ws
        self.authenticated = self.ready = False
        self.pending, self.tasks = {}, {}
        self.cdp = None
        self.capability = None
        self.counter = 0
        self.execution_lock = asyncio.Lock()
        self.tracker = WorkspaceTracker()
        self.run_key = self.memory = self.skills = None

    def harness(self, directory, data):
        operation, run_id = data['operation'], data['runId']
        key = (directory, run_id)
        if self.run_key != key:
            self.run_key = key
            self.memory = None
            self.skills = TaskSkills(self.service.catalog)
        if operation == 'observe_files':
            return self.tracker.render(run_id, str(directory), data['step'])
        if operation == 'search_skills':
            return self.skills.search(data['queries'], data['step'])
        if operation == 'load_skills':
            return self.skills.load(data['ids'], data['step'])
        if self.memory is None:
            self.memory = MemorySession(directory, run_id)
        if operation == 'memory_inherit':
            return self.memory.inherit(data)
        if operation == 'memory_prepare':
            return self.memory.prepare(data)
        if operation == 'memory_commit':
            return self.memory.commit(data)
        return self.memory.memory.render(data['budget'])

    async def send(self, value):
        await self.ws.send(json.dumps(value, ensure_ascii=False))

    async def reverse(self, method, params):
        self.counter += 1
        ident = f'server-{self.counter}'
        future = asyncio.get_running_loop().create_future()
        self.pending[ident] = future
        try:
            await self.send({'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params})
            return await asyncio.wait_for(future, 1800 if method == 'venus/review_model' else 65)
        finally:
            self.pending.pop(ident, None)

    async def run(self):
        try:
            async for raw in self.ws:
                try:
                    message = json.loads(raw)
                    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
                        raise ValueError('Expected a JSON-RPC 2.0 object')
                except (ValueError, TypeError):
                    await self.send({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Invalid JSON-RPC message'}})
                    continue
                ident, method = message.get('id'), message.get('method')
                if method is None:
                    future = self.pending.get(ident)
                    if future and not future.done():
                        if 'error' in message:
                            future.set_exception(ValueError(message['error'].get('message', 'Extension error')))
                        else:
                            future.set_result(message.get('result', {}))
                    continue
                if ident is None:
                    if method == 'notifications/initialized' and self.authenticated:
                        self.ready = True
                    elif method == 'notifications/cancelled':
                        task = self.tasks.get(message.get('params', {}).get('requestId'))
                        if task:
                            task.cancel()
                    elif method == 'venus/cdp_event' and self.ready and self.cdp:
                        with contextlib.suppress(ConnectionClosed):
                            await self.cdp.send(json.dumps(message['params']))
                    continue
                if ident in self.tasks:
                    await self.send({'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32600, 'message': 'Duplicate active request ID'}})
                    continue
                task = asyncio.create_task(self.respond(message))
                self.tasks[ident] = task
                task.add_done_callback(lambda _, key=ident: self.tasks.pop(key, None))
        except ConnectionClosed:
            pass
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError('Extension disconnected'))
            for task in list(self.tasks.values()):
                task.cancel()
            await asyncio.gather(*list(self.tasks.values()), return_exceptions=True)
            if self.cdp:
                await self.cdp.close()
            if self.capability:
                self.service.relays.pop(self.capability, None)

    async def respond(self, message):
        try:
            result = await self.dispatch(message['method'], message.get('params', {}))
            response = {'result': result}
        except asyncio.CancelledError:
            response = {'error': {'code': -32800, 'message': 'Cancelled; earlier effects may have completed'}}
        except Exception as error:
            response = {'error': {'code': -32602, 'message': str(error)}}
        with contextlib.suppress(Exception):
            await self.send({'jsonrpc': '2.0', 'id': message['id'], **response})

    async def dispatch(self, method, params):
        if method == 'initialize':
            if self.authenticated:
                raise ValueError('Already initialized')
            token = params.get('_meta', {}).get('venus/token', '')
            if not isinstance(token, str) or not secrets.compare_digest(token, self.service.token):
                raise ValueError('Invalid local service token')
            self.authenticated = True
            return {'protocolVersion': VERSION, 'capabilities': {'tools': {}, 'experimental': {'venus/cdp': {}, 'venus/workspace': {}, 'venus/service': {'instanceId': self.service.instance_id, 'background': self.service.background}}},
                    'serverInfo': {'name': 'venus-local-mcp', 'version': '0.1.0'}}
        if not self.ready:
            raise ValueError('Initialize and send notifications/initialized first')
        if method == 'ping':
            return {}
        if method == 'tools/list':
            return {'tools': TOOLS}
        if method == 'venus/workspace':
            operation = params.get('operation')
            if operation == 'learn_skills':
                client = ReviewClient(self, asyncio.get_running_loop())
                async with self.service.review_lock:
                    return await asyncio.to_thread(learn, params, self.service.catalog, client)
            if operation in ('review', 'observe_files', 'search_skills', 'load_skills',
                             'memory_inherit', 'memory_prepare', 'memory_commit', 'memory_render'):
                directory = task_directory(self.service.root, params.get('conversationId'))
                lock = self.service.locks.setdefault(str(directory), asyncio.Lock())
                async with lock:
                    if operation != 'review':
                        return await asyncio.to_thread(self.harness, directory, params)
                    args = {key: params[key] for key in REVIEW_PARAMS if key in params}
                    args['file_name'] = params['path']
                    parts, metadata = await asyncio.to_thread(
                        review_file, directory, args, timeout=120, large_budget=params.get('largeBudget', 0),
                        browser_limit=MAX_FILE if params.get('browserPreview') is True else 0)
                    return {'products': parts, 'metadata': metadata}
            if operation in ('artifact_inventory', 'artifact_status', 'open_folder'):
                directory = task_directory(self.service.root, params.get('conversationId'))
                if params.get('expectedWorkspace') and params['expectedWorkspace'] != str(directory):
                    raise ValueError('本地工作目录已变更，请切回生成该文件时的工作目录')
                if operation == 'artifact_inventory':
                    # Wait for cancelled command/Python processes to finish cleanup.
                    lock = self.service.locks.setdefault(str(directory), asyncio.Lock())
                    async with lock:
                        return await asyncio.to_thread(inventory, directory)
                if operation == 'artifact_status':
                    return await asyncio.to_thread(artifact_status, directory, params.get('paths'))
                return await open_folder(directory, params.get('path', ''))
            return self.workspace(params)
        if method != 'tools/call':
            raise ValueError('Unknown method: ' + method)
        try:
            name, arguments = params.get('name'), params.get('arguments', {})
            meta = params.get('_meta', {})
            directory = task_directory(self.service.root, meta.get('conversationId'))
            if name == 'command' and set(arguments) == {'cmd'}:
                code = arguments['cmd']
                if not isinstance(code, str) or not code.strip() or len(code) > 100000:
                    raise ValueError('Expected nonempty code of at most 100000 characters')
            elif name == 'browser_code':
                fields = set(arguments)
                if (fields - {'code', 'script_path', 'params'} or not fields & {'code', 'script_path'}
                        or any(not isinstance(arguments[k], str) or not arguments[k].strip()
                               for k in fields - {'params'}) or not isinstance(arguments.get('params', {}), dict)):
                    raise ValueError('Expected code or script_path and optional params object')
            else:
                raise ValueError('Invalid tool name or arguments')
            lock = self.service.locks.setdefault(str(directory), asyncio.Lock())
            async with self.execution_lock, lock:
                if name == 'command':
                    before = await asyncio.to_thread(command_files, directory)
                    value = await run_process(code, directory, shell=True)
                    failed = value['exit_code'] != 0
                    if failed:
                        streams = [key + ':\n' + value[key] for key in ('stdout', 'stderr') if value[key]]
                        value['error'] = '\n'.join([f"Command exited with {value['exit_code']}.", *streams,
                                                    f"exit_code={value['exit_code']}"])
                    else:
                        value.update(await asyncio.to_thread(command_products, directory, before, value))
                else:
                    if not isinstance(meta.get('targetId'), str) or not meta['targetId']:
                        raise ValueError('browser_code requires the selected target ID')
                    await self.reverse('venus/cdp_reset', {})
                    self.capability = secrets.token_urlsafe(32)
                    self.service.relays[self.capability] = self
                    request = {**arguments, 'target_id': meta['targetId'],
                               'endpoint': f'ws://127.0.0.1:{self.service.port}/cdp/{self.capability}'}
                    try:
                        # pythonw hosts the Windows background service, but workers
                        # require python.exe's standard streams for JSON and logs.
                        python = Path(sys.executable)
                        if python.name.lower() == 'pythonw.exe':
                            python = python.with_name('python.exe')
                        # Allow three extra seconds for worker startup, CDP connection and cleanup.
                        output = await run_process([str(python), '-m', 'venus_mcp.worker'], directory,
                                                   input_data=(json.dumps(request) + '\n').encode(),
                                                   timeout=BROWSER_CODE_TIMEOUT_SECONDS + 3)
                        if output['exit_code']:
                            raise ValueError(output['stderr'] or 'Python worker failed')
                        value = json.loads(output['stdout'])
                        if output['stderr']:
                            value['logs'] = output['stderr']
                        failed = 'error' in value
                    finally:
                        self.service.relays.pop(self.capability, None)
                        self.capability = None
                        if self.cdp:
                            await self.cdp.close()
                return {'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False)}], 'structuredContent': value, 'isError': failed}
        except asyncio.CancelledError:
            raise
        except Exception as error:
            return {'content': [{'type': 'text', 'text': str(error)}], 'isError': True}

    def workspace(self, params):
        directory = task_directory(self.service.root, params.get('conversationId'))
        method = params.get('operation')
        if method == 'info':
            return {'harness': 2, 'memoryInheritance': True, 'skills': bool(self.service.catalog.available()), 'name': directory.name, 'storage': 'local', 'path': str(directory), 'root_path': str(self.service.root), 'path_kind': 'absolute', 'absolute_path': str(directory), 'permission': 'granted'}
        if method == 'list':
            path = file_path(directory, params['path']) if params.get('path') else directory
            return [{'name': p.name, 'kind': 'directory' if p.is_dir() else 'file'} for p in sorted(path.iterdir()) if not p.is_symlink()][:1000]
        path = file_path(directory, params.get('path'))
        if method == 'read':
            if path.stat().st_size > MAX_FILE:
                raise ValueError('File exceeds 20 MB')
            return {'data': base64.b64encode(path.read_bytes()).decode(), 'type': mimetypes.guess_type(path)[0] or 'application/octet-stream'}
        if method in ('write', 'saveDownload'):
            data = base64.b64decode(params.get('data', ''), validate=True)
            if len(data) > MAX_FILE:
                raise ValueError('File exceeds 20 MB')
            path.parent.mkdir(parents=True, exist_ok=True)
            if method == 'saveDownload':
                base = path
                for n in range(10000):
                    path = base if n == 0 else base.with_name(f'{base.stem} ({n}){base.suffix}')
                    try:
                        with path.open('xb') as handle:
                            handle.write(data)
                        break
                    except FileExistsError:
                        continue
                else:
                    raise ValueError('No available download filename')
            else:
                temporary = path.with_name('.venus-' + secrets.token_hex(12))
                try:
                    temporary.write_bytes(data)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            return {'path': path.relative_to(directory).as_posix(), 'bytes': len(data)}
        raise ValueError('Unknown workspace operation')


class Service:
    def __init__(self, root, token, port=38765):
        self.root, self.token, self.port = Path(root).expanduser().resolve(), token, port
        self.instance_id = secrets.token_hex(16)
        catalog = os.environ.get('VENUS_SITE_SKILL_DIR')
        self.catalog = SiteSkillStore(catalog or Path.home() / '.venus-mcp' / 'skills')
        self.review_lock = asyncio.Lock()
        self.background = False
        self.relays, self.locks = {}, {}
        self.root.mkdir(parents=True, exist_ok=True)

    async def handle(self, ws):
        origin = ws.request.headers.get('Origin')
        if origin and not re.fullmatch(r'chrome-extension://[a-p]{32}', origin):
            await ws.close(1008, 'Extension origins only')
            return
        path = urlsplit(ws.request.path).path
        if path == '/mcp':
            await Peer(self, ws).run()
            return
        capability = path.removeprefix('/cdp/') if path.startswith('/cdp/') else ''
        peer = self.relays.get(capability)
        if not peer or peer.cdp is not None:
            await ws.close(1008, 'Invalid CDP capability')
            return
        peer.cdp = ws
        tasks = set()
        async def forward(message):
            try:
                result = await peer.reverse('venus/cdp', {'message': message})
                reply = {'result': result}
            except Exception as error:
                reply = {'error': {'code': -32000, 'message': str(error)}}
            with contextlib.suppress(Exception):
                await ws.send(json.dumps({'id': message['id'], **({'sessionId': message['sessionId']} if 'sessionId' in message else {}), **reply}))
        try:
            async for raw in ws:
                task = asyncio.create_task(forward(json.loads(raw)))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        except ConnectionClosed:
            pass
        finally:
            peer.cdp = None
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


@contextlib.asynccontextmanager
async def listen(service, preferred_port):
    """Reserve the selected port until the WebSocket server owns the socket."""
    if type(preferred_port) is not int or not 0 <= preferred_port <= 65535:
        raise ValueError('Port must be an integer between 0 and 65535')
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == 'posix':
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        elif hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(('127.0.0.1', preferred_port))
        except OSError as error:
            if error.errno not in (errno.EADDRINUSE, 10048):
                raise
            listener.bind(('127.0.0.1', 0))
        listener.listen(socket.SOMAXCONN)
        listener.setblocking(False)
        service.port = listener.getsockname()[1]
        async with serve(service.handle, sock=listener, max_size=32*1024*1024,
                         ping_interval=20, close_timeout=3) as server:
            yield server
    finally:
        listener.close()


def save_config(path, saved):
    temporary = path.with_name(path.name + '.' + secrets.token_hex(12))
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(saved, handle, indent=2)
            handle.write('\n')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


async def start(args):
    config = Path(args.config).expanduser()
    config.parent.mkdir(parents=True, exist_ok=True)
    if config.exists():
        saved = json.loads(config.read_text())
    else:
        saved = {'token': secrets.token_urlsafe(32)}
        fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as handle:
            json.dump(saved, handle)
    if not isinstance(saved.get('token'), str) or len(saved['token']) < 32:
        raise ValueError('Config token must contain at least 32 characters')
    preferred_port = args.port if args.port is not None else saved.get('port', 38765)
    service = Service(args.workspace, saved['token'])
    service.background = getattr(args, 'background', False)
    async with listen(service, preferred_port):
        endpoint = f'ws://127.0.0.1:{service.port}/mcp'
        saved.update(port=service.port, endpoint=endpoint, instance_id=service.instance_id)
        save_config(config, saved)
        if preferred_port and service.port != preferred_port and not service.background:
            print(f'Port {preferred_port} is in use; selected free port {service.port}.', flush=True)
        if service.background:
            logging.info('Venus MCP is ready at %s; config: %s; workspace: %s', endpoint, config, service.root)
        else:
            print(f'Venus MCP is ready.\n'
                  f'Open the extension Settings and copy these two values:\n'
                  f'  Local service URL / 本地服务地址: {endpoint}\n'
                  f'  Connection token / 本地服务连接密钥: {saved["token"]}\n'
                  f'Click Test local service, then Save / 点击“测试本地服务”，然后保存。\n'
                  f'Workspace: {service.root}\nConfig: {config}\n'
                  f'Foreground mode; use venus-mcp-service install for background operation.', flush=True)
        task = asyncio.current_task()
        loop = asyncio.get_running_loop()
        if os.name == 'posix':
            loop.add_signal_handler(signal.SIGTERM, task.cancel)
        try:
            await asyncio.Future()
        finally:
            if os.name == 'posix':
                loop.remove_signal_handler(signal.SIGTERM)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=None,
                        help='Preferred port (default: saved port, then 38765); '
                             'if occupied, use a free port. Use 0 for OS allocation.')
    parser.add_argument('--workspace', default=str(Path.home() / 'VenusWorkspace'))
    parser.add_argument('--config', default=str(Path.home() / '.venus-mcp' / 'config.json'))
    parser.add_argument('--background', action='store_true', help='Managed background mode; suppress token output')
    parser.add_argument('--log-file', type=Path, help='Rotating UTF-8 log file')
    args = parser.parse_args()
    if args.log_file:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(args.log_file, maxBytes=3*1024*1024, backupCount=2, encoding='utf-8')
        logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(message)s')
    try:
        asyncio.run(start(args))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except Exception:
        logging.exception('Venus MCP startup/runtime failed')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
