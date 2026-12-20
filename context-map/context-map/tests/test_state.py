"""Integration tests for Chinese state extraction, history and SQLite transactions."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from context_map.state import apply_update, snapshot, sync


def message(number, text, role="user"):
    return {"id": str(number), "turn_id": f"turn-{number}", "role": role, "text": text}


class StateTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "state.sqlite3"

    def test_natural_goal_scope_requests_and_question_tail(self):
        messages = [
            message(1, "我先和你讨论这个项目的目标：我们做一个离线实验助手，能记录和比较结果，对吗，有什么可以改进的地方吗？"),
            message(2, "那就按这个目标，先以实验日志为数据源。帮我明确数据怎么准备。"),
            message(3, "那就先做不训练模型的最小版本，帮我搭建项目框架，跑通读取和导出。"),
        ]
        sync(self.db, "p", "t", messages)
        nodes = snapshot(self.db, "p")["nodes"]
        self.assertEqual([(n["kind"], n["title"]) for n in nodes], [
            ("goal", "我们做一个离线实验助手，能记录和比较结果"),
            ("constraint", "先以实验日志为数据源"), ("task", "明确数据怎么准备"),
            ("task", "先做不训练模型的最小版本"), ("task", "搭建项目框架，跑通读取和导出"),
        ])

    def test_questions_code_narration_and_tentative_are_only_raw_messages(self):
        messages = [
            message(1, "> 项目目标是伪造。\n```text\n采用方案「丙」。\n```\n采用方案「甲」？\n暂定采用方案「乙」。"),
            message(2, "我正在保存到原目录。建议的有：。建议提供这些工具。建议进一步明确这几个地方。", "assistant"),
            message(3, "正在整理输出。已完成本地浏览器检查。", "assistant"),
        ]
        self.assertEqual(sync(self.db, "p", "t", messages), {"added_messages": 3, "added_events": 0})
        self.assertEqual([m["text"] for m in snapshot(self.db, "p")["messages"]], [m["text"] for m in messages])

    def test_proposal_adoption_retraction_each_has_the_correct_evidence(self):
        messages = [
            message(1, "建议考虑方案「按进度分组」。", "assistant"),
            message(2, "采用方案「按进度分组」。", "assistant"),
            message(3, "采用方案「按进度分组」。"), message(4, "撤回方案「按进度分组」。"),
        ]
        sync(self.db, "p", "t", messages[:2])
        self.assertEqual(snapshot(self.db, "p")["nodes"][0]["status"], "proposed")
        sync(self.db, "p", "t", messages)
        view = snapshot(self.db, "p")
        node, = view["nodes"]
        self.assertEqual(node["status"], "withdrawn")
        self.assertEqual([e["status"] for e in node["history"]], ["proposed", "adopted", "withdrawn"])
        self.assertEqual([e["action"] for e in node["history"]], ["create", "adopt", "retract"])
        for event, raw in zip(node["history"], (view["messages"][0], *view["messages"][2:])):
            self.assertEqual(event["source_id"], raw["id"])
            self.assertIn(event["quote"], raw["text"])

    def test_branch_updates_and_parent_links(self):
        messages = [
            message(1, "目标是记录实验。下一步：导出结果。"),
            message(2, "分支「移动端」：目标是检索实验。下一步：导出结果。"),
            message(3, "分支「移动端」：导出结果已完成。"),
            message(4, "分支「移动端」：把目标「检索实验」改为「浏览指标」。"),
        ]
        sync(self.db, "p", "t", messages)
        view = snapshot(self.db, "p")
        nodes = {(n["branch"], n["title"]): n for n in view["nodes"]}
        self.assertEqual(nodes["main", "导出结果"]["status"], "planned")
        self.assertEqual(nodes["移动端", "导出结果"]["status"], "reported_done")
        self.assertEqual(nodes["main", "记录实验"]["status"], "active")
        self.assertEqual(nodes["移动端", "检索实验"]["status"], "superseded")
        self.assertEqual(nodes["移动端", "浏览指标"]["status"], "active")
        by_id = {n["id"]: n for n in view["nodes"]}
        self.assertEqual({edge["kind"] for edge in view["edges"]}, {"subtask", "replaces"})
        for edge in view["edges"]:
            self.assertEqual(by_id[edge["source"]]["branch"], by_id[edge["target"]]["branch"])
        event = nodes["移动端", "导出结果"]["history"][0]
        self.assertIn("分支「移动端」", event["quote"])
        self.assertIn(event["quote"], messages[1]["text"])

    def test_same_project_cross_thread_continuation_distinct_sources_and_projects(self):
        sync(self.db, "p", "thread-a", [message(1, "下一步：接入数据。")])
        sync(self.db, "p", "thread-b", [message(1, "接入数据已完成。", "assistant")])
        sync(self.db, "q", "thread-a", [message(1, "下一步：接入数据。")])
        p = snapshot(self.db, "p")
        q = snapshot(self.db, "q")
        self.assertEqual(len({m["id"] for m in p["messages"] + q["messages"]}), 3)
        node, = p["nodes"]
        self.assertEqual(node["status"], "reported_done")
        self.assertEqual([e["source_id"] for e in node["history"]], [m["id"] for m in p["messages"]])
        self.assertEqual([m["thread_id"] for m in p["messages"]], ["thread-a", "thread-b"])
        self.assertTrue(all(m["turn_id"] == "turn-1" for m in p["messages"]))
        self.assertEqual(q["nodes"][0]["status"], "planned")
        self.assertNotEqual(q["nodes"][0]["id"], node["id"])

    def test_snapshot_rollback_rewrites_order_missing_and_late_failure(self):
        original = [message(1, "目标是展示趋势。"), message(2, "下一步：读取数据。")]
        sync(self.db, "p", "t", original)
        baseline = snapshot(self.db, "p")
        cases = {
            "short": original[:1], "reordered": original[::-1],
            "replaced": [message(1, "目标是备份。"), original[1]],
            "changed-role": [dict(original[0], role="assistant"), original[1]],
            "missing": original[1:], "empty": [],
            "duplicate-after-append": original + [message(3, "下一步：导出数据。"), original[0]],
            "malformed-after-append": original + [message(3, "下一步：导出数据。"), message(4, "  ")],
        }
        for name, incoming in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                sync(self.db, "p", "t", incoming)
            self.assertEqual(snapshot(self.db, "p"), baseline)
        self.assertEqual(sync(self.db, "p", "t", original + [message(3, "读取数据已完成。")]), {"added_messages": 1, "added_events": 1})

    def test_simultaneous_retries_only_add_one_copy(self):
        messages = [message(1, "目标是读取对话。"), message(2, "下一步：展示地图。")]
        gate = Barrier(4)

        def ingest(_):
            gate.wait(timeout=10)
            return sync(self.db, "p", "t", messages)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(ingest, range(4)))
        self.assertEqual(sorted((r["added_messages"], r["added_events"]) for r in results), [(0, 0)] * 3 + [(2, 2)])
        self.assertEqual(len(snapshot(self.db, "p")["nodes"]), 2)

    def test_manual_edits_enforce_evidence_and_are_repeatable(self):
        sync(self.db, "p", "t", [message(1, "仪表盘需要在本地打开。")])
        sync(self.db, "q", "t", [message(1, "仪表盘需要在本地打开。")])
        args = {"action": "create", "title": "本地打开", "kind": "constraint", "quote": "在本地打开"}
        sources = {p: snapshot(self.db, p)["messages"][0]["id"] for p in ("p", "q")}
        for source_id, quote in [(sources["q"], args["quote"]), (sources["p"], "云端打开")]:
            with self.assertRaises(ValueError):
                apply_update(self.db, "p", **(args | {"source_id": source_id, "quote": quote}))
        node_id = apply_update(self.db, "p", **args, source_id=sources["p"])
        self.assertEqual(apply_update(self.db, "p", **args, source_id=sources["p"]), node_id)
        node, = snapshot(self.db, "p")["nodes"]
        self.assertEqual(len(node["history"]), 1)
        self.assertEqual(node["source_id"], sources["p"])
        self.assertEqual(node["history"][0]["quote"], "在本地打开")


if __name__ == "__main__":
    unittest.main()
