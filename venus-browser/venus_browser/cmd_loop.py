"""Local command parsing, execution, and workspace change tracking."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


_IGNORED_WORKSPACE_DIRS = {".playwright-cli", ".tmp"}
_IGNORED_WORKSPACE_FILES = {"plan.md", "plan.json"}


@dataclass
class CommandResult:
    """Serializable result of one local command."""

    command: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    truncated: bool = False


def workspace_file_state(
    workspace: str | Path,
) -> dict[str, tuple[int, int]]:
    """Return mtime/size fingerprints for regular workspace files."""
    root = Path(workspace).resolve()
    state: dict[str, tuple[int, int]] = {}
    if not root.is_dir():
        return state
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            relative = path.relative_to(root)
            if any(part in _IGNORED_WORKSPACE_DIRS for part in relative.parts):
                continue
            if relative.as_posix() in _IGNORED_WORKSPACE_FILES:
                continue
            resolved = path.resolve()
            resolved.relative_to(root)
            stat = resolved.stat()
        except (OSError, ValueError):
            continue
        state[str(resolved)] = (stat.st_mtime_ns, stat.st_size)
    return state


def changed_workspace_files(
    workspace: str | Path,
    before: dict[str, tuple[int, int]],
) -> list[Path]:
    """Return newly created or modified workspace files, newest first."""
    after = workspace_file_state(workspace)
    changed = [
        path for path, fingerprint in after.items()
        if before.get(path) != fingerprint
    ]
    changed.sort(key=lambda path: after[path][0], reverse=True)
    return [Path(path) for path in changed]


def _truncate_streams(stdout: str, stderr: str, limit: int) -> tuple[str, str, bool]:
    """Bound combined command output while retaining useful head and tail text."""
    if limit <= 0 or len(stdout) + len(stderr) <= limit:
        return stdout, stderr, False

    stdout_budget = max(0, min(len(stdout), limit * 2 // 3))
    stderr_budget = max(0, limit - stdout_budget)

    def truncate(value: str, budget: int) -> str:
        if len(value) <= budget:
            return value
        if budget < 80:
            return value[:budget]
        head = budget * 2 // 3
        tail = budget - head - 32
        return value[:head] + "\n... output truncated ...\n" + value[-max(0, tail):]

    return truncate(stdout, stdout_budget), truncate(stderr, stderr_budget), True


class LocalCommandExecutor:
    """Execute model commands locally with a fixed workspace directory."""

    def __init__(self, workspace: str | Path, session_name: str,
                 timeout: int = 120, max_output_chars: int = 30000):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.session_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", session_name)
        self.timeout = timeout
        self.max_output_chars = max_output_chars

    def environment(self) -> dict[str, str]:
        env = os.environ.copy()
        env["BROWSER_VENUS_WORKSPACE"] = str(self.workspace)
        return env

    def execute(self, command: str) -> CommandResult:
        try:
            completed = subprocess.run(
                ["/bin/bash", "-c", command],
                cwd=self.workspace,
                env=self.environment(),
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
            stdout, stderr, truncated = _truncate_streams(
                completed.stdout,
                completed.stderr,
                self.max_output_chars,
            )
            return CommandResult(
                command=command,
                exit_code=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                truncated=truncated,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            stdout, stderr, truncated = _truncate_streams(
                stdout, stderr, self.max_output_chars
            )
            return CommandResult(
                command=command,
                exit_code=124,
                stdout=stdout,
                stderr=stderr,
                timed_out=True,
                truncated=truncated,
            )
