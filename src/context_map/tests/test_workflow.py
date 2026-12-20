import json
import re
import tempfile
import unittest
from pathlib import Path

from context_map.cli import parser, run


class WorkflowTests(unittest.TestCase):
    def test_export_and_continue_in_another_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = ["--data-dir", str(root / "data")]
            project = ["--project", "课堂演示", *data]

            def invoke(*args):
                return run(parser().parse_args(args))

            demo = invoke("demo", *data)
            self.assertEqual(invoke("demo", *data)["added_events"], 0)
            nodes = invoke("status", *project)["nodes"]
            task = next(n for n in nodes if n["title"] == "验证原文追溯")
            self.assertEqual(task["status"], "in_progress")
            before = Path(demo["handoff"]).read_text(encoding="utf-8")
            self.assertIn("进行中", before)

            tid = "00000000-0000-4000-9000-000000000012"
            message = "对过页面和 SQL 里的来源编号，追溯这项收工了。"
            log = root / "rollout.jsonl"
            records = [
                {"type": "session_meta", "payload": {"id": tid}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": message}]}},
            ]
            log.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in records) + "\n", encoding="utf-8")
            imported = invoke("sync", *project, "--rollout", str(log))
            self.assertEqual(imported["messages"], demo["messages"] + 1)
            source = invoke("messages", *project, "--thread", tid)[0]["id"]
            self.assertEqual(invoke("messages", *project, "--source", source)["text"], message)
            op = {"action": "update", "node_id": task["id"], "source_id": source,
                  "status": "reported_done", "quote": "追溯这项收工了"}
            edit = root / "edit.json"
            edit.write_text(json.dumps(op, ensure_ascii=False), encoding="utf-8")
            invoke("update", *project, "--file", str(edit))
            exported = invoke("export", *project, "--include-sources", "--out", str(root / "new-session"))
            md = Path(exported["handoff"]).read_text(encoding="utf-8")
            html = Path(exported["map"]).read_text(encoding="utf-8")
            self.assertIn("已报告完成", md)
            self.assertIn("追溯这项收工了", md)
            anchors = re.findall(r"map\.private\.html#source/([\w-]+)", md)
            self.assertIn(source, anchors)
            self.assertTrue(all(anchor in html for anchor in anchors))
            self.assertIn(message, html)
