"""Local, evidence-backed project state. No model or external service is used."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .scopes import SCOPES, infer_scope


_STATUS = {
    "goal": {"active", "withdrawn", "superseded"},
    "constraint": {"active", "pending", "expired", "withdrawn", "superseded"},
    "task": {"planned", "in_progress", "reported_done", "withdrawn", "superseded"},
    "option": {"proposed", "adopted", "withdrawn", "superseded"},
    "experiment": {"planned", "in_progress", "reported_done", "proposed", "withdrawn", "superseded"},
}
_DEFAULT = {"goal": "active", "constraint": "active", "task": "planned", "option": "proposed", "experiment": "planned"}
_CLOSED = {"withdrawn", "superseded", "expired"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY, project TEXT NOT NULL, thread_id TEXT NOT NULL,
    item_id TEXT NOT NULL, turn_id TEXT, role TEXT NOT NULL, text TEXT NOT NULL,
    UNIQUE (project, thread_id, item_id)
);
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY, project TEXT NOT NULL, kind TEXT NOT NULL,
    title TEXT NOT NULL, status TEXT NOT NULL, branch TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES messages(id),
    scope TEXT, scope_thread_id TEXT, scope_turn_id TEXT
);
CREATE INDEX IF NOT EXISTS nodes_by_branch ON nodes(project, branch, kind);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, node_id TEXT NOT NULL REFERENCES nodes(id),
    action TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES messages(id), quote TEXT NOT NULL,
    scope TEXT, scope_thread_id TEXT, scope_turn_id TEXT
);
CREATE INDEX IF NOT EXISTS events_by_node ON events(node_id, seq);
CREATE TABLE IF NOT EXISTS edges (
    source TEXT NOT NULL REFERENCES nodes(id), target TEXT NOT NULL REFERENCES nodes(id),
    kind TEXT NOT NULL, PRIMARY KEY(source, target, kind)
);
CREATE TABLE IF NOT EXISTS updates (
    request_id TEXT PRIMARY KEY, node_id TEXT NOT NULL REFERENCES nodes(id)
);
"""


def _connect(db):
    if isinstance(db, str) and re.fullmatch(r"file:cv_[a-f0-9]{32}\?mode=memory&cache=shared", db):
        conn = sqlite3.connect(db, uri=True, timeout=15)
    else:
        path = Path(db)
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(_SCHEMA)
        _migrate_scopes(conn)
    except Exception:
        conn.close()
        raise
    return conn


def _source(conn, project, source_id):
    return conn.execute("SELECT rowid AS message_order,* FROM messages WHERE id=? AND project=?",
                        (source_id, project)).fetchone()


def _turn_key(conn, source):
    if source["turn_id"]:
        return source["turn_id"]
    user = conn.execute(
        "SELECT id FROM messages WHERE project=? AND thread_id=? AND role='user' AND rowid<=? ORDER BY rowid DESC LIMIT 1",
        (source["project"], source["thread_id"], source["message_order"]),
    ).fetchone()
    return user["id"] if user else source["id"]


def _constraint_scope(conn, source, text, scope=None):
    selected = infer_scope(text) if scope is None else scope
    if not isinstance(selected, str) or selected not in SCOPES:
        raise ValueError("scope 必须为 project、thread、turn 或 unknown")
    if scope is not None and source["role"] != "user":
        raise ValueError("确认要求的作用范围需要用户消息作为依据")
    if source["role"] != "user":
        selected = "unknown"
    return {"scope": selected,
            "scope_thread_id": source["thread_id"] if selected in {"thread", "turn"} else None,
            "scope_turn_id": _turn_key(conn, source) if selected == "turn" else None}


def _set_scope(conn, node_id, fields):
    conn.execute("UPDATE nodes SET scope=?,scope_thread_id=?,scope_turn_id=? WHERE id=?",
                 (fields["scope"], fields["scope_thread_id"], fields["scope_turn_id"], node_id))


def _migrate_scopes(conn):
    """Upgrade existing archives without replaying or deleting their evidence."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for table in ("nodes", "events"):
            columns = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for column in ("scope", "scope_thread_id", "scope_turn_id", "details"):
                if column not in columns:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
        legacy = conn.execute("SELECT * FROM nodes WHERE kind='constraint' AND scope IS NULL").fetchall()
        for node in legacy:
            first = conn.execute("SELECT * FROM events WHERE node_id=? ORDER BY seq LIMIT 1", (node["id"],)).fetchone()
            source = _source(conn, node["project"], first["source_id"] if first else node["source_id"])
            text = (first["quote"] if first else "") + "\n" + node["title"]
            fields = _constraint_scope(conn, source, text)
            _set_scope(conn, node["id"], fields)
            conn.execute("UPDATE events SET scope=?,scope_thread_id=?,scope_turn_id=? WHERE node_id=?",
                         (*fields.values(), node["id"]))
            if fields["scope"] == "unknown" and node["status"] == "active":
                conn.execute("UPDATE nodes SET status='pending' WHERE id=?", (node["id"],))
        # Imported archives may already contain a later turn; migration must expire them too.
        for row in conn.execute("SELECT DISTINCT project,scope_thread_id FROM nodes WHERE scope='turn' AND status='active'").fetchall():
            latest = conn.execute("SELECT id FROM messages WHERE project=? AND thread_id=? AND role='user' ORDER BY rowid DESC LIMIT 1",
                                  (row["project"], row["scope_thread_id"])).fetchone()
            if latest:
                _expire_turn_constraints(conn, row["project"], _source(conn, row["project"], latest["id"]))


def _expire_turn_constraints(conn, project, source):
    if source["role"] != "user":
        return
    rows = conn.execute(
        "SELECT * FROM nodes WHERE project=? AND kind='constraint' AND status='active' AND scope='turn' AND scope_thread_id=? AND scope_turn_id<>?",
        (project, source["thread_id"], _turn_key(conn, source)),
    ).fetchall()
    for node in rows:
        _record(conn, node["id"], "expire", node["title"], "expired", source["id"], "")


def _id(prefix, *parts):
    encoded = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return prefix + hashlib.sha256(encoded).hexdigest()[:32]


def _string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} 必须是非空文本")
    return value


def _node(conn, project, node_id):
    row = conn.execute("SELECT * FROM nodes WHERE project=? AND id=?", (project, node_id)).fetchone()
    if row is None:
        raise ValueError("节点不存在于当前项目：" + str(node_id))
    return row


def _record(conn, node_id, action, title, status, source_id, quote):
    conn.execute(
        "INSERT INTO events(node_id,action,title,status,source_id,quote,scope,scope_thread_id,scope_turn_id,details) "
        "SELECT ?,?,?,?,?,?,scope,scope_thread_id,scope_turn_id,details FROM nodes WHERE id=?",
        (node_id, action, title, status, source_id, quote, node_id),
    )
    conn.execute("UPDATE nodes SET title=?,status=?,source_id=? WHERE id=?", (title, status, source_id, node_id))


def _create(conn, project, node_id, kind, title, status, branch, source_id):
    conn.execute(
        "INSERT INTO nodes(id,project,kind,title,status,branch,source_id) VALUES(?,?,?,?,?,?,?)",
        (node_id, project, kind, title, status, branch, source_id),
    )


def _parent(conn, project, kind, branch, parent_id):
    if parent_id:
        parent = _node(conn, project, parent_id)
        if parent["kind"] != "goal" or parent["status"] != "active" or kind not in {"task", "option", "experiment"}:
            raise ValueError("只有生效的目标可以关联子任务或候选方案")
        return parent_id
    if kind not in {"task", "option", "experiment"}:
        return None
    goals = conn.execute(
        "SELECT id FROM nodes WHERE project=? AND branch=? AND kind='goal' AND status='active' LIMIT 2",
        (project, branch),
    ).fetchall()
    return goals[0]["id"] if len(goals) == 1 else None


def _edge(conn, source, target, kind):
    conn.execute("INSERT OR IGNORE INTO edges(source,target,kind) VALUES(?,?,?)", (source, target, kind))


def _apply(conn, project, *, action, source_id, quote, title=None, kind=None,
           node_id=None, branch=None, status=None, parent_id=None, scope=None):
    if kind == "experiment" or (node_id and _node(conn, project, node_id)["kind"] == "experiment"):
        raise ValueError("实验请通过 experiment 命令更新，以保留配置和指标版本")
    if action not in {"create", "update", "replace", "retract", "adopt"}:
        raise ValueError("未知操作：" + str(action))
    _string(quote, "原文摘录")
    source = _source(conn, project, source_id)
    if source is None or quote not in source["text"]:
        raise ValueError("原文摘录必须逐字出现在当前项目指定的消息中")
    if scope is not None:
        explicit = infer_scope(quote)
        if explicit != "unknown" and scope != explicit:
            raise ValueError("指定 scope 与引文中明确的作用范围不符")
        if scope == "project" and explicit != "project":
            raise ValueError("项目长期范围需要用户明确确认长期适用的引文")
    parts = (project, action, source_id, quote, title, kind, node_id, branch, status, parent_id)
    key = _id("u_", *parts, *([scope] if scope is not None else []))
    prior = conn.execute("SELECT node_id FROM updates WHERE request_id=?", (key,)).fetchone()
    if prior:
        return prior["node_id"]

    if action == "create":
        if node_id or kind not in _STATUS:
            raise ValueError("创建时需提供有效 kind，节点编号由系统生成")
        title = _string(title, "标题").strip()
        branch = _string(branch if branch is not None else "main", "分支").strip()
        if scope is not None and kind != "constraint":
            raise ValueError("只有约束节点可以设置 scope")
        fields = _constraint_scope(conn, source, quote, scope) if kind == "constraint" else None
        if fields and fields["scope"] == "unknown" and status not in (None, "pending"):
            raise ValueError("范围待确认的要求只能使用 pending 状态")
        status = status or ("pending" if fields and fields["scope"] == "unknown" else _DEFAULT[kind])
        if status not in _STATUS[kind] - _CLOSED:
            raise ValueError("无效初始状态：" + str(status))
        if status == "adopted" and source["role"] != "user":
            raise ValueError("采纳方案需要用户消息作为依据")
        parent = _parent(conn, project, kind, branch, parent_id)
        result = _id("n_", key)
        _create(conn, project, result, kind, title, status, branch, source_id)
        if fields:
            _set_scope(conn, result, fields)
        _record(conn, result, action, title, status, source_id, quote)
        if fields:
            latest = conn.execute("SELECT id FROM messages WHERE project=? AND thread_id=? AND role='user' ORDER BY rowid DESC LIMIT 1",
                                  (project, source["thread_id"])).fetchone()
            if latest:
                _expire_turn_constraints(conn, project, _source(conn, project, latest["id"]))
        if parent:
            _edge(conn, parent, result, "subtask" if kind == "task" else "alternative")
    else:
        old = _node(conn, project, node_id)
        if scope is not None and (old["kind"] != "constraint" or action not in {"update", "replace"}):
            raise ValueError("scope 仅用于创建、修订或替换约束")
        if (kind is not None and kind != old["kind"]) or (branch is not None and branch != old["branch"]):
            raise ValueError("本次更新的节点类型或分支与原节点不符")
        if parent_id:
            raise ValueError("parent_id 仅在创建节点时使用")
        renewing = old["status"] == "expired" and scope is not None and action in {"update", "replace"}
        if old["status"] in _CLOSED and not renewing:
            raise ValueError("节点已撤回或被替换，请更新最新节点或创建新节点")
        result = node_id
        if action == "replace":
            title = _string(title, "替代后的标题").strip()
            fields = None
            if old["kind"] == "constraint":
                selected = scope
                if selected is None:
                    selected = infer_scope(quote, default=old["scope"])
                fields = _constraint_scope(conn, source, quote, selected)
            new_status = status or ("pending" if fields and fields["scope"] == "unknown" else _DEFAULT[old["kind"]])
            if fields and fields["scope"] == "unknown" and new_status != "pending":
                raise ValueError("范围待确认的要求只能使用 pending 状态")
            if new_status not in _STATUS[old["kind"]] - _CLOSED:
                raise ValueError("替换后的状态无效")
            if new_status == "adopted" and source["role"] != "user":
                raise ValueError("采纳方案需要用户消息作为依据")
            result = _id("n_", key)
            _create(conn, project, result, old["kind"], title, new_status, old["branch"], source_id)
            if fields:
                _set_scope(conn, result, fields)
            _record(conn, result, action, title, new_status, source_id, quote)
            _record(conn, node_id, action, old["title"], "superseded", source_id, quote)
            if old["kind"] in {"task", "option"}:
                for edge in conn.execute("SELECT source,kind FROM edges WHERE target=? AND kind IN ('subtask','alternative')", (node_id,)):
                    _edge(conn, edge["source"], result, edge["kind"])
            _edge(conn, result, node_id, "replaces")
        elif action == "retract":
            _record(conn, node_id, action, old["title"], "withdrawn", source_id, quote)
        elif action == "adopt":
            if old["kind"] != "option" or source["role"] != "user":
                raise ValueError("采纳操作需要候选方案和用户消息作为依据")
            _record(conn, node_id, action, old["title"], "adopted", source_id, quote)
        else:
            title = _string(title if title is not None else old["title"], "标题").strip()
            status = status or old["status"]
            if old["kind"] == "constraint":
                hint = infer_scope(quote, default=None)
                changing_scope = scope is not None or hint is not None
                fields = (_constraint_scope(conn, source, quote, scope) if changing_scope
                          else {key: old[key] for key in ("scope", "scope_thread_id", "scope_turn_id")})
                if changing_scope:
                    status = "pending" if fields["scope"] == "unknown" else ("active" if status in {"pending", "expired"} else status)
                if fields["scope"] == "unknown" and status != "pending":
                    raise ValueError("范围待确认的要求只能使用 pending 状态")
                _set_scope(conn, node_id, fields)
            if status not in _STATUS[old["kind"]] - _CLOSED:
                raise ValueError("无效更新状态，请通过撤回或替换操作关闭节点")
            if old["kind"] == "option" and status == "adopted" and old["status"] != "adopted":
                raise ValueError("请通过采纳操作确认方案")
            _record(conn, node_id, action, title, status, source_id, quote)
        if old["kind"] == "constraint":
            latest = conn.execute("SELECT id FROM messages WHERE project=? AND thread_id=? AND role='user' ORDER BY rowid DESC LIMIT 1",
                                  (project, source["thread_id"])).fetchone()
            if latest:
                _expire_turn_constraints(conn, project, _source(conn, project, latest["id"]))
    conn.execute("INSERT INTO updates(request_id,node_id) VALUES(?,?)", (key, result))
    return result


def apply_update(db, project, *, action, source_id, quote, title=None, kind=None,
                 node_id=None, branch=None, status=None, parent_id=None, scope=None):
    """Submit one repeatable, source-checked operation. replace returns the new ID."""
    _string(project, "项目")
    with closing(_connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        return _apply(conn, project, action=action, source_id=source_id, quote=quote,
                      title=title, kind=kind, node_id=node_id, branch=branch,
                      status=status, parent_id=parent_id, scope=scope)


def _clean_title(text):
    return text.strip(' \t：:，,。！？；;“”「」『』"＊*')


def _normalized(text):
    return re.sub(r"\s+", "", _clean_title(text)).casefold()


def _lookup(conn, project, branch, title, kind=None, scope_fields=None):
    rows = conn.execute(
        "SELECT * FROM nodes WHERE project=? AND branch=? AND status NOT IN ('withdrawn','superseded','expired')",
        (project, branch),
    )
    matches = [r for r in rows if (kind is None or r["kind"] == kind) and _normalized(r["title"]) == _normalized(title)
               and (scope_fields is None or all(r[key] == value for key, value in scope_fields.items()))]
    return matches[0] if len(matches) == 1 else None


_BRANCH = re.compile(r"^(?:在)?分支\s*[「“\[【]([^」”\]】]+)[」”\]】](?:中)?\s*[:：，,]\s*")
_KINDS = {"任务": "task", "方案": "option", "目标": "goal", "约束": "constraint", "要求": "constraint", "限制": "constraint"}
_REPLACE = re.compile(r"^(?:把|将)?(目标|任务|约束|要求|限制|方案)\s*[:：]?\s*(.+?)\s*(?:改为|改成|换成|替换为|修改为)\s*(.+)$")
_RETRACT = re.compile(r"^(?:请)?(?:撤回|撤销|取消|移除|删除)\s*(目标|任务|约束|要求|限制|方案)?\s*[:：]?\s*(.+)$")
_ADOPT = re.compile(r"^(?:我们)?(?:决定|最终|就)?(?:采纳|采用|选用|选择)\s*(?:方案)?\s*[:：]?\s*(.+)$")
_PROPOSE = re.compile(
    r"^(?:(?:我|我们)?(?:建议|可以考虑)(?:考虑)?(?:采用(?:方案)?|使用|尝试|选择|方案)|"
    r"(?:备选方案|候选方案|备选项|选项)\s*(?:是|为|[:：]))\s*[:：]?\s*(.+)$"
)
_GOAL = re.compile(
    r"^(?:(?:(?:我|我们)(?:先)?(?:想|希望)?(?:和你|跟你)?(?:讨论|明确|确认)(?:一下)?\s*)?"
    r"(?:(?:我们|我)的|本次|本|这个|这次的?)?(?:项目|课题|任务|系统)?的?(?:长期|主要|总体|当前|阶段)?"
    r"目标)(?:是|为|[:：])\s*(.+)$"
)
_REQUEST_GOAL = re.compile(r"^(?:我们|我)(?:想|希望|打算|准备)(?:要)?做(一(?:个|款|套).+)$")
_CONSTRAINT = re.compile(r"^(?:(?:项目|长期|本地|当前|硬性|新增|本轮|本次回答|本次会话|本会话|当前会话|本次对话|当前对话)?(?:要求|约束|限制)(?:是|为|[:：])|必须|务必)\s*(.+)$")
_SCOPE = re.compile(r"^((?:先|首先|首版|首期|只|仅)?(?:以|用)\s*.+?\s*(?:为|作为)(?:首个|主要|唯一)?(?:接入对象|接入平台|目标平台|数据源|后端|前端|运行环境|入口|基础|输出格式))$")
_TASK = re.compile(r"^(?:(?:下一步|下个任务|下一项|待办(?:事项)?|任务)(?:是|为|[:：])?\s*|(?:请先|帮我|请帮我)\s*)(.+)$")
_STAGE = re.compile(r"^(?:那就|我们决定|决定|那我们就)(先(?:做|实现|上线|交付|支持|完成|搭建|开发|验证).+)$")
_PROGRESS = [
    ("reported_done", re.compile(r"^(?:我(?:们)?|目前)?(?:已经完成(?:了)?|已完成(?:了)?|完成了|完成[:：])\s*(.+)$")),
    ("reported_done", re.compile(r"^(?:任务[:：]?\s*)?(.+?)\s*(?:已经|已)完成(?:了)?$")),
    ("in_progress", re.compile(r"^(?:我(?:们)?|目前)?(?:正在做|正在进行|正在|开始做|开始处理)\s*[:：]?\s*(.+)$")),
    ("in_progress", re.compile(r"^(?:任务[:：]?\s*)?(.+?)\s*(?:进行中|已开始)$")),
]


def _statements(text):
    """Only unquoted, non-code prose is eligible; preserve literal evidence."""
    fence = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[:3]
            if fence is None or fence == marker:
                fence = marker if fence is None else None
            continue
        if fence or stripped.startswith((">", "|")):
            continue
        branch = "main"
        branch_start = None
        # Split a new request or follow-up question without breaking commas inside its object.
        sections = re.finditer(r".+?(?=[。！？；;]|[，,]\s*(?:请帮我|帮我|请先|先以|首先以|对吗|你认为|你觉得|有什么|能否|是否)|$)", stripped)
        for match in sections:
            raw = match[0].lstrip("。！？；;，, ").rstrip()
            if not raw:
                continue
            ending = stripped[match.end():match.end() + 1]
            question = re.search(r"(?:\s+|[，,])(?=对吗|对不对|你认为|你觉得|有什么|能否|是否)", raw)
            if question:
                raw = raw[:question.start()].rstrip()
            elif ending == "？" or raw.endswith("?"):
                continue
            quote = raw.strip()
            if not quote or len(quote) > 400:
                continue
            statement = re.sub(r"^(?:[-*•]\s+|\d+[.)、]\s*)", "", quote).strip()
            marker = _BRANCH.match(statement)
            if marker:
                branch = marker[1].strip()
                branch_start = match.start()
                statement = statement[marker.end():].strip()
            if statement and not re.search(r"(?:吗|是否|能否|可不可以|要不要|如果|假设|例如|比如|暂定|暂且|也许|或许|可能)|[?？]", statement):
                if branch_start is not None:
                    # Include the branch marker in the evidence for subsequent statements.
                    quote = stripped[branch_start:match.end()].strip()
                if branch:
                    yield quote, statement, branch


def _extract(conn, project, role, text, source_id):
    for quote, statement, branch in _statements(text):
        def find(title, kind=None):
            return _lookup(conn, project, branch, title, kind)

        def submit(action, **fields):
            return _apply(conn, project, action=action, branch=branch, source_id=source_id, quote=quote, **fields)

        def add(kind, title, status=None):
            title = _clean_title(title)
            fields = _constraint_scope(conn, _source(conn, project, source_id), quote) if kind == "constraint" else None
            if title and not _lookup(conn, project, branch, title, kind, fields):
                return submit("create", kind=kind, title=title, status=status)
            return None

        if role == "user":
            change = _REPLACE.match(statement)
            if change:
                old = find(change[2], _KINDS[change[1]])
                new_title = _clean_title(change[3])
                if old and new_title:
                    submit("replace", node_id=old["id"], title=new_title)
                continue
            cancel = _RETRACT.match(statement)
            if cancel:
                old = find(cancel[2], _KINDS.get(cancel[1]))
                if old:
                    submit("retract", node_id=old["id"])
                continue
            select = _ADOPT.match(statement)
            if select:
                title = _clean_title(select[1])
                if title and not re.match(r"^(?:这个|那个|这几个|这些|其中|下列|如下|以下|上述|哪个|哪种|哪些|合适的|一个合适)", title):
                    old = find(title, "option")
                    if old and old["status"] != "adopted":
                        submit("adopt", node_id=old["id"])
                    elif old is None:
                        add("option", title, "adopted")
                continue

        proposal = _PROPOSE.match(statement)
        if proposal:
            title = _clean_title(proposal[1])
            if title and not re.match(r"^(?:的|有[:：]?|如下|以下|这(?:个|些|几个)|哪|一个合适|[ABC一二三][:：]?$)", title):
                add("option", title)
            continue
        for status, pattern in _PROGRESS:
            progress = pattern.match(statement)
            if progress:
                title = _clean_title(progress[1])
                if title and not title.endswith(("还没", "尚未", "未", "没有")):
                    old = find(title, "task")
                    if old and old["status"] != status:
                        submit("update", node_id=old["id"], status=status)
                    elif old is None and (role == "user" or (status == "reported_done" and statement.startswith("任务"))):
                        add("task", title, status)
                break
        else:
            if role != "user":
                continue
            for kind, pattern in (("goal", _GOAL), ("constraint", _CONSTRAINT), ("constraint", _SCOPE),
                                  ("task", _STAGE), ("task", _TASK)):
                match = pattern.match(statement)
                if match:
                    add(kind, match[1])
                    break
            else:
                match = _REQUEST_GOAL.match(statement)
                if match:
                    add("goal", "做" + match[1])


def sync(db, project, thread_id, messages):
    """Append from a full, chronological thread snapshot. Reject rewrites atomically."""
    from .experiments import extract_experiments

    _string(project, "项目")
    _string(thread_id, "会话")
    added = 0
    with closing(_connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        before = conn.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
        previous = [row["item_id"] for row in conn.execute(
            "SELECT item_id FROM messages WHERE project=? AND thread_id=? ORDER BY rowid", (project, thread_id),
        )]
        changed = "会话的已记录消息缺失、顺序改变或被改写。请提供完整快照，或在独立项目中重新导入；现有状态已保留。"
        seen = set()
        for position, message in enumerate(messages):
            if not isinstance(message, dict):
                raise ValueError("消息必须为对象")
            item_id = _string(message.get("id"), "消息 id")
            if item_id in seen:
                raise ValueError(f"输入快照中消息 {item_id} 重复")
            seen.add(item_id)
            if position < len(previous) and previous[position] != item_id:
                raise ValueError(changed)
            role = message.get("role")
            if role not in {"user", "assistant"}:
                raise ValueError("仅支持 user / assistant 消息")
            text = _string(message.get("text"), "消息正文")
            source_id = _id("m_", project, thread_id, item_id)
            old = conn.execute("SELECT role,text FROM messages WHERE id=?", (source_id,)).fetchone()
            if old:
                if old["role"] != role or old["text"] != text:
                    raise ValueError(f"会话内消息 {item_id} 的内容发生冲突。{changed}")
                continue
            conn.execute("INSERT INTO messages(id,project,thread_id,item_id,turn_id,role,text) VALUES(?,?,?,?,?,?,?)",
                         (source_id, project, thread_id, item_id, message.get("turn_id"), role, text))
            _expire_turn_constraints(conn, project, _source(conn, project, source_id))
            _extract(conn, project, role, text, source_id)
            extract_experiments(conn, project, source_id, role, text)
            added += 1
        if len(seen) < len(previous):
            raise ValueError(changed)
        events = conn.execute("SELECT COUNT(*) FROM events WHERE seq>?", (before,)).fetchone()[0]
        return {"added_messages": added, "added_events": events}


def snapshot(db, project):
    """Consistent project view, including full evidence and chronological node history."""
    _string(project, "项目")
    with closing(_connect(db)) as conn, conn:
        conn.execute("BEGIN")
        nodes = {r["id"]: {**dict(r), "history": []} for r in conn.execute(
            "SELECT id,kind,title,status,branch,source_id,scope,scope_thread_id,scope_turn_id,details FROM nodes WHERE project=? ORDER BY rowid", (project,)
        )}
        for node in nodes.values():
            details = node.pop("details")
            if details:
                node["details"] = json.loads(details)
        for row in conn.execute(
            "SELECT e.node_id,e.action,e.title,e.status,e.source_id,e.quote,e.scope,e.scope_thread_id,e.scope_turn_id,e.details FROM events e "
            "JOIN nodes n ON e.node_id=n.id WHERE n.project=? ORDER BY e.seq", (project,)
        ):
            info = dict(row)
            details = info.pop("details")
            if details:
                info["details"] = json.loads(details)
            nodes[info.pop("node_id")]["history"].append(info)
        edges = [dict(r) for r in conn.execute(
            "SELECT e.source,e.target,e.kind FROM edges e JOIN nodes n ON n.id=e.source WHERE n.project=? ORDER BY e.rowid", (project,)
        )]
        messages = [dict(r) for r in conn.execute(
            "SELECT id,thread_id,item_id,turn_id,role,text FROM messages WHERE project=? ORDER BY rowid", (project,)
        )]
        return {"project": project, "nodes": list(nodes.values()), "edges": edges, "messages": messages}
