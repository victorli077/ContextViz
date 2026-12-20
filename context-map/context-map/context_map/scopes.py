"""Constraint lifetimes, inferred conservatively from the actual requirement."""

import re


SCOPES = {"project": "项目长期", "thread": "当前会话", "turn": "当前轮次", "unknown": "待确认"}


def infer_scope(text, *, default="unknown"):
    replacement = re.search(r"(?:改为|改成|换成|替换为|修改为)\s*(.+)", text, re.S)
    if replacement:
        text = replacement[1]
    # A narrower explicit limit takes precedence over a project-wide prefix.
    if re.search(r"本轮|当前轮次|这(?:一)?轮|(?:本次|这次|此次)(?:回答|回复|演示|展示|测试|运行)|仅(?:本次|这次)", text):
        return "turn"
    if re.search(r"(?:当前|本次|这次|本|这个)(?:会话|对话|聊天)|本聊天", text):
        return "thread"
    if re.search(r"今天|明天|本周|这周|本月|这次|本次|期间|直到", text):
        return "unknown"
    if re.search(r"项目(?:长期)?(?:要求|约束|限制)|长期(?:要求|约束|限制)|整个项目|项目全程|本项目|长期有效|长期适用|以后都|今后都|所有(?:会话|对话|聊天)|跨(?:会话|对话)", text):
        return "project"
    return default


def applies(node, *, thread_id=None, turn_id=None):
    """Only confirmed project constraints carry into an unspecified/new chat."""
    if node["kind"] != "constraint":
        return True
    if node["status"] != "active":
        return False
    scope = node.get("scope", "unknown")
    if scope == "project":
        return True
    if scope == "thread":
        return bool(thread_id and node.get("scope_thread_id") == thread_id)
    if scope == "turn":
        return bool(thread_id and turn_id and node.get("scope_thread_id") == thread_id
                    and node.get("scope_turn_id") == turn_id)
    return False
