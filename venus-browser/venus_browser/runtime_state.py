"""Durable task state and append-only events for the unified browser agent."""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .redaction import redact_sensitive


class TaskStatus:
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"

    TERMINAL = {COMPLETED, FAILED, SKIPPED}


@dataclass
class BrowserTabState:
    page_id: str
    index: int
    url: str
    title: str = ""
    active: bool = False


@dataclass
class BrowserState:
    observation_id: str = ""
    page_id: str = ""
    url: str = ""
    title: str = ""
    screenshot_path: str = ""
    snapshot_path: str = ""
    tabs: list[BrowserTabState] = field(default_factory=list)


@dataclass
class Note:
    content: str
    step: int
    source_url: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


@dataclass
class Artifact:
    path: str
    kind: str
    step: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskState:
    task_id: str
    goal: str
    website: str
    max_steps: int
    workspace_path: str = ""
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = TaskStatus.RUNNING
    step: int = 0
    browser: BrowserState = field(default_factory=BrowserState)
    notes: list[Note] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    last_action: Optional[dict[str, Any]] = None
    last_action_result: Optional[dict[str, Any]] = None
    final_answer: str = ""
    context_usage_anchor: dict[str, Any] = field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str = ""
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in TaskStatus.TERMINAL

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def add_note(self, content: str) -> None:
        cleaned = " ".join(str(content).split())
        if not cleaned:
            return
        self.notes.append(
            Note(content=cleaned, step=self.step, source_url=self.browser.url)
        )
        self.touch()

    def add_artifact(
        self,
        path: str,
        kind: str,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        normalized = str(path)
        normalized_path = Path(normalized)
        if (
            ".playwright-cli" in normalized_path.parts
            or normalized_path.name in {"plan.md", "plan.json"}
        ):
            return
        if any(item.path == normalized for item in self.artifacts):
            return
        self.artifacts.append(
            Artifact(
                path=normalized,
                kind=kind,
                step=self.step,
                metadata=metadata or {},
            )
        )
        self.touch()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskState":
        payload = dict(data)
        # Accept saved runs from the removed periodic-plan-checkpoint feature.
        payload.pop("last_plan_update_step", None)
        payload["browser"] = BrowserState(
            **{
                **payload.get("browser", {}),
                "tabs": [
                    BrowserTabState(**tab)
                    for tab in payload.get("browser", {}).get("tabs", [])
                ],
            }
        )
        payload["notes"] = [Note(**note) for note in payload.get("notes", [])]
        payload["artifacts"] = [
            Artifact(**artifact) for artifact in payload.get("artifacts", [])
        ]
        return cls(**payload)


@dataclass(frozen=True)
class Event:
    seq: int
    event_type: str
    task_id: str
    run_id: str
    step: int
    timestamp: str
    monotonic_time: float
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EventStore:
    """Append-only JSONL event log plus an atomic task-state checkpoint."""

    def __init__(self, task_dir: str | Path, task_id: str, run_id: str, *,
                 on_event: Callable[[Event], None] | None = None):
        self._on_event = on_event
        self.task_dir = Path(task_dir)
        self.task_dir.mkdir(parents=True, exist_ok=True)
        self.task_id = task_id
        self.run_id = run_id
        self.events_path = self.task_dir / "events.jsonl"
        self.state_path = self.task_dir / "task_state.json"
        self._events = self._load_events()
        self._next_seq = (self._events[-1].seq + 1) if self._events else 1

    def _load_events(self) -> list[Event]:
        if not self.events_path.exists():
            return []
        events: list[Event] = []
        with self.events_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                raw = json.loads(line)
                raw["payload"] = redact_sensitive(raw.get("payload", {}))
                events.append(Event(**raw))
        return events

    @property
    def events(self) -> tuple[Event, ...]:
        return tuple(self._events)

    def emit(
        self,
        event_type: str,
        *,
        step: int,
        payload: Optional[dict[str, Any]] = None,
    ) -> Event:
        event = Event(
            seq=self._next_seq,
            event_type=event_type,
            task_id=self.task_id,
            run_id=self.run_id,
            step=step,
            timestamp=datetime.now(timezone.utc).isoformat(),
            monotonic_time=time.monotonic(),
            payload=redact_sensitive(_json_safe(payload or {})),
        )
        encoded = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(encoded + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._events.append(event)
        self._next_seq += 1
        if self._on_event is not None:
            self._on_event(event)
        return event

    def checkpoint(self, state: TaskState) -> None:
        state.touch()
        temporary = self.state_path.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(
                redact_sensitive(state.to_dict()),
                handle,
                ensure_ascii=False,
                indent=2,
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.state_path)

    def recent(
        self,
        *,
        event_types: Optional[Iterable[str]] = None,
        limit: Optional[int] = None,
    ) -> list[Event]:
        allowed = set(event_types) if event_types is not None else None
        selected = [
            event
            for event in self._events
            if allowed is None or event.event_type in allowed
        ]
        return selected[-limit:] if limit is not None else selected

    @classmethod
    def load_state(cls, task_dir: str | Path) -> Optional[TaskState]:
        state_path = Path(task_dir) / "task_state.json"
        if not state_path.exists():
            return None
        with state_path.open("r", encoding="utf-8") as handle:
            return TaskState.from_dict(redact_sensitive(json.load(handle)))


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "to_dict"):
        return _json_safe(value.to_dict())
    if hasattr(value, "__dict__"):
        return _json_safe(vars(value))
    return str(value)
