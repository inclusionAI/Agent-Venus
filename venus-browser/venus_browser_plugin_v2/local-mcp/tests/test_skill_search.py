import json
import tempfile
import unittest
from pathlib import Path

from venus_mcp.site_skills import SiteSkillStore
from venus_mcp.skill_search import TaskSkills, search_skills


class SkillSearchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = SiteSkillStore(Path(directory.name))

    def add(self, site, title, *, when="", check=""):
        path = self.store.directory(site)
        path.mkdir()
        lesson = dict(id="example", title=title, when=when, do="", check=check, avoid="",
                      importance_score=55, importance_reason="Avoid retries", estimated_steps_saved=2)
        (path / "knowledge.json").write_text(
            json.dumps(dict(revision=1, lessons=[lesson])), encoding="utf-8")

    def test_generic_words_do_not_admit_unrelated_lessons(self):
        self.add("leetcode", "LeetCode 单行 exec 改写须验证实际插入文本")
        self.add("meeting", "资源预定：将指定时间条作为未验证的优先尝试入口")
        self.add("taobao", "淘宝“价格”排序前检查并关闭无障碍工具条", check="在浏览器中验证排序结果")
        queries = ["验证码 闯关 逐关 浏览器 验证", "验证码", "闯关 浏览器 验证"]
        skills = TaskSkills(self.store)
        groups = skills.search(queries, 1)["products"][0]["value"]
        self.assertEqual(groups, [{"query": q, "matches": []} for q in queries])
        self.assertFalse(skills.first_seen)
        self.add("challenge", "核对当前关卡", when="出现图片验证码时")
        matches = skills.search(queries[:1], 2)["products"][0]["value"][0]["matches"]
        self.assertEqual([m["id"] for m in matches], ["challenge/example"])

    def test_chinese_pairs_must_be_adjacent_and_in_order(self):
        self.add("room", "在会议室时间条上拖动选择")
        self.add("unrelated", "查看会议时间", check="核对区间条件")
        groups = search_skills(self.store, ["会议室", "会议室 拖动", "时间条"])
        for group in groups:
            self.assertEqual([m["id"] for m in group["matches"]], ["room/example"])

    def test_standalone_action_is_still_searchable(self):
        self.add("portal", "验证身份")
        self.add("docs", "查看浏览器设置")
        groups = search_skills(self.store, ["验证", "浏览器"])
        self.assertEqual([[m["id"] for m in group["matches"]] for group in groups],
                         [["portal/example"], ["docs/example"]])

    def test_site_aliases_mixed_scripts_and_english_stemming(self):
        self.add("leet-code", "修正缩进", check="Verify submitted solutions")
        self.add("shop", "Verify prices in the browser")
        groups = search_skills(self.store, ["LeetCode", "ＬｅｅｔＣｏｄｅ缩进", 'browser "solution" verify'])
        for group in groups:
            self.assertEqual([m["id"] for m in group["matches"]], ["leet-code/example"])
