import json
import re
import tempfile
import unittest
from pathlib import Path

from context_map.cli import export, parser, project_dir, run
from context_map.render import render_handoff, render_map
from context_map.state import apply_update, snapshot, sync


def payload(html):
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)[1])


class SharingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / "state.sqlite3"
        self.project = "陈某的项目 owner@example.com"
        self.thread = "317e5404-f253-4a2c-a011-32d51776a077"
        self.fake_api_key = "sk-" + "FAKE_SECRET_123456789"
        self.messages = [
            {"id": "1", "role": "user", "text": "项目目标是联系 owner@example.com 和 13800138000。\n项目要求：password=FAKE_PASSWORD_123 保存在本地。"},
            {"id": "2", "role": "user", "text": f"分支「陈某」：下一步：检查 {self.fake_api_key} 和 D:\\Private\\notes.txt。"},
            {"id": "3", "role": "user", "text": "旁支闲聊 RAW_MESSAGE_ONLY_SENTINEL。"},
            {"id": "4", "role": "user", "text": "下一步：OLD_HISTORY_ONLY_SENTINEL。"},
            {"id": "5", "role": "user", "text": "撤回任务「OLD_HISTORY_ONLY_SENTINEL」。"},
        ]
        sync(self.db, self.project, self.thread, self.messages)
        self.view = snapshot(self.db, self.project)

    def test_default_map_keeps_only_redacted_linked_quotes_without_original_ids(self):
        html = render_map(self.view, redact_literals=["陈某"])
        md = render_handoff(self.view, redact_literals=["陈某"])
        for artifact in (html, md):
            for secret in ("owner@example.com", "13800138000", "FAKE_PASSWORD_123", self.fake_api_key,
                           "D:\\Private", "RAW_MESSAGE_ONLY_SENTINEL", "OLD_HISTORY_ONLY_SENTINEL", self.thread, "陈某"):
                self.assertNotIn(secret, artifact)
            for node in self.view["nodes"]:
                self.assertNotIn(node["id"], artifact)
                self.assertNotIn(node["source_id"], artifact)
        data = payload(html)
        self.assertTrue(data["messages"])
        self.assertEqual(data["visibility"], "share")
        fragments = {m["id"] for m in data["messages"]}
        for message in data["messages"]:
            self.assertEqual(set(message), {"id", "role", "text", "excerpt", "truncated"})
            self.assertTrue(message["excerpt"])
        for node in data["nodes"]:
            self.assertTrue(node["history"])
            self.assertFalse({"scope_thread_id", "scope_turn_id"} & node.keys())
            self.assertIn(node["source_id"], fragments)
            for event in node["history"]:
                self.assertIn(event["source_id"], fragments)
                self.assertEqual(set(event), {"action", "status", "source_id"})
        self.assertIn("[邮箱已隐藏]", html)
        self.assertIn("[手机号已隐藏]", html)
        self.assertIn("已隐藏", md)
        # Rendering never changes the retained local evidence.
        self.assertEqual(snapshot(self.db, self.project), self.view)

    def test_private_export_is_explicit_and_uses_separate_names(self):
        shared = export(self.view, self.root / "out")
        share_html = Path(shared["map"]).read_text(encoding="utf-8")
        private = export(self.view, self.root / "out", include_sources=True)
        self.assertFalse(shared["contains_sources"])
        self.assertTrue(private["contains_sources"])
        self.assertNotEqual(shared["map"], private["map"])
        self.assertEqual(Path(shared["map"]).read_text(encoding="utf-8"), share_html)
        html = Path(private["map"]).read_text(encoding="utf-8")
        md = Path(private["handoff"]).read_text(encoding="utf-8")
        self.assertIn("RAW_MESSAGE_ONLY_SENTINEL", html)
        self.assertIn(self.thread, html)
        self.assertIn(self.thread, md)
        self.assertIn('href="handoff.private.md"', html)
        self.assertIn("map.private.html#source/", md)

    def test_cli_defaults_to_share_and_custom_redactions_apply_to_both_files(self):
        data = self.root / "data"
        args = ["--project", "课堂演示", "--data-dir", str(data)]
        result = run(parser().parse_args(["demo", "--data-dir", str(data), "--redact", "对话地图"]))
        self.assertEqual(result["visibility"], "share")
        self.assertEqual(Path(result["map"]).parent.name, "share")
        self.assertTrue(payload(Path(result["map"]).read_text(encoding="utf-8"))["messages"])
        self.assertTrue(result["contains_excerpts"])
        private = run(parser().parse_args(["export", *args, "--include-sources"]))
        self.assertEqual(Path(private["map"]).parent.name, "private")
        self.assertTrue(payload(Path(private["map"]).read_text(encoding="utf-8"))["messages"])
        shared = run(parser().parse_args(["export", *args, "--share", "--redact", "数据保存在本地"]))
        for key in ("map", "handoff"):
            self.assertNotIn("数据保存在本地", Path(shared[key]).read_text(encoding="utf-8"))
        self.assertTrue((project_dir(data, "课堂演示") / "state.sqlite3").is_file())

    def test_summary_only_mode_omits_all_dialogue(self):
        html = render_map(self.view, summary_only=True)
        data = payload(html)
        self.assertEqual(data["messages"], [])
        self.assertTrue(all(not node["history"] and "source_id" not in node for node in data["nodes"]))
        result = run(parser().parse_args(["demo", "--data-dir", str(self.root / "summary"), "--summary-only"]))
        self.assertFalse(result["contains_excerpts"])
        self.assertEqual(payload(Path(result["map"]).read_text(encoding="utf-8"))["messages"], [])

    def test_unrelated_text_in_a_linked_message_and_forged_quotes_are_excluded(self):
        db = self.root / "linked.sqlite3"
        rows = [{"id": "1", "role": "user", "text": "下一步：完成演示。\n同一消息里的闲聊 UNRELATED_IN_LINKED_MESSAGE。"},
                {"id": "2", "role": "assistant", "text": "完成演示已完成。\n不相关补充 UNRELATED_ASSISTANT_TEXT。"}]
        sync(db, "p", "t", rows)
        view = snapshot(db, "p")
        view["nodes"][0]["history"].append(dict(view["nodes"][0]["history"][-1], quote="FORGED_QUOTE"))
        html = render_map(view)
        for text in ("UNRELATED_IN_LINKED_MESSAGE", "UNRELATED_ASSISTANT_TEXT", "FORGED_QUOTE"):
            self.assertNotIn(text, html)
        excerpts = payload(html)["messages"]
        self.assertEqual([m["role"] for m in excerpts], ["user", "assistant"])
        self.assertEqual([m["text"] for m in excerpts], ["下一步：完成演示", "完成演示已完成"])
        self.assertNotIn("完成演示已完成", render_handoff(view))

    def test_long_node_history_keeps_initial_request_and_latest_changes(self):
        db = self.root / "history.sqlite3"
        rows = [{"id": "0", "role": "user", "text": "下一步：验证展示。"}]
        for i in range(1, 12):
            rows.append({"id": str(i), "role": "assistant",
                         "text": "正在验证展示。" if i % 2 else "验证展示已完成。"})
        sync(db, "p", "t", rows)
        data = payload(render_map(snapshot(db, "p")))
        node, = data["nodes"]
        self.assertEqual(len(node["history"]), 6)
        self.assertEqual(len(data["messages"]), 6)
        self.assertEqual(data["messages"][0]["text"], "下一步：验证展示")
        self.assertEqual(node["history"][-1]["status"], "in_progress")

    def test_redaction_precedes_excerpt_truncation(self):
        db = self.root / "long-quote.sqlite3"
        text = "内容" * 190 + " password=" + "SECRET_VALUE_" * 80
        sync(db, "p", "t", [{"id": "1", "role": "user", "text": text}])
        source = snapshot(db, "p")["messages"][0]["id"]
        apply_update(db, "p", action="create", kind="task", title="验证长片段脱敏", source_id=source, quote=text)
        data = payload(render_map(snapshot(db, "p")))
        self.assertNotIn("SECRET_VALUE", json.dumps(data))
        self.assertLessEqual(len(data["messages"][0]["text"]), 401)

    def test_private_html_keeps_chat_as_data_even_with_script_end_tags(self):
        malicious = "</script><script>alert('FAKE')</script>"
        sync(self.db, self.project, "other", [{"id": "1", "role": "user", "text": malicious}])
        html = render_map(snapshot(self.db, self.project), include_sources=True)
        self.assertNotIn(malicious, html)
        self.assertEqual(payload(html)["messages"][-1]["text"], malicious)

    def test_cli_rejects_conflicting_export_options_before_writing(self):
        for extra in (["--context-turn", "t"], ["--context-thread", "c"],
                      ["--include-sources", "--redact", "name"], ["--include-sources", "--summary-only"]):
            data = self.root / "untouched"
            with self.assertRaises(ValueError):
                run(parser().parse_args(["demo", "--data-dir", str(data), *extra]))
            self.assertFalse(data.exists())


if __name__ == "__main__":
    unittest.main()
