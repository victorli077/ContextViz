import json
import re
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing

from context_map.cli import parser, run
from context_map.experiments import record_experiment, comparison_groups
from context_map.render import render_map, render_handoff
from context_map.retrieval import search, recall
from context_map.state import sync, snapshot
from scripts.run_long_context import execute


def payload(html):
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)[1])


class LongContextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "state.sqlite3"

    def test_original_fact_search_is_indexed_incrementally_and_project_scoped(self):
        early = "旁支约定，讽刺语句标为中性。"
        rows = [{"id": "1", "role": "user", "text": early}]
        rows += [{"id": str(i), "role": "user", "text": "界面和字体讨论" * 25 + str(i)} for i in range(2, 160)]
        sync(self.db, "p", "t", rows)
        sync(self.db, "secret", "t", [{"id": "1", "role": "user", "text": "讽刺语句标为不公开的结果"}])
        result = search(self.db, "p", "讽刺语句该标为中性吗", limit=2)
        self.assertEqual(result["evidence"][0]["text"], early)
        self.assertEqual(snapshot(self.db, "p")["nodes"], [])
        with closing(sqlite3.connect(self.db)) as conn:
            before = conn.execute("SELECT COUNT(*) FROM search_chunks").fetchone()[0]
        rows.append({"id": "160", "role": "user", "text": "新增葡萄标签分类约定。"})
        sync(self.db, "p", "t", rows)
        fresh = search(self.db, "p", "葡萄标签", limit=1)["evidence"][0]
        self.assertIn("葡萄", fresh["text"])
        self.assertNotIn("不公开", json.dumps(result, ensure_ascii=False))
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM search_chunks").fetchone()[0], before + 1)

    def test_chunk_offsets_and_explicit_context_lifetimes(self):
        text = "文档讨论。" * 100 + "跨窗口的隐藏短语" + "后续内容。" * 100
        rows = [{"id": "0", "role": "user", "text": text},
                {"id": "1", "role": "user", "turn_id": "a", "text": "项目目标是追溯实验。项目要求：长期保存来源。\n本轮要求：简短回答。"},
                {"id": "2", "role": "user", "turn_id": "b", "text": "本会话要求：只讨论布局。"}]
        sync(self.db, "p", "t", rows)
        result = search(self.db, "p", "跨窗口隐藏短语")
        source = {m["id"]: m["text"] for m in snapshot(self.db, "p")["messages"]}
        for hit in result["evidence"]:
            self.assertEqual(hit["text"], source[hit["source_id"]][hit["start"]:hit["end"]])
        self.assertEqual([n["title"] for n in result["effective_constraints"]], ["长期保存来源"])
        same_thread = search(self.db, "p", "要求", context_thread="t")
        self.assertEqual(len(same_thread["effective_constraints"]), 2)

    def test_experiment_updates_keep_metadata_versions_and_field_sources(self):
        rows = [{"id": "1", "role": "user", "text": "项目目标是实验追踪。"},
                {"id": "2", "role": "assistant", "text": "实验 R1 已完成，模型=BERT，数据集=D，版本=v1，划分=验证集，协议=固定划分，macro-F1=85%，seed=42。"},
                {"id": "3", "role": "assistant", "text": "更正实验 r1：macro-F1=0.83。"}]
        sync(self.db, "p", "t", rows)
        view = snapshot(self.db, "p")
        exp, = [n for n in view["nodes"] if n["kind"] == "experiment"]
        self.assertEqual(exp["details"]["metrics"]["macro_f1"]["value"], .83)
        self.assertEqual(exp["details"]["split"], "validation")
        self.assertEqual([e["details"]["metrics"]["macro_f1"]["value"] for e in exp["history"]], [.85, .83])
        self.assertNotEqual(exp["details"]["field_sources"]["model"], exp["details"]["field_sources"]["metrics.macro_f1"])
        self.assertEqual(sync(self.db, "p", "t", rows)["added_events"], 0)

    def test_incompatible_and_proposed_results_are_separate(self):
        rows = [
            "实验 A 已完成，模型=M，数据集=D，版本=v1，划分=validation，协议=p，macro-F1=0.80。",
            "实验 B 已完成，模型=N，数据集=D，版本=v1，划分=validation，协议=p，macro-F1=0.85。",
            "实验 C 已完成，模型=N，数据集=D，版本=v2，划分=test，协议=p，macro-F1=0.99。",
            "实验 D 建议运行，预计macro-F1=0.999。",
            "实验 E 已完成，macro-F1=0.88。",
        ]
        sync(self.db, "p", "t", [{"id": str(i), "role": "assistant", "text": t} for i, t in enumerate(rows)])
        view = snapshot(self.db, "p")
        compared = comparison_groups(view["nodes"])
        validation = next(g for g in compared["groups"] if g["split"] == "validation")
        self.assertEqual(validation["best_run_ids"], ["B"])
        self.assertEqual(len(validation["runs"]), 2)
        self.assertEqual(compared["incomplete"][0]["run_id"], "E")
        self.assertEqual(next(n for n in view["nodes"] if n["details"]["run_id"] == "D")["details"]["metrics"], {})

    def test_structured_record_evidence_retries_and_old_correction_rejection(self):
        sync(self.db, "p", "t", [{"id": "1", "role": "user", "text": "试验X的macro-F1是0.80。"},
                                  {"id": "2", "role": "user", "text": "更正试验X的macro-F1为0.82。"}])
        sources = snapshot(self.db, "p")["messages"]
        args = dict(run_id="X", quote=sources[0]["text"], source_id=sources[0]["id"], details={"metrics": {"macro_f1": .80}})
        node = record_experiment(self.db, "p", **args)
        self.assertEqual(record_experiment(self.db, "p", **args), node)
        record_experiment(self.db, "p", **dict(args, source_id=sources[1]["id"], quote=sources[1]["text"], details={"metrics": {"macro_f1": .82}}))
        baseline = snapshot(self.db, "p")
        with self.assertRaises(ValueError):
            record_experiment(self.db, "p", **dict(args, details={"metrics": {"macro_f1": .79}}))
        with self.assertRaises(ValueError):
            record_experiment(self.db, "p", **dict(args, quote="不存在的结果"))
        with self.assertRaises(ValueError):
            record_experiment(self.db, "p", **dict(args, details={"metrics": {"macro_f1": float("nan")}}))
        self.assertEqual(snapshot(self.db, "p"), baseline)

    def test_bounded_recall_retains_early_goal_and_current_constraints(self):
        text = "项目目标是维护实验进度。项目要求：仅用验证集选择模型。"
        sync(self.db, "p", "t", [{"id": "0", "role": "user", "text": text}] +
             [{"id": str(i), "role": "user", "text": "实验进度与约束讨论" * 60} for i in range(1, 20)])
        pack = recall(self.db, "p", "实验进度与约束", max_chars=1800)
        self.assertLessEqual(len(json.dumps(pack, ensure_ascii=False, separators=(",", ":"))), 1800)
        self.assertEqual(pack["current_goals"][0]["title"], "维护实验进度")
        self.assertEqual(pack["effective_constraints"][0]["title"], "仅用验证集选择模型")
        self.assertTrue(pack["omitted"])

    def test_experiment_share_redaction_and_private_history(self):
        text = '运行X完成，F1是0.8，联系owner@example.com。'
        sync(self.db, "p", "t", [{"id": "1", "role": "user", "text": text}])
        source = snapshot(self.db, "p")["messages"][0]["id"]
        record_experiment(self.db, "p", run_id="X", source_id=source, quote=text,
                          details={"model": "owner@example.com", "metrics": {"f1": .8}, "config": {"api_key": "FAKE_SECRET_VALUE"}})
        view = snapshot(self.db, "p")
        html = render_map(view)
        self.assertNotIn("FAKE_SECRET_VALUE", html)
        self.assertNotIn("owner@example.com", html)
        self.assertNotIn(source, html)
        self.assertIn("experiment", [n["kind"] for n in payload(html)["nodes"]])
        private = render_map(view, include_sources=True)
        self.assertIn("FAKE_SECRET_VALUE", private)
        self.assertIn("timelineView", private)
        self.assertIn("实验记录", render_handoff(view))

    def test_parallel_first_index_and_migration(self):
        sync(self.db, "p", "t", [{"id": "1", "role": "user", "text": "项目目标是跨会话读取。"}])
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: search(self.db, "p", "项目目标"), range(3)))
        self.assertTrue(all(r["current_goals"][0]["title"] == "跨会话读取" for r in results))

    def test_normal_cli_long_conversation_pipeline(self):
        # Runs the same normal rollout->CLI->SQLite->recall->HTML path as the demo.
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            report = execute(self.root / "out", self.root / "fixtures")
        self.assertEqual(report["status"], "passed")
        self.assertEqual([c["messages"] for c in report["cases"]], [180, 280, 420])
        result = run(parser().parse_args(["recall", "--project", "L03长对话验收", "--data-dir", str(self.root / "out/.state"),
                                         "--query", "有效约束和实验结果", "--max-chars", "2500"]))
        self.assertIn("可续聊的长对话实验地图", json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
