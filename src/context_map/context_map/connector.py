"""Read one explicitly selected Codex chat through stdio or its local rollout."""

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


class SessionReadError(ValueError):
    """The selected conversation could not be read as a complete snapshot."""


class _RpcError(SessionReadError):
    def __init__(self, error):
        self.code = error.get("code")
        self.message = str(error.get("message", ""))
        # Server errors may contain chat text, arguments or account metadata.
        super().__init__(f"Codex 会话读取接口返回错误（{self.code}）。")


def _thread_uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise SessionReadError("请提供一个完整的 Codex 会话 UUID。") from exc


_REPLY = re.compile(
    r"^\s*<((?:send_)?user_message_question_reply)>(.*?)</\1>\s*",
    re.DOTALL | re.IGNORECASE,
)
_HOST_BLOCK = re.compile(
    r"^\s*<(environment_context|subagent_notification|permissions instructions|collaboration_mode|"
    r"external_codex_apps_open_page|app-context|system-reminder|turn_aborted|skill|user_instructions|INSTRUCTIONS)"
    r"(?:\s+[^<>]*?)?\s*>.*?</\1>\s*",
    re.DOTALL | re.IGNORECASE,
)
_AGENTS_HEADER = re.compile(
    r"^\s*# AGENTS\.md instructions for [^\n]+\n\s*<INSTRUCTIONS>.*?</INSTRUCTIONS>\s*",
    re.DOTALL | re.IGNORECASE,
)


def _visible_text(role, text):
    if not isinstance(text, str):
        return ""
    if role == "user":
        # Codex can prepend environment/skill blocks to an actual user request.
        # Strip only anchored, complete wrappers and retain the following request.
        while True:
            reply = _REPLY.match(text)
            if reply:
                # Keep the user's exact answer (and the accompanying question).
                # Empty form callbacks and orchestrator IDs add no project state.
                try:
                    answers = json.loads(reply.group(2))
                except ValueError:
                    return text
                if not isinstance(answers, list):
                    return text
                answered = []
                for row in answers:
                    if isinstance(row, dict) and isinstance(row.get("answer"), str) and row["answer"].strip():
                        question = row.get("question")
                        if isinstance(question, str) and question.strip():
                            answered.append(question)
                        answered.append(row["answer"])
                text = "\n".join(answered + [text[reply.end():]]).rstrip("\n")
                continue
            match = _AGENTS_HEADER.match(text) or _HOST_BLOCK.match(text)
            if not match:
                break
            text = text[match.end():]
    return text if text.strip() else ""


def _normalized(raw_messages):
    """Generate the same anchors when the same chat is read by either backend."""
    seen = Counter()
    result = []
    for role, text, turn_id, native_id in raw_messages:
        text = _visible_text(role, text)
        if not text:
            continue
        fingerprint = hashlib.sha256((role + "\0" + text).encode("utf-8")).hexdigest()
        seen[fingerprint] += 1
        row = {"id": f"{fingerprint[:24]}-{seen[fingerprint]}", "role": role, "text": text}
        if turn_id:
            row["turn_id"] = str(turn_id)
        if native_id:
            row["native_id"] = str(native_id)
        result.append(row)
    return result


def _text_parts(content, types):
    return "\n".join(
        part["text"] for part in content or []
        if isinstance(part, dict) and part.get("type") in types and isinstance(part.get("text"), str)
    )


def _from_turns(turns):
    if not isinstance(turns, list):
        raise SessionReadError("Codex 返回的会话轮次列表格式无效。")
    messages = []
    seen_items = set()
    for turn in turns:
        if not isinstance(turn, dict) or not isinstance(turn.get("items"), list):
            raise SessionReadError("Codex 返回的会话轮次缺少消息列表。")
        if turn.get("itemsView") in ("notLoaded", "summary"):
            raise SessionReadError("Codex 未返回完整会话条目，请检查 CLI 版本。")
        for item in turn["items"]:
            if not isinstance(item, dict):
                raise SessionReadError("Codex 返回的会话条目格式无效。")
            kind = item.get("type")
            if kind == "userMessage":
                role, text = "user", _text_parts(item.get("content"), {"text"})
            elif kind == "agentMessage":
                if item.get("phase") == "commentary":
                    continue
                role, text = "assistant", item.get("text")
            else:
                continue
            if isinstance(item.get("id"), str):
                identity = (turn.get("id"), role, item["id"])
                if identity in seen_items:
                    continue
                seen_items.add(identity)
            messages.append((role, text, turn.get("id"), item.get("id")))
    return _normalized(messages)


def _codex_binary():
    override = os.environ.get("CONTEXT_MAP_CODEX_BIN")
    if override:
        binary = shutil.which(override)
    else:
        binary = shutil.which("codex.exe" if os.name == "nt" else "codex") or shutil.which("codex")
    if not binary:
        raise SessionReadError("未能找到 Codex CLI。可用 CONTEXT_MAP_CODEX_BIN 指定程序位置。")
    return binary


@contextmanager
def _client():
    try:
        process = subprocess.Popen(
            [_codex_binary(), "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise SessionReadError("Codex App Server 启动失败。") from exc

    replies = queue.Queue()

    def read_stdout():
        try:
            for line in process.stdout:
                data = json.loads(line)
                if isinstance(data, dict) and ("result" in data or "error" in data):
                    replies.put(data)
        except (OSError, ValueError):
            pass
        finally:
            replies.put(None)

    reader = threading.Thread(target=read_stdout, daemon=True)
    reader.start()
    serial = 0

    def send(data):
        try:
            process.stdin.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
            process.stdin.flush()
        except OSError as exc:
            raise SessionReadError("Codex App Server 已断开连接。") from exc

    def call(method, params):
        nonlocal serial
        serial += 1
        send({"method": method, "id": serial, "params": params})
        deadline = time.monotonic() + 30
        while True:
            try:
                reply = replies.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty as exc:
                raise SessionReadError("等待 Codex App Server 读取会话超时。") from exc
            if reply is None:
                raise SessionReadError("Codex App Server 已退出，请检查它能否正常打开本机状态库。")
            if reply.get("id") == serial:
                if "error" in reply:
                    if not isinstance(reply["error"], dict):
                        raise SessionReadError("Codex 返回的错误响应格式无效。")
                    raise _RpcError(reply["error"])
                return reply["result"]

    try:
        call("initialize", {"clientInfo": {"name": "context_map", "version": "0.1.0"}})
        send({"method": "initialized"})
        yield call
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        reader.join(timeout=2)
        process.stdout.close()


def _read_server(thread_id):
    with _client() as call:
        cursor = None
        cursors = set()
        turns = []
        try:
            while True:
                params = {"threadId": thread_id, "limit": 12, "sortDirection": "asc", "itemsView": "full"}
                if cursor is not None:
                    params["cursor"] = cursor
                page = call("thread/turns/list", params)
                if not isinstance(page, dict) or not isinstance(page.get("data"), list):
                    raise SessionReadError("Codex 返回的会话分页结果缺少轮次列表。")
                turns.extend(page["data"])
                cursor = page.get("nextCursor")
                if cursor is None:
                    break
                if not isinstance(cursor, str) or not cursor:
                    raise SessionReadError("Codex 返回的会话分页位置无效。")
                if cursor in cursors:
                    raise SessionReadError("Codex 重复返回分页位置，无法确认会话已读完。")
                cursors.add(cursor)
        except _RpcError as exc:
            if exc.code != -32601 and "unsupported" not in exc.message.lower():
                raise
            # Older CLIs expose stored turns in a single response.
            reply = call("thread/read", {"threadId": thread_id, "includeTurns": True})
            if not isinstance(reply, dict) or not isinstance(reply.get("thread"), dict):
                raise SessionReadError("旧版 Codex 返回的会话记录格式无效。")
            turns = reply["thread"].get("turns")
    return _from_turns(turns)


def _local_path(thread_id):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    directory = home / "sessions"
    name = f"rollout-*-{thread_id}.jsonl"
    # A standard Codex UUIDv7 carries the creation date. Check adjacent days for
    # time zone differences before looking in other year/month/day folders.
    session_uuid = uuid.UUID(thread_id)
    if session_uuid.version == 7:
        try:
            stamp = datetime.fromtimestamp((session_uuid.int >> 80) / 1000, timezone.utc)
            for offset in (0, -1, 1):
                day = (stamp + timedelta(days=offset)).strftime("%Y/%m/%d")
                match = next((directory / day).glob(name), None)
                if match:
                    return match
        except (ValueError, OSError, OverflowError):
            pass  # A UUID supplied by another client may use a different epoch.
    for directory, pattern in ((home / "archived_sessions", name), (directory, "*/*/*/" + name)):
        match = next(directory.glob(pattern), None)
        if match:
            return match
    raise SessionReadError("未找到该 UUID 的本地会话日志，请核对会话 ID 和 CODEX_HOME。")


def read_rollout(path, expected_thread_id=None):
    """Read a selected UTF-8 Codex JSONL rollout and return (thread_id, messages)."""
    expected = _thread_uuid(expected_thread_id) if expected_thread_id is not None else None
    found = None
    history_start = None
    turn_id = None
    response_messages = []
    has_response_messages = False
    seen_assistant_ids = set()
    event_messages = []
    try:
        with Path(path).open("rb") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError as exc:
                    if not line.endswith(b"\n") and not stream.peek(1):
                        break  # live append in progress; only accept complete records
                    raise SessionReadError(f"会话日志第 {number} 行不是有效的 JSON。") from exc
                if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
                    raise SessionReadError(f"会话日志第 {number} 行缺少有效的 Codex 记录。")
                payload = record.get("payload", {})
                kind = record.get("type")
                if kind == "session_meta" and found is None:
                    found = _thread_uuid(payload.get("id"))
                    if expected and found != expected:
                        raise SessionReadError("日志中的会话 ID 与选定 ID 不一致。")
                    history_start = payload.get("subagent_history_start_ordinal")
                elif (
                    isinstance(history_start, int) and isinstance(record.get("ordinal"), int)
                    and record["ordinal"] < history_start
                ):
                    # Spawned agents carry an inherited prompt prefix which their
                    # own Codex chat history UI and App Server both omit.
                    continue
                elif kind == "turn_context":
                    turn_id = payload.get("turn_id")
                elif kind == "event_msg":
                    event = payload.get("type")
                    if event in {"task_started", "turn_started"}:
                        turn_id = payload.get("turn_id")
                    elif event == "item_completed":
                        # Codex presents async question cards as agent messages
                        # even when their raw response_item is a function call.
                        item = payload.get("item") or {}
                        if not isinstance(item, dict):
                            raise SessionReadError(f"会话日志第 {number} 行的已完成条目格式无效。")
                        if (
                            item.get("type") == "AgentMessage" and item.get("delivery") == "async"
                            and item.get("phase") != "commentary" and item.get("id") not in seen_assistant_ids
                        ):
                            text = _text_parts(item.get("content"), {"Text", "text", "output_text"})
                            row = ("assistant", text, payload.get("turn_id") or turn_id, item.get("id"))
                            if item.get("id"):
                                seen_assistant_ids.add(item["id"])
                            response_messages.append(row)
                            event_messages.append(row)
                    elif event in {"thread_rolled_back", "thread_reverted"}:
                        # Log-only replay cannot safely recreate every historical
                        # rollback/compaction form. Use the server's effective view.
                        raise SessionReadError("日志包含会话回滚，请通过 Codex App Server 同步其生效版本。")
                    elif event in {"user_message", "agent_message"}:
                        if event == "agent_message" and payload.get("phase") == "commentary":
                            continue
                        role = "user" if event == "user_message" else "assistant"
                        event_messages.append((role, payload.get("message"), turn_id, payload.get("id")))
                elif kind == "response_item" and payload.get("type") == "message":
                    role = payload.get("role")
                    if role in {"user", "assistant"}:
                        has_response_messages = True
                    if role == "assistant" and payload.get("phase") == "commentary":
                        continue
                    if role == "assistant" and payload.get("id") in seen_assistant_ids:
                        continue
                    if role in {"user", "assistant"}:
                        text = _text_parts(payload.get("content"), {"input_text", "output_text", "text"})
                        response_messages.append((role, text, turn_id, payload.get("id")))
                        if role == "assistant" and payload.get("id"):
                            seen_assistant_ids.add(payload["id"])
    except OSError as exc:
        raise SessionReadError("无法打开所选会话日志。") from exc
    if not found:
        raise SessionReadError("未发现 Codex 会话元数据，请检查是否为原始会话 JSONL。")
    # Legacy logs repeat the same message in both response_item and event_msg.
    # The canonical response representation preserves raw text.
    return found, _normalized(response_messages if has_response_messages else event_messages)


def read_thread_with_source(thread_id):
    """Return (messages, backend). Never selects a different/recent conversation."""
    thread_id = _thread_uuid(thread_id)
    try:
        return _read_server(thread_id), "app-server"
    except SessionReadError as server_error:
        try:
            path = _local_path(thread_id)
            _, messages = read_rollout(path, expected_thread_id=thread_id)
        except SessionReadError as local_error:
            raise SessionReadError(f"{server_error} {local_error}") from local_error
        return messages, "rollout"


def read_thread(thread_id):
    return read_thread_with_source(thread_id)[0]
