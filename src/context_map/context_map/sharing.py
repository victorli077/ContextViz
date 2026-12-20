"""Share summaries and bounded, redacted node evidence without full chat logs."""

import re

from .scopes import applies


_PATTERNS = [
    (re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", re.S), "[私钥已隐藏]"),
    (re.compile(r"(?i)(?:\b(?:api[_ -]?key|access[_ -]?token|password|passwd|secret|token|authorization)\b|密码|口令|令牌|密钥)\s*[:=：]\s*(?:Bearer\s+)?(?:\"[^\"\r\n]+\"|'[^'\r\n]+'|[^\s，。；;,<>]+)"), "[敏感字段已隐藏]"),
    (re.compile(r"(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}|AKIA[A-Z0-9]{16})(?![A-Za-z0-9_])"), "[密钥已隐藏]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[邮箱已隐藏]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[证件号已隐藏]"),
    (re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)"), "[手机号已隐藏]"),
    (re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(?![0-9a-fA-F])"), "[标识已隐藏]"),
    (re.compile(r"(?:[A-Za-z]:[\\/]|/home/|/Users/)[^\s，。；;<>\"'`]+"), "[本机路径已隐藏]"),
]


def redact(text, literals=()):
    result = str(text)
    for value in sorted(set(literals), key=len, reverse=True):
        if value:
            result = result.replace(value, "[已隐藏]")
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def _share_details(value, literals):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "field_sources":
                continue
            secret = re.search(r"password|secret|api.?key|token|密码|密钥", key, re.I)
            result[redact(key, literals)] = "[敏感字段已隐藏]" if secret else _share_details(item, literals)
        return result
    if isinstance(value, list):
        return [_share_details(item, literals) for item in value]
    return redact(value, literals) if isinstance(value, str) else value


def share_view(snapshot, *, literals=(), include_evidence=True):
    """Export validated node quotes without expanding them into full messages."""
    visible = [n for n in snapshot["nodes"]
               if n["status"] not in {"withdrawn", "superseded", "expired"} and applies(n)]
    identifiers = {n["id"]: f"node-{i + 1}" for i, n in enumerate(visible)}
    originals = {m["id"]: m for m in snapshot["messages"]}
    order = {m["id"]: i for i, m in enumerate(snapshot["messages"])}
    selected = {}
    histories = {}
    for node in visible:
        history = []
        if include_evidence:
            for event in node.get("history", []):
                source = originals.get(event.get("source_id"))
                quote = event.get("quote", "")
                if (source and source["role"] in {"user", "assistant"} and quote.strip()
                        and quote in source["text"]):
                    history.append(event)
            # Keep the initial request and recent changes when a node has a long history.
            if len(history) > 6:
                history = [history[0], *history[-5:]]
        histories[node["id"]] = history
        for event in history:
            key = (event["source_id"], event["quote"])
            selected[key] = originals[event["source_id"]]
    keys = sorted(selected, key=lambda key: (order[key[0]], originals[key[0]]["text"].index(key[1])))
    references = {key: f"excerpt-{i + 1}" for i, key in enumerate(keys)}
    messages = []
    for key in keys:
        text = redact(key[1], literals)
        messages.append({"id": references[key], "role": selected[key]["role"],
                         "text": text[:400] + ("…" if len(text) > 400 else ""),
                         "excerpt": True, "truncated": len(text) > 400})
    nodes = []
    for node in visible:
        item = {"id": identifiers[node["id"]], "kind": node["kind"],
                "title": redact(node["title"], literals), "status": node["status"],
                "branch": redact(node["branch"], literals), "history": []}
        if node.get("details"):
            item["details"] = _share_details(node["details"], literals)
        for event in histories[node["id"]]:
            item["history"].append({"action": event["action"], "status": event["status"],
                                    "source_id": references[(event["source_id"], event["quote"])]})
            if event.get("details"):
                item["history"][-1]["details"] = _share_details(event["details"], literals)
        if item["history"]:
            item["source_id"] = item["history"][-1]["source_id"]
        if node["kind"] == "constraint":
            item["scope"] = "project"
        nodes.append(item)
    edges = [{"source": identifiers[e["source"]], "target": identifiers[e["target"]], "kind": e["kind"]}
             for e in snapshot["edges"] if e["source"] in identifiers and e["target"] in identifiers]
    return {"project": redact(snapshot["project"], literals), "nodes": nodes, "edges": edges,
            "messages": messages, "visibility": "share", "evidence_mode": "linked" if include_evidence else "none",
            "imported_messages": len(snapshot["messages"])}
