import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from context_map import connector


THREAD = "980b8182-a9d6-4795-a0b0-5de0de524ad9"
OTHER_THREAD = "ca7b80d7-a181-48d0-8e41-6f7ae506d453"


def record(kind, payload):
    return {"type": kind, "payload": payload}


def raw_text(role, text, native_id, phase=None):
    content_type = "input_text" if role == "user" else "output_text"
    return record("response_item", {
        "type": "message", "role": role, "id": native_id, "phase": phase,
        "content": [{"type": content_type, "text": text}],
    })


def api_text(role, text, native_id, phase=None):
    if role == "user":
        return {"type": "userMessage", "id": native_id, "content": [{"type": "text", "text": text}]}
    return {"type": "agentMessage", "id": native_id, "text": text, "phase": phase}


def turn(native_id, items):
    return {"id": native_id, "itemsView": "full", "items": items}


class CodexReaderTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.log = self.home / "sessions/2026/01/15" / f"rollout-test-{THREAD}.jsonl"
        self.log.parent.mkdir(parents=True)

    def write_log(self, rows):
        rows = [record("session_meta", {"id": THREAD}), *rows]
        self.log.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8",
        )

    def test_realistic_formats_have_identical_order_text_and_source_anchors(self):
        question = "首版支持哪种导出格式？"
        answer = "采用 Markdown。"
        wrapper = "<send_user_message_question_reply>" + json.dumps(
            [{"question": question, "answer": answer}], ensure_ascii=False,
        ) + "</send_user_message_question_reply>"
        host = "<environment_context>宿主路径</environment_context>"
        prompt = host + "\n请维护项目目标。"
        final = "已记录格式。"
        # Two formats of the same async card can coexist in a rollout.
        card = record("event_msg", {
            "type": "item_completed", "turn_id": "a", "item": {
                "type": "AgentMessage", "id": "card", "phase": "final_answer", "delivery": "async",
                "content": [{"type": "Text", "text": question}],
            },
        })
        self.write_log([
            record("turn_context", {"turn_id": "a"}), raw_text("user", host, "host"),
            raw_text("user", prompt, "u1"), raw_text("assistant", "准备读取。", "tmp", "commentary"),
            record("response_item", {"type": "function_call", "name": "opaque", "arguments": "{}"}),
            card, raw_text("assistant", question, "card", "final_answer"),
            record("turn_context", {"turn_id": "b"}), raw_text("user", wrapper, "u2"),
            raw_text("user", wrapper, "u3"), raw_text("assistant", final, "a1", "final_answer"),
            record("event_msg", {"type": "agent_message", "message": final}),
        ])
        first = turn("a", [
            api_text("user", host, "host"), api_text("user", prompt, "u1"),
            api_text("assistant", "准备读取。", "tmp", "commentary"),
            {"type": "commandExecution", "id": "cmd", "aggregatedOutput": "内部日志"},
            api_text("assistant", question, "card", "final_answer"),
        ])
        second = turn("b", [
            api_text("user", wrapper, "u2"), api_text("user", wrapper, "u3"),
            api_text("assistant", final, "a1", "final_answer"),
        ])
        call = Mock(side_effect=[
            {"data": [first], "nextCursor": "page-two"}, {"data": [second], "nextCursor": None},
        ])
        with patch.object(connector, "_client", return_value=nullcontext(call)):
            received, backend = connector.read_thread_with_source(THREAD)
        self.assertEqual("app-server", backend)
        self.assertEqual(["thread/turns/list"] * 2, [entry.args[0] for entry in call.call_args_list])
        self.assertEqual("page-two", call.call_args_list[1].args[1]["cursor"])
        self.assertEqual("asc", call.call_args_list[0].args[1]["sortDirection"])
        self.assertEqual("full", call.call_args_list[0].args[1]["itemsView"])
        expected = ["请维护项目目标。", question, question + "\n" + answer, question + "\n" + answer, final]
        self.assertEqual(expected, [row["text"] for row in received])
        self.assertNotEqual(received[2]["id"], received[3]["id"])
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}), patch.object(
            connector, "_read_server", side_effect=connector.SessionReadError("不可用"),
        ):
            replay, backend = connector.read_thread_with_source(THREAD)
            self.assertEqual("rollout", backend)
            self.assertEqual(received, replay)
            with self.assertRaisesRegex(connector.SessionReadError, "未找到该 UUID"):
                connector.read_thread(OTHER_THREAD)

    def test_legacy_fallback_only_for_unsupported_method(self):
        turns = [turn("a", [api_text("user", "继续", "u")])]
        unsupported = connector._RpcError({"code": -32601, "message": "Method not found"})
        call = Mock(side_effect=[unsupported, {"thread": {"turns": turns}}])
        with patch.object(connector, "_client", return_value=nullcontext(call)):
            messages = connector._read_server(THREAD)
        self.assertEqual("继续", messages[0]["text"])
        self.assertEqual(("thread/read", {"threadId": THREAD, "includeTurns": True}), call.call_args.args)
        direct_error = connector._RpcError({"code": -32602, "message": "private content"})
        call = Mock(side_effect=direct_error)
        with patch.object(connector, "_client", return_value=nullcontext(call)):
            with self.assertRaises(connector.SessionReadError) as failure:
                connector._read_server(THREAD)
        self.assertEqual(1, call.call_count)
        self.assertNotIn("private content", str(failure.exception))

    def test_incomplete_malformed_or_cyclic_pages_are_rejected(self):
        cases = [
            ([{}], "分页结果"), ([{"data": [{"id": "a"}]}], "缺少消息列表"),
            ([{"data": [{"items": [], "itemsView": "summary"}]}], "未返回完整"),
            ([{"data": [], "nextCursor": {}}], "分页位置无效"),
            ([{"data": [], "nextCursor": "repeat"}] * 2, "重复返回"),
        ]
        for replies, expected in cases:
            with self.subTest(expected=expected), patch.object(
                connector, "_client", return_value=nullcontext(Mock(side_effect=replies)),
            ):
                with self.assertRaisesRegex(connector.SessionReadError, expected):
                    connector._read_server(THREAD)

    def test_log_detects_corruption_mismatched_id_and_partial_live_append(self):
        self.write_log([raw_text("user", "继续", "u")])
        with self.assertRaisesRegex(connector.SessionReadError, "会话 ID"):
            connector.read_rollout(self.log, OTHER_THREAD)
        with self.log.open("ab") as stream:
            stream.write(b'{"partial":')
        _, messages = connector.read_rollout(self.log, THREAD)
        self.assertEqual(["继续"], [row["text"] for row in messages])
        with self.log.open("ab") as stream:
            stream.write(b"\n")
        with self.assertRaisesRegex(connector.SessionReadError, "第 3 行"):
            connector.read_rollout(self.log)
        self.write_log([{"type": "event_msg", "payload": []}])
        with self.assertRaisesRegex(connector.SessionReadError, "第 2 行"):
            connector.read_rollout(self.log)

    def test_inherited_subagent_content_and_host_only_messages_are_excluded(self):
        host = "# AGENTS.md instructions for demo\n<INSTRUCTIONS>环境</INSTRUCTIONS>\n"
        host += "<external_codex_apps_open_page>{}</external_codex_apps_open_page>"
        rows = [
            record("session_meta", {"id": THREAD, "subagent_history_start_ordinal": 2}),
            raw_text("user", "父会话引用", "parent"), raw_text("user", host, "host"),
            raw_text("user", host + "\n本地问题", "user"),
        ]
        self.log.write_text(
            "".join(json.dumps(dict(row, ordinal=i)) + "\n" for i, row in enumerate(rows)),
            encoding="utf-8",
        )
        _, messages = connector.read_rollout(self.log)
        self.assertEqual(["本地问题"], [row["text"] for row in messages])


if __name__ == "__main__":
    unittest.main()
