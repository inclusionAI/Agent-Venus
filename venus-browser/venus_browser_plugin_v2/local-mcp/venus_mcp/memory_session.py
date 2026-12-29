"""Prepare memory updates locally. Only the extension contacts the model."""
import json
from types import SimpleNamespace
from .context_budget import estimate_request_tokens
from .working_memory import WorkingMemory, compact, environment


def _excerpt(value, limit):
    text = value if isinstance(value, str) else compact(value)
    if len(text) <= limit:
        return text
    return text[:limit * 2 // 3] + " …[excerpt]… " + text[-(limit // 3):]


def _request(goal, memory, frame, plan, rows, input_limit, view_budget, system):
    # Excerpts apply only to the auxiliary request, never the actor's tool results.
    data = {"task": goal, "previous": memory.entries, "memory_budget_tokens": view_budget,
            "environment": frame, "plan": plan and plan["root"], "trajectory": rows}
    messages = [{"role": "system", "content": system}, {"role": "user", "content": ""}]
    for scale in (1, 2, 4, 8, 16, 32, 64):
        if scale > 1:
            data["trajectory"] = [
                {k: _excerpt(v, max(100, (4800 if k == "result" else 1600) // scale))
                 if isinstance(v, str) else v for k, v in row.items()}
                for row in rows]
            if scale >= 8:
                data["plan"] = _excerpt(plan["root"], 24000 // scale) if plan else None
                files = frame["files"][:max(8, 512 // scale)]
                data["environment"] = {**frame, "files": files,
                                       "omitted_files": frame["omitted_files"] + len(frame["files"]) - len(files)}
                data["previous"] = {k: {**v, "content": _excerpt(v["content"], max(90, 2400 // scale))}
                                    for k, v in memory.entries.items()}
            if scale >= 16:
                limit = max(6, 1024 // scale)
                if len(rows) > limit:
                    # Keep the original search conditions as well as the latest work.
                    first = limit // 4
                    data["trajectory"] = data["trajectory"][:first] + data["trajectory"][first-limit:]
                    data["omitted_middle_rows"] = len(rows) - limit
        messages[1]["content"] = compact(data)
        if estimate_request_tokens(messages) <= input_limit:
            refs = {f"step:{r['step']}" for r in data["trajectory"]}
            refs.update("file:" + f["path"] for f in data["environment"]["files"])
            refs.update(ref for entry in memory.entries.values() for ref in entry["evidence"])
            return messages, refs
    raise ValueError("Memory request exceeds context budget")


class MemorySession:
    def __init__(self, directory, run_id):
        self.directory = directory
        self.run_id = run_id
        self.pending = None
        # Keep auxiliary files out of the actor's inventory and artifact cards.
        folder = directory / ".tmp" / "memory"
        folder.resolve().relative_to(directory)
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self._check_paths()
        self.memory = WorkingMemory(folder, run_id)

    def _check_paths(self):
        self.folder.resolve().relative_to(self.directory)
        for name in ("memory_history.jsonl", "working_memory.json"):
            if (self.folder / name).is_symlink():
                raise ValueError("Invalid memory journal path")

    def inherit(self, data):
        self._check_paths()
        source = data["sourceRunId"]
        if not isinstance(source, str) or not source or self.pending:
            raise ValueError("Invalid memory source")
        # Only consult this conversation's journal. Never load arbitrary paths or
        # replace the previous on-disk view just because a new request started.
        previous = WorkingMemory(self.folder, source, refresh_view=False)
        self.memory.inherit(previous)
        return dict(through=0, covered=0, revision=0, entries=len(self.memory.entries),
                    text=self.memory.render(data.get("budget", 8192)))

    def prepare(self, data):
        memory = self.memory
        through, step = data["through"], data["step"]
        if not memory.through < through < step:
            raise ValueError("Invalid memory update boundary")
        plan = data.get("plan")
        frame = environment(SimpleNamespace(**data["observation"]), self.directory, plan)
        rows = data["rows"]
        budget = data.get("budget", 8192)
        self.pending = dict(through_step=through, from_step=memory.covered + 1, step=step,
                            reason=data["reason"], environment=frame)
        self.rows, self.budget, self.refs = rows, budget, set()
        try:
            messages, self.refs = _request(data["goal"], memory, frame, plan, rows,
                                           min(49152, data.get("limit") or 49152), budget, data["system"])
            return {"messages": messages}
        except ValueError:
            return {"error": "Memory request exceeds context budget"}

    def commit(self, data):
        if not self.pending or data["through"] != self.pending["through_step"]:
            raise ValueError("No matching pending memory update")
        self._check_paths()
        memory = self.memory
        error, fallback = None, []
        try:
            text = data.get("content", "").strip()
            if text.startswith("```") and text.endswith("```"):
                text = text[3:-3].removeprefix("json").strip()
            patch = memory.validate(json.loads(text), self.refs)
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            error = data.get("error") or type(exc).__name__
            patch = []
            recent = [r for r in self.rows if "action" in r and r["action"] != "browser.snapshot"]
            fallback = [f"step:{r['step']} {r['action']} ok={r['ok']} {_excerpt(r['result'], 240)}"
                        for r in recent[-4:]] or ["No verified action results in this interval."]
        memory.commit(**self.pending, covered_step=memory.covered if error else data["through"],
                      operations=patch, fallback=fallback, error=error, usage=data.get("usage", {}))
        self.pending, self.rows = None, []
        return dict(revision=memory.revision, through=memory.through, covered=memory.covered,
                    text=memory.render(self.budget), error=error, operations=len(patch),
                    entries=len(memory.entries))
