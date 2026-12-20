"""Persistent Chinese character/word retrieval and bounded project recall."""

import json
import math
import re
from collections import Counter
from contextlib import closing

from .experiments import comparison_groups
from .scopes import applies
from .state import _connect, _id, snapshot


SCHEMA = """
CREATE TABLE IF NOT EXISTS search_chunks (
 id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES messages(id),
 start INTEGER NOT NULL, end INTEGER NOT NULL, text TEXT NOT NULL, length INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_by_source ON search_chunks(source_id);
CREATE TABLE IF NOT EXISTS search_terms (
 term TEXT NOT NULL, chunk_id TEXT NOT NULL REFERENCES search_chunks(id), count INTEGER NOT NULL,
 PRIMARY KEY(term,chunk_id)
);
CREATE TABLE IF NOT EXISTS search_indexed (source_id TEXT PRIMARY KEY REFERENCES messages(id));
"""


def terms(text):
    tokens = re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text.casefold())
    result = []
    for token in tokens:
        if re.fullmatch(r"[\u4e00-\u9fff]+", token) and len(token) > 1:
            result.extend(token[i:i + 2] for i in range(len(token) - 1))
        else:
            result.append(token)
    return Counter(result)


def _index(conn, project):
    missing = conn.execute(
        "SELECT id,text FROM messages WHERE project=? AND id NOT IN (SELECT source_id FROM search_indexed)", (project,)
    ).fetchall()
    for message in missing:
        text = message["text"]
        for start in range(0, len(text), 500):
            end = min(len(text), start + 650)
            part = text[start:end]
            frequencies = terms(part)
            chunk_id = _id("c_", message["id"], start)
            conn.execute("INSERT INTO search_chunks VALUES(?,?,?,?,?,?)", (chunk_id, message["id"], start, end, part, sum(frequencies.values())))
            conn.executemany("INSERT INTO search_terms VALUES(?,?,?)", ((word, chunk_id, count) for word, count in frequencies.items()))
            if end == len(text):
                break
        conn.execute("INSERT INTO search_indexed VALUES(?)", (message["id"],))


def search(db, project, query, *, limit=5, context_thread=None, context_turn=None, include_history=False):
    if not isinstance(query, str) or not query.strip() or len(query) > 1000:
        raise ValueError("检索问题应为1至1000字文本")
    if not 1 <= limit <= 30:
        raise ValueError("检索条数应为1至30")
    if context_turn and not context_thread:
        raise ValueError("轮次范围需同时指定会话")
    query_terms = terms(query)
    # These aliases target project concepts; original words still participate.
    for expression, alias in ((r"目的|初衷|主线|核心目标", "目标"),
                              (r"限制|条件|必须|禁止|要求", "约束"),
                              (r"实验|指标|结果|最佳|哪次|模型比较", "实验")):
        if re.search(expression, query):
            query_terms.update(terms(alias))
    view = snapshot(db, project)
    messages = {m["id"]: m for m in view["messages"]}
    with closing(_connect(db)) as conn:
        conn.executescript(SCHEMA)
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            _index(conn, project)
        total, average = conn.execute(
            "SELECT COUNT(*),COALESCE(AVG(c.length),1) FROM search_chunks c JOIN messages m ON m.id=c.source_id WHERE m.project=?", (project,)
        ).fetchone()
        scores, chunks = Counter(), {}
        for word, query_frequency in query_terms.items():
            rows = conn.execute(
                "SELECT c.*,t.count FROM search_terms t JOIN search_chunks c ON c.id=t.chunk_id "
                "JOIN messages m ON m.id=c.source_id WHERE t.term=? AND m.project=?", (word, project)
            ).fetchall()
            idf = math.log(1 + (total - len(rows) + .5) / (len(rows) + .5))
            for row in rows:
                count = row["count"]
                norm = 1.2 * (.25 + .75 * row["length"] / max(average, 1))
                scores[row["id"]] += idf * count * 2.2 / (count + norm) * min(query_frequency, 2)
                chunks[row["id"]] = row
    evidence, used_sources = [], set()
    for chunk_id, score in scores.most_common():
        chunk = chunks[chunk_id]
        if chunk["source_id"] not in messages:
            continue
        if chunk["source_id"] in used_sources:
            continue
        used_sources.add(chunk["source_id"])
        source = messages[chunk["source_id"]]
        evidence.append({"source_id": source["id"], "thread_id": source["thread_id"], "item_id": source["item_id"],
                         "role": source["role"], "start": chunk["start"], "end": chunk["end"], "text": chunk["text"],
                         "score": round(score, 4), "interpretation": "历史原文证据，适用状态需结合当前记录核对"})
        if len(evidence) == limit:
            break

    def brief(node):
        result = {k: v for k, v in node.items() if k != "history"}
        if node.get("history"):
            result["quote"] = node["history"][-1]["quote"]
        return result

    closed = {"withdrawn", "superseded", "expired"}
    effective = [n for n in view["nodes"] if n["status"] not in closed and applies(n, thread_id=context_thread, turn_id=context_turn)]
    records = view["nodes"] if include_history else effective
    scored = []
    for node in records:
        content = node["title"] + " " + json.dumps(node.get("details", {}), ensure_ascii=False)
        frequencies = terms(content)
        score = sum(min(frequencies[t], frequency) for t, frequency in query_terms.items())
        if score:
            scored.append((score, node))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return {"project": project, "query": query, "method": "BM25中文二元字符与英文词检索，无模型",
            "current_goals": [brief(n) for n in effective if n["kind"] == "goal" and n["status"] == "active"],
            "effective_constraints": [brief(n) for n in effective if n["kind"] == "constraint" and n["status"] == "active"],
            "matched_records": [brief(n) for _, n in scored[:limit]], "evidence": evidence,
            "experiment_comparisons": comparison_groups(effective)}


def recall(db, project, query, *, max_chars=6000, **options):
    """Build a bounded JSON context pack, with omitted counts made explicit."""
    if not 1200 <= max_chars <= 60000:
        raise ValueError("上下文包字符预算应为1200至60000")
    result = search(db, project, query, **options)
    for section in ("current_goals", "effective_constraints", "matched_records"):
        for node in result[section]:
            if "details" in node:
                node["details"] = {k: v for k, v in node["details"].items() if k != "field_sources"}
    result["omitted"] = {}
    result["budget_unit"] = "Unicode字符，包括JSON结构；token数量由使用方分词器计算"
    result["max_chars"] = max_chars

    def size():
        return len(json.dumps(result, ensure_ascii=False, separators=(",", ":")))

    for section in ("evidence", "matched_records", "experiment_comparisons", "effective_constraints", "current_goals"):
        rows = result[section]
        if isinstance(rows, dict):
            rows = rows["groups"]
            result[section]["incomplete"] = []
        while rows and size() > max_chars:
            rows.pop()
            result["omitted"][section] = result["omitted"].get(section, 0) + 1
        if size() <= max_chars:
            break
    if size() > max_chars:
        result = {"project": project[:100], "query": query[:200], "omitted": {"all": True},
                  "note": "预算不足，请增加字符预算或缩小问题范围"}
    return result
