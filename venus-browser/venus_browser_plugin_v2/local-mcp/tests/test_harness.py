import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from venus_mcp.context_budget import estimate_request_tokens
from venus_mcp.memory_session import MemorySession
from venus_mcp.site_skills import SiteSkillStore
from venus_mcp.skill_search import TaskSkills
from venus_mcp.review_session import learn
from venus_mcp.workspace_files import WorkspaceTracker


class HarnessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_journal_fallback_replay_and_isolation(self):
        (self.root / "data.csv").write_text("key\nvalue\n")
        session = MemorySession(self.root, "run")
        def prepare(step):
            result = session.prepare(dict(through=step, step=step+1, reason="plan", goal="verify",
                observation=dict(page_id="t", title="title", url="about:blank", tabs=[]),
                rows=[dict(step=step, action="browser.code", ok=True, result="saved")], system="memory"))
            return json.loads(result["messages"][1]["content"])
        def commit(step, *ops):
            return session.commit(dict(through=step, content=json.dumps(dict(operations=ops))))
        data = prepare(1)
        self.assertEqual(data["environment"]["files"][0]["data_rows"], 1)
        good = dict(op="add", type="P", content="saved record", evidence=["step:1", "file:data.csv"])
        self.assertIn("@P1 saved record", commit(1,good)["text"])
        prepare(2)
        failed = commit(2,dict(op="delete",id="P1",reason="obsolete"),dict(good,evidence=["step:99"]))
        self.assertEqual(failed["covered"],1)
        self.assertIn("update failed",failed["text"])
        self.assertIn("saved record",failed["text"])
        self.assertEqual(prepare(3)["previous"]["P1"]["content"],"saved record")
        self.assertEqual(commit(3,dict(op="update",id="P1",content="done",evidence=["step:3"]))["covered"],3)
        self.assertEqual(MemorySession(self.root,"run").memory.entries["P1"]["content"],"done")
        self.assertFalse(MemorySession(self.root,"other").memory.entries)

    def test_verification_risks_survive_compaction_replay_and_resolution(self):
        def update(step, *operations):
            session = MemorySession(self.root, "run")
            prepared = session.prepare(dict(through=step, step=step+1, reason="plan", goal="check prices",
                observation=dict(page_id="t", title="offers", url="about:blank", tabs=[]),
                rows=[dict(step=step, action="browser.code", ok=True, result="checked prices")], system="memory"))
            previous = json.loads(prepared["messages"][1]["content"])["previous"]
            result = session.commit(dict(through=step, content=json.dumps(dict(operations=operations))))
            self.assertIsNone(result["error"])
            return previous, result["text"]

        def add(kind, text):
            return dict(op="add", type=kind, content=text, evidence=["step:1"])
        _, text = update(1, add("P", "Collected offers"), add("C", "Key by ID"),
                         add("V", "A7 运费对应的邮编不一致，需核对。"))
        self.assertLess(text.index("@P1"), text.index("@V1"))
        self.assertLess(text.index("@V1"), text.index("@C1"))
        previous, text = update(2)
        self.assertEqual(previous["V1"]["evidence"], ["step:1"])
        self.assertIn("@V1 A7 运费", text)
        _, text = update(3, dict(op="update", id="V1", content="A7 需确认税费", evidence=["step:3"]))
        self.assertIn("@V1 A7 需确认税费", text)
        _, text = update(4, dict(op="delete", id="V1", reason="step:4 confirmed the tax amount"))
        self.assertNotIn("@V1", text)
        self.assertNotIn("V1", MemorySession(self.root, "run").memory.entries)

    def test_risk_view_budget_does_not_delete_omitted_entries(self):
        session = MemorySession(self.root, "run")
        session.prepare(dict(through=1, step=2, reason="plan", goal="verify",
            observation=dict(page_id="t", title="title", url="about:blank", tabs=[]),
            rows=[dict(step=1, action="browser.code", ok=True, result="saved")], system="memory"))
        ops = [dict(op="add", type="V", content=f"Item {i}: " + "shipping mismatch " * 18,
                    evidence=["step:1"]) for i in range(20)]
        session.commit(dict(through=1, content=json.dumps(dict(operations=ops))))
        for budget in (1200, 8192):
            text = session.memory.render(budget)
            risks = "\n".join(line for line in text.splitlines() if line.startswith("@V"))
            self.assertIn("@V1 ", risks)
            self.assertIn("@V0 ", risks)
            self.assertLessEqual(estimate_request_tokens([{"role": "user", "content": risks}]),
                                 min(450, budget // 3))
        self.assertEqual(len(MemorySession(self.root, "run").memory.entries), 20)

    def test_inherited_memory_keeps_evidence_ids_and_replays_new_run_independently(self):
        def prepare(session, step):
            response = session.prepare(dict(through=step, step=step+1, reason="plan", goal="check report",
                observation=dict(page_id="old", title="old page", url="about:blank", tabs=[]),
                rows=[dict(step=step, action="browser.code", ok=True, result="private raw observation")],
                system="memory"))
            return json.loads(response["messages"][1]["content"])["previous"]
        def commit(session, step, *ops):
            return session.commit(dict(through=step, content=json.dumps(dict(operations=ops))))
        first = MemorySession(self.root, "a")
        prepare(first, 20)
        commit(first, 20, dict(op="add", type="V", content="check tax", evidence=["step:20"]),
               dict(op="add", type="A", content="report.pdf", evidence=["step:20"]))
        prepare(first, 21)
        first.commit(dict(through=21, content="invalid"))
        original = first.memory.history.read_bytes()
        follow = MemorySession(self.root, "b")
        inherited = follow.inherit(dict(sourceRunId="a"))
        self.assertEqual((inherited["through"], inherited["covered"]), (0, 0))
        self.assertIn("@V1 check tax | run:a:step:20", inherited["text"])
        self.assertNotIn("private raw observation", inherited["text"])
        self.assertNotIn("old page", inherited["text"])
        self.assertEqual(first.memory.history.read_bytes(), original)
        self.assertEqual(prepare(follow, 1)["A1"]["evidence"], ["run:a:step:20"])
        updated = commit(follow, 1, dict(op="delete", id="V1", reason="step:1 verified tax"),
                         dict(op="add", type="V", content="check shipping", evidence=["step:1"]))
        self.assertIsNone(updated["error"])
        self.assertNotIn("@V1", updated["text"])
        self.assertIn("@V2 check shipping", updated["text"])
        replay = MemorySession(self.root, "b").memory
        self.assertEqual(replay.entries, follow.memory.entries)
        third = MemorySession(self.root, "c").inherit(dict(sourceRunId="b"))
        self.assertIn("@V2 check shipping | run:b:step:1", third["text"])
        self.assertIn("@A1 report.pdf | run:a:step:20", third["text"])
        self.assertNotIn("@V1", third["text"])
        self.assertEqual(MemorySession(self.root/"other", "d").inherit(dict(sourceRunId="a"))["text"], "")

    def test_empty_experience_skips_model_and_library_write(self):
        store = SiteSkillStore(self.root)
        client = Mock()
        events = [dict(seq=1,step=1,event_type="action.completed",payload=dict(
            action_kind="task.update_plan",action_args=dict(operations=[],experience="")))]
        result = learn(dict(model="test",state={"run_id":"run"},events=events),store,client)
        self.assertEqual(result["experiences"],0)
        self.assertEqual(store.available(),[])
        client.call.assert_not_called()

    def test_search_window_and_bounded_loading(self):
        store = SiteSkillStore(self.root)
        self.assertEqual(store.available(), [])
        site = store.directory("amazon")
        site.mkdir()
        lesson = dict(id="test", title="Check order", when="After checkout", do="Open orders",
                      check="Verify details", avoid="Resubmitting", importance_score=55,
                      importance_reason="Avoid duplicate orders", estimated_steps_saved=2)
        (site / "knowledge.json").write_text(json.dumps(dict(revision=1, lessons=[lesson])))
        skills = TaskSkills(SiteSkillStore(self.root))
        match = skills.search(["amazon"],1)["products"][0]["value"][0]["matches"][0]["id"]
        self.assertFalse(skills.search(["nomatch"],2)["products"][0]["value"][0]["matches"])
        skills.search(["nomatch"],5)
        with self.assertRaisesRegex(ValueError, "3 searches"):
            skills.search(["amazon"],6)
        for ids,step in (([match],1),(["other/key"],2)):
            with self.assertRaises(ValueError):
                skills.load(ids,step)
        loaded = skills.load([match],6)
        self.assertIn("Site: ",loaded["products"][0]["text"])
        self.assertEqual(loaded["metadata"]["site_skills"][0]["title"], "Check order")
        self.assertIn("already loaded",skills.load([match],7)["products"][0]["text"])
        later = TaskSkills(store)
        later.search(["amazon"],4)
        with self.assertRaises(ValueError):
            later.load([match],4)
        self.assertIn("Check order",later.load([match],5)["products"][0]["text"])
        self.assertEqual(len(skills.loaded),1)

    def test_files_baseline_and_changes(self):
        tracker = WorkspaceTracker()
        path = self.root / "input.txt"
        path.write_text("start")
        first = tracker.render("a",str(self.root),1)
        self.assertNotIn("+ input",first)
        path.write_text("edited")
        self.assertEqual(first,tracker.render("a",str(self.root),1))
        self.assertIn("~ input.txt",tracker.render("a",str(self.root),2))
        path.unlink()
        self.assertIn("- input.txt",tracker.render("a",str(self.root),3))
