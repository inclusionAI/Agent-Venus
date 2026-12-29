import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from venus_mcp.site_skills import digest
from venus_mcp.skill_evidence import clean
from venus_mcp.skill_learning import _segment_request, validate_segment
from venus_mcp.skill_merging import LESSON_FIELDS, validate_merge


class SkillLanguageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.audit = Path(tmp.name) / "extract-audit.json"
        self.packet = {"experience": "保存后先核对状态", "evidence_sequences": [1, 2]}
        self.evidence = SimpleNamespace(by_seq={
            1: {"seq": 1, "event_type": "observation.captured", "payload": {}},
            2: {"seq": 2, "event_type": "action.completed", "payload": {"action_kind": "browser.code"}},
        })
        self.lesson = dict(site="表格助手", site_caption="在线表格编辑器", title="核对保存状态",
                           when="点击保存后", do="查看右上角的 Save 状态", avoid="重复提交",
                           check="确认出现已保存", importance_reason="避免重复操作，可节省两步。",
                           confidence="observed", evidence=[1, 2], estimated_steps_saved=2, importance_score=60)

    def cache(self, lesson):
        fingerprint = digest(json.dumps(clean(self.packet), sort_keys=True, ensure_ascii=False))
        self.audit.write_text(json.dumps({
            "input_sha256": fingerprint, "responses": [json.dumps({"lessons": [lesson]})],
            "usage": {"prompt_tokens": 456}, "validation_errors": ["when must be English prose"],
        }), encoding="utf-8")

    def test_cached_chinese_response_is_revalidated_without_a_model_call(self):
        self.cache(self.lesson)
        client = Mock()
        result = _segment_request(self.evidence, self.packet, client, 1, self.audit)
        client.call.assert_not_called()
        self.assertEqual(result["lessons"], [self.lesson])
        self.assertEqual(result["usage"]["prompt_tokens"], 456)

    def test_retry_only_reports_current_validation_error(self):
        self.cache(dict(self.lesson, site=None))
        client = Mock()
        client.call.return_value = SimpleNamespace(
            content=json.dumps({"lessons": [self.lesson]}), prompt_tokens=10, completion_tokens=5, tool_calls=[])
        _segment_request(self.evidence, self.packet, client, 1, self.audit)
        feedback = client.call.call_args.args[0][-1]["content"]
        self.assertIn("Expected an application name", feedback)
        self.assertNotIn("English prose", feedback)

    def test_chinese_lessons_still_require_evidence_and_valid_fields(self):
        for fields in ({"evidence": [2]}, {"evidence": [1, 99]}, {"site": None},
                       {"do": "打开 https://example.com"}, {"title": "长" * 121},
                       {"importance_reason": ""}, {"confidence": "recovered"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_segment({"lessons": [dict(self.lesson, **fields)]}, self.evidence, self.packet)

    def test_merge_keeps_chinese_prose_and_validates_lineage(self):
        item = {key: self.lesson[key] for key in LESSON_FIELDS}
        update = dict(candidate_ids=["candidate-1"], merge_ids=[], relation="supports", lesson=item)
        data = dict(updates=[update], discarded_candidates=[])
        merged, = validate_merge(data, [self.lesson], {"lessons": []})
        self.assertEqual(merged["importance_reason"], item["importance_reason"])
        update["candidate_ids"] = ["candidate-2"]
        with self.assertRaises(ValueError):
            validate_merge(data, [self.lesson], {"lessons": []})
