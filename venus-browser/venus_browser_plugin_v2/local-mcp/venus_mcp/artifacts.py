"""Local artifact metadata and user-initiated folder opening; no model tools."""
import asyncio
import os
from pathlib import Path
import platform
import stat
import time

IGNORED_DIRECTORIES = {'node_modules', 'venv', '__pycache__', 'trajectory'}
IGNORED_SUFFIXES = {'.pyc', '.pyo', '.tmp', '.part', '.crdownload', '.swp'}


def artifact_path(root, value):
    if not isinstance(value, str) or not value or '\\' in value or '\0' in value:
        raise ValueError('Invalid artifact path')
    relative = Path(value)
    if relative.is_absolute() or any(part in ('.', '..') for part in value.split('/')):
        raise ValueError('Artifact path must stay within the task workspace')
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError('Artifact symlinks are not supported')
    if not path.resolve().is_relative_to(root.resolve()) or path.resolve() == root.resolve():
        raise ValueError('Artifact path must stay within the task workspace')
    return path


def metadata(root, path, info):
    return {'path': path.relative_to(root).as_posix(), 'name': path.name, 'size': info.st_size,
            'modifiedMs': info.st_mtime_ns // 1_000_000,
            'fingerprint': f'{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}'}


def inventory(root, *, max_entries=10000, timeout=3):
    """Bounded recursive stat scan; never read file contents or follow symlinks."""
    root = Path(root)
    files, pending, complete = [], [(root, 0)], True
    visited = 0
    deadline = time.monotonic() + timeout
    while pending:
        folder, depth = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    visited += 1
                    if visited > max_entries or time.monotonic() > deadline:
                        return {'files': files, 'complete': False, 'workspacePath': str(root)}
                    if entry.name.startswith(('.', '~$')) or entry.is_symlink():
                        continue
                    path = Path(entry.path)
                    try:
                        # Also reject symlinked parent directories replaced during a scan.
                        artifact_path(root, path.relative_to(root).as_posix())
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name in IGNORED_DIRECTORIES:
                                continue
                            if depth >= 20:
                                complete = False
                            else:
                                pending.append((path, depth + 1))
                        elif entry.is_file(follow_symlinks=False):
                            if (path == root/'plan.json') or path.suffix.lower() in IGNORED_SUFFIXES:
                                continue
                            files.append(metadata(root, path, entry.stat(follow_symlinks=False)))
                    except (OSError, ValueError):
                        complete = False
        except OSError:
            complete = False
    return {'files': files, 'complete': complete, 'workspacePath': str(root)}


def artifact_status(root, paths):
    if not isinstance(paths, list) or len(paths) > 10000:
        raise ValueError('Expected at most 10000 artifact paths')
    result = []
    for value in paths:
        try:
            path = artifact_path(root, value)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('文件已不是普通文件')
            result.append({'path': value, 'exists': True, **metadata(root, path, info)})
        except FileNotFoundError:
            result.append({'path': value, 'exists': False, 'reason': '文件已移动或删除'})
        except (OSError, ValueError) as error:
            result.append({'path': value, 'exists': False, 'reason': str(error)})
    return result


async def open_folder(root, value):
    root = Path(root)
    if value:
        path = artifact_path(root, value)
        if not path.is_file():
            raise ValueError('文件已移动或删除，无法打开其所在文件夹')
        folder = path.parent
    else:
        folder = root
    system = platform.system()
    if system == 'Windows':
        # Only directories reach startfile; never execute an artifact or a shell.
        await asyncio.to_thread(os.startfile, str(folder))
    else:
        if system == 'Darwin':
            # Reveal in Finder instead of opening the default handler (a parent
            # directory ending in .app must never launch as an application).
            command = ['open', '-R', str(path)] if value else ['open', '-a', 'Finder', str(folder)]
        elif system == 'Linux':
            command = ['xdg-open', str(folder)]
        else:
            raise ValueError('此系统暂不支持打开文件夹')
        process = await asyncio.create_subprocess_exec(*command,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        try:
            code = await asyncio.wait_for(process.wait(), 2)
            if code:
                raise RuntimeError('无法打开文件夹，请确认本机有可用的图形桌面和文件管理器')
        except TimeoutError:
            # Some file managers keep the launcher alive while their window is open.
            pass
    return {'path': str(folder), 'requested': True}
