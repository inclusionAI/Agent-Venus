"""Structured working plans, with atomic updates and derived parent status."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


STATUSES = ("pending", "in_progress", "blocked", "completed")
EXECUTION_MODES = ("undecided", "sequential", "parallel")


def _execution_mode(value: Any) -> str:
    if value not in EXECUTION_MODES:
        raise ValueError(f"execution_mode must be one of {EXECUTION_MODES}.")
    return value


def _object(value: Any, allowed: set[str], required: set[str]) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    if set(value) - allowed or required - set(value):
        raise ValueError(
            f"Invalid fields: unknown={sorted(set(value) - allowed)}, "
            f"missing={sorted(required - set(value))}."
        )
    return value


def _text(value: Any, name: str, *, nonempty: bool = False) -> str:
    if not isinstance(value, str) or (nonempty and not value.strip()):
        raise ValueError(f"{name} must be {'a nonempty string' if nonempty else 'a string'}.")
    return value.strip()


def _evidence(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise ValueError("evidence must be an array of {ref, summary} objects.")
    result = []
    for item in value:
        _object(item, {"ref", "summary"}, {"ref", "summary"})
        result.append({key: _text(item[key], key, nonempty=True) for key in item})
    return result


def _aggregate(children: list[dict]) -> str:
    statuses = {child["status"] for child in children}
    if statuses == {"completed"}:
        return "completed"
    if statuses == {"pending"}:
        return "pending"
    if "blocked" in statuses and statuses <= {"blocked", "completed"}:
        return "blocked"
    return "in_progress"


class PlanStore:
    """One plan per workspace; explicit parent statuses must match their children."""

    def __init__(self, workspace: str | Path) -> None:
        self.path = Path(workspace) / "plan.json"

    def _check_path(self) -> None:
        if self.path.is_symlink():
            raise ValueError("plan.json must not be a symbolic link.")

    def read(self) -> dict | None:
        self._check_path()
        if not self.path.exists():
            return None
        plan = json.loads(self.path.read_text(encoding="utf-8"))
        _object(plan, {"schema_version", "revision", "next_id", "root", "experiences"},
                {"schema_version", "revision", "next_id", "root"})
        if type(plan["schema_version"]) is not int or plan["schema_version"] != 1:
            raise ValueError("Unsupported plan schema_version.")
        for key in ("revision", "next_id"):
            if type(plan[key]) is not int or plan[key] < 1:
                raise ValueError(f"Invalid plan {key}.")
        ids: set[str] = set()
        if not isinstance(plan.get("experiences", []), list):
            raise ValueError("experiences must be an array.")
        for entry in plan.get("experiences", []):
            _object(entry, {"revision", "experience"}, {"revision", "experience"})
            _text(entry["experience"], "experience")
            if type(entry["revision"]) is not int or not 1 < entry["revision"] <= plan["revision"]:
                raise ValueError("Invalid experience revision.")

        def validate(node: dict) -> None:
            fields = {"id", "task", "status", "result", "evidence", "children"}
            _object(node, fields | {"execution_mode"}, fields)
            # Plans saved before execution_mode was introduced remain readable.
            node["execution_mode"] = _execution_mode(node.get("execution_mode", "undecided"))
            node_id = _text(node["id"], "id", nonempty=True)
            if (not node_id.startswith("n") or not node_id[1:].isdigit()
                    or not 0 < int(node_id[1:]) < plan["next_id"] or node_id in ids):
                raise ValueError("Invalid or duplicate plan node ID.")
            ids.add(node_id)
            _text(node["task"], "task", nonempty=True)
            _text(node["result"], "result")
            _evidence(node["evidence"])
            if node["status"] not in STATUSES:
                raise ValueError("Invalid node status.")
            if not isinstance(node["children"], list):
                raise ValueError("children must be an array.")
            for child in node["children"]:
                validate(child)
            if node["children"] and node["status"] != _aggregate(node["children"]):
                raise ValueError("Parent status is inconsistent with its children.")

        validate(plan["root"])
        return plan

    def _save(self, plan: dict) -> None:
        self._check_path()
        # A failed serialization or write leaves the previous plan intact.
        payload = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=".plan-", suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
            self._check_path()
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _new_node(spec: dict, plan: dict) -> dict:
        _object(spec, {"task", "children", "execution_mode"}, {"task"})
        task = _text(spec["task"], "task", nonempty=True)
        children = spec.get("children", [])
        if not isinstance(children, list):
            raise ValueError("children must be an array.")
        node = dict(id=f"n{plan['next_id']}", task=task, status="pending",
                    execution_mode=_execution_mode(spec.get("execution_mode", "undecided")),
                    result="", evidence=[], children=[])
        plan["next_id"] += 1
        node["children"] = [PlanStore._new_node(child, plan) for child in children]
        return node

    def create(self, spec: dict) -> dict:
        self._check_path()
        if self.path.exists():
            raise ValueError("plan.json already exists; use update_plan to revise it.")
        plan = {"schema_version": 1, "revision": 1, "next_id": 1}
        plan["root"] = self._new_node(spec, plan)
        self._save(plan)
        return plan

    def update(self, operations: list[dict], *, experience: str = "") -> dict:
        plan = self.read()
        if plan is None:
            raise ValueError("plan.json does not exist; use create_plan first.")
        if not isinstance(operations, list):
            raise ValueError("operations must be an array.")
        _text(experience, "experience")

        def locate(node_id: str) -> tuple[dict, list[dict]]:
            _text(node_id, "node_id", nonempty=True)

            def visit(node: dict, ancestors: list[dict]) -> tuple | None:
                if node["id"] == node_id:
                    return node, ancestors
                for child in node["children"]:
                    found = visit(child, [*ancestors, node])
                    if found is not None:
                        return found
                return None

            found = visit(plan["root"], [])
            if found is None:
                raise ValueError(f"Unknown plan node: {node_id}.")
            return found

        def invalidate(nodes: list[dict]) -> None:
            # Old summaries must not survive changes to the work they summarize.
            # A later operation in this same batch can supply refreshed summaries.
            for node in nodes:
                node["result"] = ""
                node["evidence"] = []

        # Validate explicit parent statuses against the final batch, so updating
        # a parent before its children is equivalent to updating it afterwards.
        requested_parent_statuses: dict[str, str] = {}
        for operation in operations:
            if not isinstance(operation, dict):
                raise ValueError("Each operation must be an object.")
            op = operation.get("op")
            if op == "update_node":
                _object(operation, {"op", "node_id", "task", "status", "result", "evidence", "execution_mode"},
                        {"op", "node_id"})
                if len(operation) == 2:
                    raise ValueError("update_node needs at least one field to update.")
                node, ancestors = locate(operation["node_id"])
                if "status" in operation:
                    if operation["status"] not in STATUSES:
                        raise ValueError(f"status must be one of {STATUSES}.")
                    if node["children"]:
                        requested_parent_statuses[node["id"]] = operation["status"]
                    else:
                        requested_parent_statuses.pop(node["id"], None)
                changes = {}
                if "execution_mode" in operation:
                    changes["execution_mode"] = _execution_mode(operation["execution_mode"])
                for key in ("task", "status", "result", "evidence"):
                    if key in operation:
                        changes[key] = (_evidence(operation[key]) if key == "evidence"
                                        else _text(operation[key], key, nonempty=key == "task"))
                changed = {key for key, value in changes.items() if node[key] != value}
                if changed:
                    if changed - {"execution_mode"}:
                        invalidate(ancestors)
                    task_changed = "task" in changes and changes["task"] != node["task"]
                    reopened = (node["status"] == "completed" and "status" in changes
                                and changes["status"] != "completed")
                    if task_changed or reopened:
                        invalidate([node])
                    if task_changed and not node["children"]:
                        node["status"] = "pending"
                    node.update(changes)
            elif op == "add_child":
                _object(operation, {"op", "parent_id", "task", "children", "execution_mode"},
                        {"op", "parent_id", "task"})
                parent, ancestors = locate(operation["parent_id"])
                child = self._new_node(
                    {key: operation[key] for key in ("task", "children", "execution_mode") if key in operation}, plan
                )
                parent["children"].append(child)
                invalidate([*ancestors, parent])
            elif op == "remove_subtree":
                _object(operation, {"op", "node_id", "reason"}, {"op", "node_id", "reason"})
                _text(operation["reason"], "reason", nonempty=True)
                node, ancestors = locate(operation["node_id"])
                if not ancestors:
                    raise ValueError("Cannot remove the root task.")
                parent = ancestors[-1]
                parent["children"].remove(node)
                if not parent["children"]:
                    parent["status"] = "pending"
                invalidate(ancestors)
            else:
                raise ValueError(f"Unknown plan operation: {op}.")

        def recalculate(node: dict) -> None:
            for child in node["children"]:
                recalculate(child)
            if node["children"]:
                node["status"] = _aggregate(node["children"])
                requested = requested_parent_statuses.get(node["id"])
                if requested is not None and requested != node["status"]:
                    raise ValueError(
                        f"Parent {node['id']} status {requested!r} is inconsistent "
                        f"with its children after this batch; expected {node['status']!r}."
                    )

        recalculate(plan["root"])
        plan["revision"] += 1
        plan.setdefault("experiences", []).append({"revision": plan["revision"], "experience": experience})
        self._save(plan)
        return plan

    @staticmethod
    def changes(before: dict | None, after: dict) -> dict:
        """Return only committed field changes, including implicit ancestor updates.

        Existing nodes are patches: missing fields are unchanged; empty values
        explicitly clear a field. Added nodes carry their complete flat state.
        """
        def flatten(plan):
            nodes = {}

            def visit(node, parent):
                nodes[node['id']] = {
                    'parent_id': parent,
                    **{key: node[key] for key in ('task', 'status', 'execution_mode', 'result', 'evidence')},
                    'child_ids': [child['id'] for child in node['children']],
                }
                for child in node['children']:
                    visit(child, node['id'])

            if plan:
                visit(plan['root'], None)
            return nodes

        old, new = flatten(before), flatten(after)
        delta = {'revision': after['revision']}
        added = {key: node for key, node in new.items() if key not in old}
        changed = {key: {field: value for field, value in node.items() if old[key][field] != value}
                   for key, node in new.items() if key in old and old[key] != node}
        removed = [key for key in old if key not in new]
        if added:
            delta['added'] = added
        if changed:
            delta['changed'] = changed
        if removed:
            delta['removed'] = removed
        return delta

    @staticmethod
    def render(plan: dict) -> str:
        """Render every node and every result/evidence field without truncation."""
        lines: list[str] = []

        def visit(node: dict, depth: int) -> None:
            indent = "  " * depth
            # Quote data, including embedded newlines, so it cannot impersonate nodes.
            def quote(value: Any) -> str:
                return json.dumps(value, ensure_ascii=False)

            lines.append(f"{indent}[{node['id']}] {node['status']} "
                         f"execution_mode={node['execution_mode']} {quote(node['task'])}")
            lines.append(f"{indent}  result: {quote(node['result'])}")
            lines.append(f"{indent}  evidence: {quote(node['evidence'])}")
            for child in node["children"]:
                visit(child, depth + 1)

        visit(plan["root"], 0)
        return "\n".join(lines)
