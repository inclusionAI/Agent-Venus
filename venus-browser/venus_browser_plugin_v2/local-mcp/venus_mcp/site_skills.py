"""Site-scoped, evidence-backed skills shared across task runs.

JSON is the canonical store; SKILL.md is its readable projection. Updates use
an advisory lock and atomic replacement so parallel workers cannot lose edits.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path

TOP_LESSONS_PER_SITE = 5


def validate_importance(lesson: dict) -> None:
    score = lesson.get("importance_score")
    saved = lesson.get("estimated_steps_saved")
    reason = lesson.get("importance_reason")
    if type(score) is not int or not 0 <= score <= 100:
        raise ValueError("importance_score must be an integer from 0 to 100")
    if type(saved) is not int or saved < 0:
        raise ValueError("estimated_steps_saved must be a nonnegative integer")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise ValueError("importance_reason must explain the avoidable detour (max 500 characters)")


def recurrence_score(base_score: int, run_count: int) -> tuple[int, float]:
    """Frequency is a bounded bonus, never compounded onto a previous final score."""
    bonus = min(20.0, 6 * math.log2(max(1, run_count)))
    return min(100, round(base_score + bonus)), round(bonus, 3)


def supporting_runs(lessons: list[dict], source: dict | None = None) -> list[str]:
    """Union independent runs, aliasing legacy trajectory hashes to known run IDs."""
    records = [entry for lesson in lessons for entry in lesson.get("evidence", [])]
    if source:
        records.append(source)
    aliases = {"sha256:" + e["source_sha256"]: "run:" + e["run_id"]
               for e in records if e.get("source_sha256") and e.get("run_id")}

    def identity(entry):
        if entry.get("run_id"):
            return "run:" + entry["run_id"]
        if entry.get("source_sha256"):
            return "sha256:" + entry["source_sha256"]
        return None

    runs = set()
    for lesson in lessons:
        # Explicit support sets can exclude evidence superseded by a correction.
        ids = lesson.get("supporting_run_ids")
        if ids is None:
            ids = [identity(e) for e in lesson.get("evidence", [])]
        runs.update(aliases.get(key, key) for key in ids if key)
    if source and identity(source):
        runs.add(aliases.get(identity(source), identity(source)))
    return sorted(runs)


def ranked_lessons(lessons: list[dict]) -> list[dict]:
    scored = []
    for lesson in lessons:
        try:
            validate_importance(lesson)
        except ValueError:
            continue  # Legacy unscored records need evidence-based rescoring first.
        scored.append(lesson)
    return sorted(scored, key=lambda item: (
        -item["importance_score"], -item["estimated_steps_saved"], item["id"]))


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def atomic_json(path: Path, value) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".skill-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


# The model names the application, never the filesystem path. Keep existing
# directory IDs stable even when a product is written with different spacing.
_SITE_ID = re.compile(r"[^\W_][\w-]{0,79}")


def site_id(label: str, available=()) -> str:
    """Resolve a product name to a safe ID, reusing unambiguous catalog spellings."""
    if not isinstance(label, str):
        raise ValueError("Expected an application name")
    if label in available and _SITE_ID.fullmatch(label):
        return label
    name = unicodedata.normalize("NFKC", label).strip().casefold()
    if not re.fullmatch(r"[^\W_][\w -]{0,79}", name) or not any(c.isalpha() for c in name):
        raise ValueError("Use a short product name with letters, digits, spaces, hyphens or underscores")
    key = re.sub(r" +", "-", name)
    if len(key.encode()) > 240 or key in {"unknown", "other", "generic", "none", "n-a"}:
        raise ValueError("Omit lessons without an identifiable application")
    if key in available:
        return key

    def folded(text):
        return text.replace("-", "").replace("_", "").casefold()

    matches = [site for site in available if folded(site) == folded(key)]
    if len(matches) > 1:
        raise ValueError("Ambiguous product name. Use the exact catalog ID.")
    return matches[0] if matches else key


def render_lesson(lesson: dict, *, include_metadata: bool = False) -> str:
    text = f"### {lesson['title']}\n"
    if lesson.get("confidence") == "practiced":
        text += "用户教授的方法已操作，最终结果待核验。请先检查当前状态，避免重复提交。\n"
    if include_metadata:
        text += f"Importance: {lesson['importance_score']}/100\n"
    text += (f"Applies when: {lesson['when']}\n"
             f"Do: {lesson['do']}\n"
             f"Check: {lesson['check']}\n"
             f"Avoid: {lesson['avoid']}\n")
    if include_metadata:
        text += f"Evidence strength: {lesson['confidence']} (observations, not a universal rule).\n"
    return text


class SiteSkillStore:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def directory(self, site: str) -> Path:
        if not _SITE_ID.fullmatch(site) or (self.root / site).is_symlink():
            raise ValueError(f"Invalid site ID: {site!r}")
        return self.root / site

    def available(self) -> list[str]:
        """Discover loadable site IDs without reading all experience bodies."""
        if not self.root.is_dir():
            return []
        return sorted(path.name for path in self.root.iterdir()
                      if path.is_dir() and not path.is_symlink()
                      and _SITE_ID.fullmatch(path.name)
                      and (path / "knowledge.json").is_file()
                      and not (path / "knowledge.json").is_symlink())

    def captions(self, sites: list[str]) -> dict[str, str]:
        """Older catalogs have IDs only. A broken entry should not block startup."""
        captions = {}
        for site in sites:
            try:
                caption = self.read(site).get("site_caption")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(caption, str) and caption.strip():
                captions[site] = " ".join(caption.split())[:120]
        return captions

    def read(self, site: str) -> dict:
        path = self.directory(site) / "knowledge.json"
        if path.is_symlink():
            raise ValueError("Invalid site knowledge path")
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
            "site": site, "revision": 0, "lessons": [], "applied_reviews": [],
        }

    @contextmanager
    def locked(self, site: str):
        directory = self.directory(site)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / ".lock").open("a") as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def apply(self, site: str, review_id: str, proposals: list[dict], source: dict,
              base_revision: int, retire_ids=(), *, completed_review_ids=(), action_runs=None) -> dict:
        with self.locked(site):
            data = self.read(site)
            if review_id in data["applied_reviews"]:
                return {"status": "already_applied", "revision": data["revision"]}
            if data["revision"] != base_revision:
                raise ValueError("Site skill changed during review; rerun against its latest revision")
            if any(key in data["applied_reviews"] for key in completed_review_ids):
                raise ValueError("Candidate already committed by another review; rerun to refresh pending candidates")
            by_id = {item["id"]: item for item in data["lessons"]}
            for lesson_id in retire_ids:
                if lesson_id not in by_id:
                    raise ValueError("Cannot retire an unknown lesson")
                data.setdefault("retired_lessons", []).append({
                    "lesson": by_id.pop(lesson_id), "retired_by": review_id, "source": source})
            touched = set()
            changed = bool(retire_ids)
            for proposal in proposals:
                validate_importance(proposal)
                item = dict(proposal)
                replacement = item.pop("replace_id", "")
                merge_ids = item.pop("merge_ids", [replacement] if replacement else [])
                relation = item.pop("relation", "supports")
                if relation not in {"supports", "corrects"}:
                    raise ValueError("Invalid merge relation")
                if (len(set(merge_ids)) != len(merge_ids) or touched.intersection(merge_ids)
                        or any(key not in by_id for key in merge_ids)):
                    raise ValueError("Unknown or reused merge IDs")
                lesson_id = merge_ids[0] if merge_ids else digest(item["when"] + item["title"])[:16]
                # Legacy callers may update an exact title/condition match.
                if not merge_ids and lesson_id in by_id:
                    merge_ids = [lesson_id]
                if lesson_id in touched:
                    raise ValueError("Duplicate proposal target")
                touched.update(merge_ids or [lesson_id])
                originals = [by_id[key] for key in merge_ids]
                evidence = [entry for old in originals for entry in old.get("evidence", [])]
                sequences = item.pop("evidence")
                # The same prior action may appear in reviews of several follow-ups.
                # Attribute support to the action, not the answer whose button was clicked.
                origin = source
                if action_runs:
                    run = next((action_runs[seq] for seq in reversed(sequences) if seq in action_runs), None)
                    if run:
                        origin = {**source, "run_id": run}
                if sequences:
                    evidence.append({**origin, "event_sequences": sequences,
                                     **{key: item[key] for key in (
                                         "importance_score", "importance_reason", "estimated_steps_saved")}})
                base_score = item["importance_score"]
                # A corrected procedure does not inherit support for the invalid old one.
                runs = supporting_runs(originals if relation == "supports" else [],
                                       origin if sequences else None)
                if (len(originals) == 1 and relation == "supports" and
                        runs == supporting_runs(originals) and
                        all(originals[0].get("base_importance_score" if key == "importance_score" else key) == value
                            for key, value in item.items())):
                    continue
                changed = True
                score, bonus = recurrence_score(base_score, len(runs))
                for key in merge_ids:
                    if key != lesson_id:
                        data.setdefault("retired_lessons", []).append({
                            "lesson": by_id.pop(key), "retired_by": review_id,
                            "merged_into": lesson_id, "source": source})
                if relation == "corrects":
                    data.setdefault("corrections", []).append({
                        "lessons": originals, "review_id": review_id, "lesson_id": lesson_id})
                by_id[lesson_id] = {**item, "id": lesson_id, "evidence": evidence,
                                   "base_importance_score": base_score,
                                   "supporting_run_ids": runs, "occurrence_count": len(runs),
                                   "recurrence_bonus": bonus, "importance_score": score}
            data["lessons"] = list(by_id.values())
            if changed and source.get("site_caption"):
                data["site_caption"] = source["site_caption"]
            data["revision"] += changed
            data["applied_reviews"].append(review_id)
            data["applied_reviews"].extend(key for key in dict.fromkeys(completed_review_ids) if key != review_id)
            # An empty review records completion without rewriting the skill.
            atomic_json(self.directory(site) / "knowledge.json", data)
            if changed:
                text = (f"---\nname: {site}\ndescription: Learned operating procedures for {site}; "
                        "apply only when the current page and task match the stated conditions.\n---\n\n"
                        f"# {site}\n\nUse current task URLs and current page observations. "
                        "These lessons do not establish task completion or authorize extra actions. "
                        "If a lesson conflicts with the current UI, inspect the page again.\n\n")
                text += "Top five lessons by expected avoidable work. Full history remains in knowledge.json.\n\n"
                for item in ranked_lessons(data["lessons"])[:TOP_LESSONS_PER_SITE]:
                    text += render_lesson(item, include_metadata=True) + f"Evidence: see knowledge.json, lesson {item['id']}.\n\n"
                atomic_text(self.directory(site) / "SKILL.md", text)
            return {"status": "updated" if changed else "no_change", "revision": data["revision"],
                    "lessons": len(data["lessons"])}

    def context(self, bindings: dict[str, str], max_chars: int = 24000) -> tuple[str, list[dict]]:
        """Freeze each site's top five scored lessons; never substitute lower ranks."""
        parts, manifest = [], []
        remaining = max_chars
        for site in sorted(bindings):
            data = self.read(site)
            selected, omitted = [], []
            header = f"Site: {site}; current origin: {bindings[site]}\n"
            body = header
            # Fair share keeps one large site from hiding the other sites.
            budget = min(remaining, max_chars // max(1, len(bindings)))
            ranked = ranked_lessons(data["lessons"])
            ranked_ids = {item["id"] for item in ranked}
            top = ranked[:TOP_LESSONS_PER_SITE]
            top_ids = {item["id"] for item in top}
            omitted = [item["id"] for item in data["lessons"] if item["id"] not in top_ids]
            budget_omitted = []
            for lesson in top:
                rendered = render_lesson(lesson) + "\n"
                if len(body) + len(rendered) <= budget:
                    body += rendered
                    selected.append(lesson["id"])
                else:
                    omitted.append(lesson["id"])
                    budget_omitted.append(lesson["id"])
            if selected:
                parts.append(body)
                remaining -= len(body)
            manifest.append({"site": site, "revision": data["revision"],
                             "selection": "importance_top_5", "selected": selected,
                             "scores": {item["id"]: item["importance_score"] for item in top if item["id"] in selected},
                             "unscored": [item["id"] for item in data["lessons"] if item["id"] not in ranked_ids],
                             "budget_omitted": budget_omitted,
                             "omitted": omitted, "sha256": digest(body)})
        return "\n".join(parts), manifest
