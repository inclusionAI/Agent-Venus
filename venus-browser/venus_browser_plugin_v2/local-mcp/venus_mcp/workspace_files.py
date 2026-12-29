"""Workspace file metadata shared by live observations and memory checkpoints."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Iterator


def workspace_file_stats(root: Path) -> Iterator[tuple[str, os.stat_result]]:
    """Walk regular task files without following links or reading file contents."""
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                         d not in {"observations", "__pycache__"} and not (Path(folder) / d).is_symlink())
        for name in sorted(names):
            if name.startswith(".") or name == "plan.json":
                continue
            path = Path(folder) / name
            try:
                info = path.lstat()
            except OSError:
                continue  # A download or temporary file may have moved during the scan.
            if stat.S_ISREG(info.st_mode):
                yield path.relative_to(root).as_posix(), info


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        n /= 1024
        if n < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}"


def _section(name, rows, limit=20):
    lines = [name + ":"]
    for marker, path, size in rows[:limit]:
        # Keep arbitrary filenames on one line in the model-facing state.
        label = json.dumps(path, ensure_ascii=False)[1:-1].replace("<", r"\u003c").replace(">", r"\u003e")
        lines.append(f"{marker} {label}" + (f"  {_size(size)}" if size is not None else ""))
    if len(rows) > limit:
        lines.append(f"... {len(rows) - limit} more")
    if not rows:
        lines.append("(none)")
    return "\n".join(lines)


class WorkspaceTracker:
    """Compare consecutive observations, independent of tool type or exit status."""

    def __init__(self):
        self._key = None
        self._files = {}
        self._text = ""

    def render(self, run_id: str, workspace: str, step: int) -> str:
        key = (run_id, workspace, step)
        # Budget checks can recompile a single turn several times.
        if key == self._key:
            return self._text
        current = {
            path: (info.st_mtime_ns, info.st_size)
            for path, info in workspace_file_stats(Path(workspace))
            if path != "plan.md"
        } if workspace else {}
        # Existing inputs on the first observation are baseline files.
        previous = (self._files if self._key and self._key[:2] == key[:2]
                    and self._key[2] < step else current)
        recent = sorted(current, key=lambda path: (-current[path][0], path))
        changes = [
            ("~" if path in previous else "+", path, current[path][1])
            for path in recent if previous.get(path) != current[path]
        ]
        changes.extend(("-", path, None) for path in sorted(previous.keys() - current.keys()))
        self._text = "\n".join((
            _section("workspace_changes", changes),
            _section("recent_files", [(" ", path, current[path][1]) for path in recent]),
        ))
        self._key, self._files = key, current
        return self._text
