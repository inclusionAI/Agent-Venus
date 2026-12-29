"""Task-local keyword search over scored lessons in the shared JSON store."""
from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
from contextlib import closing

from .site_skills import SiteSkillStore, ranked_lessons, site_id

MAX_SEARCHES = 3
MAX_QUERIES = 3
MATCHES_PER_QUERY = 3
MAX_SKILL_IDS = MAX_QUERIES * MATCHES_PER_QUERY

# These words describe routine browser actions across unrelated workflows.
# Keep them searchable on their own, but don't let them stand in for a topic.
_GENERIC_WORDS = {
    "浏览器", "浏览", "页面", "网页", "点击", "打开", "检查", "确认", "验证",
    "browser", "browse", "page", "web", "click", "open", "check", "confirm", "verify",
}


def _terms(text: str) -> str:
    # unicode61 treats runs of Han characters as a single word. Split them into
    # overlapping pairs so a shorter phrase can match inside a longer sentence.
    def pairs(match):
        word = match.group()
        return " " + " ".join(word[i:i + 2] for i in range(max(1, len(word) - 1))) + " "

    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\u3400-\u9fff]+", pairs, text)


def _match_expression(query: str, sites: list[str]) -> str:
    normalized = unicodedata.normalize("NFKC", query).casefold()
    words = re.findall(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", normalized)
    if not words:
        raise ValueError("Each query must contain searchable keywords.")
    topics = [word for word in words if word not in _GENERIC_WORDS]
    # Quote each keyword as one FTS phrase. For example, 验证码 requires
    # adjacent 验证 and 证码 in order, even inside a longer Chinese sentence.
    phrases = [_terms(word).strip() for word in topics or words]
    # Also resolve a query consisting solely of a differently spaced product name.
    try:
        site = site_id(query, sites)
    except ValueError:
        site = None
    if site in sites:
        phrases.append(" ".join(re.findall(r"[^\W_]+", _terms(site))))
    # Only word characters and spaces enter the bound FTS expression.
    return " OR ".join(f'"{phrase}"' for phrase in dict.fromkeys(phrases))


def _rows(store: SiteSkillStore, sites: list[str]):
    for site in sites:
        try:
            data = store.read(site)
            lessons = ranked_lessons(data["lessons"])
            for lesson in lessons:
                body = " ".join(lesson[key] for key in ("do", "check", "avoid"))
                yield (f"{site}/{lesson['id']}", _terms(site), _terms(lesson["title"]),
                       _terms(data.get("site_caption", "")), _terms(lesson["when"]), _terms(body),
                       lesson["importance_score"], lesson["title"], lesson["when"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logging.warning("Could not index skill data for %s: %s", site, error)


def search_skills(store: SiteSkillStore, queries: list[str]) -> list[dict]:
    if (not isinstance(queries, list) or not 1 <= len(queries) <= MAX_QUERIES
            or any(not isinstance(q, str) or not q.strip() for q in queries)):
        raise ValueError(f"search_skills requires 1 to {MAX_QUERIES} non-empty query strings.")
    sites = store.available()
    expressions = [_match_expression(q, sites) for q in queries]
    # One index per search sees newly learned lessons without a shared cache or
    # cross-worker index updates. Reuse it for all queries in the batch.
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE VIRTUAL TABLE skills USING fts5(
            id UNINDEXED, site, title, caption, conditions, body,
            importance_score UNINDEXED, display_title UNINDEXED, display_when UNINDEXED,
            tokenize='porter unicode61')""")
        db.executemany("INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?)", _rows(store, sites))
        # FTS5 returns negative BM25. Importance (including recurrence) boosts
        # matching lessons by at most 2x and cannot admit a non-match.
        sql = """SELECT id, display_title AS title, display_when AS "when", importance_score
                 FROM skills WHERE skills MATCH ?
                 ORDER BY bm25(skills, 0, 5, 4, 3, 2, 1) * (1 + importance_score / 100.0),
                          importance_score DESC, id
                 LIMIT ?"""
        return [{"query": query, "matches": [dict(row) for row in db.execute(
            sql, (expression, MATCHES_PER_QUERY))]} for query, expression in zip(queries, expressions)]


class TaskSkills:
    """Per-run search window with atomic, bounded loading of returned IDs."""
    def __init__(self, store):
        self.store = store
        self.searches = 0
        self.first_seen = {}
        self.loaded = {}

    def search(self, queries, step):
        if step < 1 or self.searches >= MAX_SEARCHES:
            raise ValueError(f"search_skills allows up to {MAX_SEARCHES} searches per task.")
        self.searches += 1
        groups = search_skills(self.store, queries)
        for group in groups:
            for match in group["matches"]:
                self.first_seen.setdefault(match["id"], step)
        return {"products": [{"type": "json", "value": groups}]}

    def load(self, ids, step):
        from .site_skills import digest, render_lesson
        if (step <= 1 or not isinstance(ids, list) or not 1 <= len(ids) <= MAX_SKILL_IDS
                or any(not isinstance(key, str) or self.first_seen.get(key, step) >= step for key in ids)):
            raise ValueError("load_skills requires IDs returned by search_skills on an earlier step of this task.")
        loaded = self.loaded.copy()
        results, manifests = [], []
        for key in ids:
            if key in loaded:
                continue
            site, lesson_id = key.split("/", 1)
            data = self.store.read(site)
            lessons = {item["id"]: item for item in ranked_lessons(data["lessons"])}
            if lesson_id not in lessons:
                raise ValueError(f"Experience {key} is no longer available. No changes made.")
            content = f"Site: {site}\n" + render_lesson(lessons[lesson_id])
            manifests.append(dict(site=site, revision=data["revision"], selected=[lesson_id], title=lessons[lesson_id]["title"], sha256=digest(content)))
            loaded[key] = content
            results.append(content)
        if sum(map(len, loaded.values())) > 24000:
            raise ValueError("Loaded experience exceeds agent.site_skill_context_chars; no changes made.")
        self.loaded = loaded
        content = "\n\n".join(results) or "All requested experiences are already loaded."
        return {"products": [{"type": "text", "text": content}], "metadata": {"site_skills": manifests}}
