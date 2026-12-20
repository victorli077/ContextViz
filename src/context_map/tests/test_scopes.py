import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from context_map.render import render_handoff, render_map
from context_map.scopes import applies
from context_map.state import apply_update, snapshot, sync


def message(number, text, turn=None, role="user"):
    result = {"id": str(number), "role": role, "text": text}
    if turn is not None:
        result["turn_id"] = turn
    return result


class ScopeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "state.sqlite3"

    def test_temporary_and_unknown_requirements_never_enter_new_chat_handoff(self):
        rows = [message(1, "项目要求：数据保存在本地。\n要求：仅本轮回答使用英文。\n要求：当前会话回答简短。\n要求：使用蓝色。", "turn-1")]
        sync(self.db, "p", "chat-1", rows)
        data = snapshot(self.db, "p")
        nodes = {n["scope"]: n for n in data["nodes"]}
        self.assertEqual(set(nodes), {"project", "turn", "thread", "unknown"})
        self.assertEqual(nodes["unknown"]["status"], "pending")
        self.assertTrue(applies(nodes["turn"], thread_id="chat-1", turn_id="turn-1"))
        self.assertFalse(applies(nodes["turn"], thread_id="chat-2", turn_id="turn-1"))
        for include_sources in (False, True):
            md = render_handoff(data, include_sources=include_sources)
            self.assertIn("数据保存在本地", md)
            for title in ("仅本轮回答使用英文", "当前会话回答简短", "使用蓝色"):
                self.assertNotIn(title, md)
        own = render_handoff(data, include_sources=True, context_thread="chat-1", context_turn="turn-1")
        self.assertIn("当前会话回答简短", own)
        self.assertIn("仅本轮回答使用英文", own)
        self.assertNotIn("使用蓝色", own)
        self.assertIn("使用蓝色", render_map(data, include_sources=True))
        self.assertNotIn("使用蓝色", render_map(data))

    def test_turn_expires_on_next_user_turn_but_not_assistant_or_same_turn(self):
        rows = [message(1, "要求：仅本轮回答使用英文。", "a")]
        sync(self.db, "p", "t", rows)
        rows += [message(2, "收到。", "a", "assistant"), message(3, "补充一下。", "a")]
        sync(self.db, "p", "t", rows)
        self.assertEqual(snapshot(self.db, "p")["nodes"][0]["status"], "active")
        rows += [message(4, "继续讨论项目。", "b")]
        sync(self.db, "p", "t", rows)
        data = snapshot(self.db, "p")
        node, = data["nodes"]
        self.assertEqual(node["status"], "expired")
        self.assertEqual(node["history"][-1]["action"], "expire")
        self.assertEqual(sync(self.db, "p", "t", rows)["added_events"], 0)
        self.assertEqual(snapshot(self.db, "p"), data)
        self.assertNotIn(node["title"], render_handoff(data, include_sources=True, context_thread="t", context_turn="a"))

    def test_missing_turn_ids_use_user_message_boundaries(self):
        rows = [message(1, "要求：这次回复只写一句。"), message(2, "收到。", role="assistant")]
        sync(self.db, "p", "t", rows)
        node, = snapshot(self.db, "p")["nodes"]
        self.assertEqual(node["status"], "active")
        self.assertTrue(node["scope_turn_id"])
        sync(self.db, "p", "t", rows + [message(3, "现在解释实现。")])
        self.assertEqual(snapshot(self.db, "p")["nodes"][0]["status"], "expired")

    def test_thread_constraints_are_bound_to_their_own_chat(self):
        rows = [message(1, "要求：本会话保持简短。", "a")]
        sync(self.db, "p", "chat-a", rows)
        sync(self.db, "p", "chat-b", rows)
        nodes = snapshot(self.db, "p")["nodes"]
        self.assertEqual(len(nodes), 2)
        self.assertEqual({n["scope_thread_id"] for n in nodes}, {"chat-a", "chat-b"})
        self.assertEqual(sum(applies(n, thread_id="chat-a") for n in nodes), 1)

    def test_user_can_confirm_unknown_scope_and_cannot_promote_explicit_temporary_quote(self):
        rows = [message(1, "要求：使用蓝色。", "a"), message(2, "这条要求作为项目要求长期有效。", "b")]
        sync(self.db, "p", "t", rows)
        data = snapshot(self.db, "p")
        node = data["nodes"][0]
        source = data["messages"][-1]["id"]
        with self.assertRaises(ValueError):
            apply_update(self.db, "p", action="update", node_id=node["id"], source_id=data["messages"][0]["id"],
                         quote="要求：使用蓝色", scope="project")
        apply_update(self.db, "p", action="update", node_id=node["id"], source_id=source,
                     quote="这条要求作为项目要求长期有效", scope="project")
        updated = snapshot(self.db, "p")["nodes"][0]
        self.assertEqual((updated["scope"], updated["status"]), ("project", "active"))
        self.assertEqual(updated["history"][0]["scope"], "unknown")
        self.assertEqual(updated["history"][-1]["scope"], "project")
        self.assertIn("使用蓝色", render_handoff(snapshot(self.db, "p")))
        rows += [message(3, "要求：仅本轮使用红色。", "c")]
        sync(self.db, "p", "t", rows)
        source = snapshot(self.db, "p")["messages"][-1]["id"]
        with self.assertRaises(ValueError):
            apply_update(self.db, "p", action="create", kind="constraint", title="使用红色", scope="project",
                         source_id=source, quote="要求：仅本轮使用红色")

    def test_project_prefix_does_not_override_a_narrower_or_ambiguous_time_limit(self):
        sync(self.db, "p", "t", [message(1, "项目要求：仅本轮使用英文。\n项目要求：今天使用红色。", "a")])
        nodes = snapshot(self.db, "p")["nodes"]
        self.assertEqual([n["scope"] for n in nodes], ["turn", "unknown"])
        self.assertEqual([n["status"] for n in nodes], ["active", "pending"])
        self.assertNotIn("使用英文", render_handoff(snapshot(self.db, "p")))
        self.assertNotIn("使用红色", render_handoff(snapshot(self.db, "p")))

    def test_repeated_temporary_requirement_gets_a_new_lifetime_and_can_be_reconfirmed(self):
        rows = [message(1, "本轮要求：使用英文。", "a"), message(2, "本轮要求：使用英文。", "b")]
        sync(self.db, "p", "t", rows)
        data = snapshot(self.db, "p")
        self.assertEqual([n["status"] for n in data["nodes"]], ["expired", "active"])
        self.assertEqual([n["scope_turn_id"] for n in data["nodes"]], ["a", "b"])
        expired = data["nodes"][0]
        rows += [message(3, "今后都使用英文。", "c")]
        sync(self.db, "p", "t", rows)
        source = snapshot(self.db, "p")["messages"][-1]["id"]
        operation = dict(action="update", node_id=expired["id"], source_id=source,
                         quote="今后都使用英文", scope="project")
        apply_update(self.db, "p", **operation)
        after = snapshot(self.db, "p")
        confirmed = next(n for n in after["nodes"] if n["id"] == expired["id"])
        self.assertEqual((confirmed["scope"], confirmed["status"]), ("project", "active"))
        self.assertIsNone(confirmed["scope_thread_id"])
        self.assertIsNone(confirmed["scope_turn_id"])
        self.assertIn("使用英文", render_handoff(after))
        apply_update(self.db, "p", **operation)
        self.assertEqual(snapshot(self.db, "p"), after)

    def test_assistant_cannot_confirm_a_long_term_requirement(self):
        sync(self.db, "p", "t", [message(1, "项目要求：使用绿色。", "a", "assistant")])
        source = snapshot(self.db, "p")["messages"][0]["id"]
        operation = dict(action="create", kind="constraint", title="使用绿色", source_id=source, quote="项目要求：使用绿色")
        with self.assertRaises(ValueError):
            apply_update(self.db, "p", **operation, scope="project")
        apply_update(self.db, "p", **operation)
        node, = snapshot(self.db, "p")["nodes"]
        self.assertEqual((node["scope"], node["status"]), ("unknown", "pending"))
        self.assertNotIn("使用绿色", render_handoff(snapshot(self.db, "p")))

    def test_editing_a_requirement_to_temporary_or_ambiguous_does_not_keep_project_scope(self):
        rows = [message(1, "项目要求：使用英文。", "a"), message(2, "仅本轮使用红色。", "b")]
        sync(self.db, "p", "t", rows)
        data = snapshot(self.db, "p")
        node = data["nodes"][0]
        apply_update(self.db, "p", action="update", node_id=node["id"], title="使用红色",
                     source_id=data["messages"][-1]["id"], quote="仅本轮使用红色")
        updated = snapshot(self.db, "p")["nodes"][0]
        self.assertEqual((updated["scope"], updated["scope_turn_id"]), ("turn", "b"))
        self.assertNotIn("使用红色", render_handoff(snapshot(self.db, "p")))
        # A generated title must not manufacture a long-term authorization.
        apply_update(self.db, "p", action="create", kind="constraint", title="项目要求：始终使用蓝色",
                     source_id=data["messages"][-1]["id"], quote="使用红色")
        fabricated = snapshot(self.db, "p")["nodes"][-1]
        self.assertEqual((fabricated["scope"], fabricated["status"]), ("unknown", "pending"))

    def test_legacy_database_migration_preserves_sources_and_limits_old_requirements(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executescript("""
                CREATE TABLE messages(id TEXT PRIMARY KEY,project TEXT,thread_id TEXT,item_id TEXT,turn_id TEXT,role TEXT,text TEXT);
                CREATE TABLE nodes(id TEXT PRIMARY KEY,project TEXT,kind TEXT,title TEXT,status TEXT,branch TEXT,source_id TEXT);
                CREATE TABLE events(seq INTEGER PRIMARY KEY,node_id TEXT,action TEXT,title TEXT,status TEXT,source_id TEXT,quote TEXT);
                CREATE TABLE edges(source TEXT,target TEXT,kind TEXT);
                CREATE TABLE updates(request_id TEXT PRIMARY KEY,node_id TEXT);
            """)
            for i, quote in enumerate(("要求：仅本轮使用英文", "项目要求：数据保存在本地", "要求：使用蓝色")):
                source, node = f"m{i}", f"n{i}"
                conn.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?)", (source, "p", "t", source, f"turn-{i}", "user", quote))
                conn.execute("INSERT INTO nodes VALUES(?,?,?,?,?,?,?)", (node, "p", "constraint", quote.split("：")[1], "active", "main", source))
                conn.execute("INSERT INTO events(node_id,action,title,status,source_id,quote) VALUES(?,?,?,?,?,?)",
                             (node, "create", quote.split("：")[1], "active", source, quote))
        data = snapshot(self.db, "p")
        self.assertEqual([(n["scope"], n["status"]) for n in data["nodes"]],
                         [("turn", "expired"), ("project", "active"), ("unknown", "pending")])
        self.assertEqual(len(data["messages"]), 3)
        self.assertEqual(snapshot(self.db, "p"), data)
        md = render_handoff(data, include_sources=True)
        self.assertIn("数据保存在本地", md)
        self.assertNotIn("仅本轮使用英文", md)
        self.assertNotIn("使用蓝色", md)


if __name__ == "__main__":
    unittest.main()
