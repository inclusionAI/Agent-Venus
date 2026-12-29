import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from venus_mcp.review_session import learn
from venus_mcp.site_skills import SiteSkillStore, render_lesson
from venus_mcp.skill_merging import LESSON_FIELDS, validate_merge
from venus_mcp.skill_learning import validate_segment


class ReviewModel:
    def __init__(self, outcome="practiced"):
        self.calls = []
        self.outcome = outcome

    def call(self, messages, **kwargs):
        data = json.loads(messages[1]["content"])
        self.calls.append(data)
        if "experiences" in data:
            # Deliberately omit the overview to exercise the reserved slot.
            result = dict(selected_ids=[row["candidate_id"] for row in data["experiences"][-8:]])
        elif "existing_skill" in data:
            candidate, = data["candidates"]
            result = dict(updates=[dict(candidate_ids=[candidate["id"]], relation="supports",
                                       merge_ids=[x["id"] for x in data["existing_skill"]["lessons"]],
                                       lesson={k: candidate[k] for k in LESSON_FIELDS})],
                          discarded_candidates=[], summary="保留时间条选择方法")
        elif "candidates" in data:
            result = dict(lessons=data["candidates"], summary="操作已执行，最终状态未确认")
        elif self.outcome == "pending":
            result = dict(lessons=[], pending_teachings=[dict(user_seq=3, summary="在时间条上拖动选择")])
        elif self.outcome == "empty":
            result = dict(lessons=[], summary="未找到已实践的方法")
        else:
            result = dict(lessons=[dict(site="空间资源预定", site_caption="会议室预订页面",
                title="拖动时间条", when="选择会议室时段", do="在对应会议室的时间条上拖动",
                avoid="重复提交", check="检查预订记录", confidence="practiced",
                importance_score=75, estimated_steps_saved=4, importance_reason="用户直接教会操作",
                evidence=[3, 4, 7] if data["messages"][3].get("kind") == "action.completed" else [3, 5, 7])])
        return SimpleNamespace(content=json.dumps(result), prompt_tokens=10, completion_tokens=5, tool_calls=[])


class ConversationReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = SiteSkillStore(tmp.name)
        self.data = dict(model="mock", state={"run_id": "current", "goal": "继续预订"}, events=[])
        def emit(kind, payload, run="current", prior=False):
            seq = len(self.data["events"]) + 1
            self.data["events"].append(dict(seq=seq, step=0 if prior else seq, run_id=run, event_type=kind,
                                            review_context=prior, payload=payload))
        emit("user.input", dict(content="帮我预订会议室"), "first", True)
        emit("assistant.answer", dict(content="我不知道怎么选时间"), "first", True)
        emit("user.input", dict(content="在对应的会议室时间条上拖动选择"), "teach", True)
        emit("user.input", dict(content="继续预订"), prior=True)
        emit("observation.captured", dict(title="空间资源预定", url="https://internal.example.com"))
        emit("action.completed", dict(action_kind="task.update_plan",
             action_args=dict(operations=[], experience="用户指导拖动时间条")))
        emit("action.completed", dict(action_kind="gui.drag", action_args={}, execution_result=dict(ok=True)))
        emit("action.completed", dict(action_kind="task.update_plan",
             action_args=dict(operations=[], experience="已操作，确认状态未知")))

    def test_joint_review_audit_merge_recheck_and_no_double_count(self):
        model = ReviewModel("empty")
        result = learn(self.data, self.store, model)
        self.assertEqual(result["drafted"], 0)
        self.assertIn("未找到", result["details"][0])
        model.outcome = "practiced"
        self.data["attempt"] = "fresh"
        result = learn(self.data, self.store, model)
        self.assertEqual(len(model.calls), 4)
        self.assertEqual(result["sites"], {"空间资源预定": "updated"})
        draft, audit, merge = model.calls[-3:]
        self.assertEqual([m["seq"] for m in draft["messages"]], list(range(1, 9)))
        self.assertEqual([m["seq"] for m in audit["messages"]], [3, 5, 7])
        self.assertNotIn("internal.example", str(draft))
        self.assertEqual(merge["candidates"][0]["confidence"], "practiced")
        self.assertTrue((Path(result["path"]) / "report.json").exists())
        learn(self.data, self.store, model)
        self.assertEqual(len(model.calls), 4)
        self.data["attempt"] = "fresh-again"
        self.assertEqual(learn(self.data, self.store, model)["sites"]["空间资源预定"], "no_change")
        self.assertEqual(len(model.calls), 7)
        lesson, = self.store.read("空间资源预定")["lessons"]
        self.assertIn("待核验", render_lesson(lesson))
        self.assertEqual(lesson["occurrence_count"], 1)
        self.assertEqual(len(lesson["evidence"]), 1)

    def test_long_task_reserves_a_teaching_review_and_limits_action_excerpts(self):
        for i in range(40):
            events = self.data["events"]
            for payload in (dict(action_kind="gui.drag", action_args={"point": i}),
                            dict(action_kind="task.update_plan", action_args=dict(operations=[], experience=str(i)))):
                events.append(dict(seq=len(events)+1, step=len(events), event_type="action.completed",
                                   run_id="current", payload=payload))
        model = ReviewModel("empty")
        result = learn(self.data, self.store, model)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(len(model.calls), 9)
        overview, = [call for call in model.calls if call.get("conversation_review")]
        self.assertEqual(len([m for m in overview["messages"] if m.get("action_kind") == "gui.drag"]), 24)
        self.assertIn("时间条上拖动", str(overview["messages"]))

    def test_prior_practice_retains_its_own_run_identity(self):
        history = self.data["events"]
        history[4].update(event_type="action.completed", review_context=True, run_id="teach", step=0,
                          payload={"action_kind":"gui.drag", "title":"空间资源预定"})
        history[3], history[4] = history[4], history[3]
        history[3]["seq"], history[4]["seq"] = 4, 5
        history[6].update(event_type="observation.captured", payload={"title":"空间资源预定"})
        model = ReviewModel()
        learn(self.data, self.store, model)
        lesson, = self.store.read("空间资源预定")["lessons"]
        self.assertEqual(lesson["supporting_run_ids"], ["run:teach"])

    def test_user_only_instruction_without_plan_is_pending_and_not_loadable(self):
        self.data["events"] = self.data["events"][:5]
        result = learn(self.data, self.store, ReviewModel("pending"))
        self.assertEqual(result["unverified"], 1)
        self.assertIn("待验证", result["details"][0])
        self.assertEqual(self.store.available(), [])

    def test_cannot_promote_practice_or_cite_only_a_plan(self):
        model = ReviewModel()
        learn(self.data, self.store, model)
        draft, audit, merge = model.calls
        candidate, = audit["candidates"]
        evidence = SimpleNamespace(by_seq={e["seq"]: e for e in self.data["events"]})
        for ids in ([3, 6], [5, 7], [2, 7]):
            with self.assertRaises(ValueError):
                validate_segment(dict(lessons=[dict(candidate, evidence=ids)]), evidence, draft)
        item = {k: candidate[k] for k in LESSON_FIELDS}
        update = dict(candidate_ids=["candidate-1"], merge_ids=[], relation="supports",
                      lesson=dict(item, confidence="observed"))
        with self.assertRaises(ValueError):
            validate_merge(dict(updates=[update], discarded_candidates=[]), [candidate], {"lessons": []})
