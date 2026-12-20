"""Evidence-backed experiment records and comparison of compatible results."""

import json
import math
import re
from contextlib import closing


FIELDS = {"model", "dataset", "dataset_version", "split", "protocol", "metrics", "config", "conclusion"}
METRICS = {"macro-f1": "macro_f1", "macro_f1": "macro_f1", "宏平均f1": "macro_f1",
           "f1": "f1", "accuracy": "accuracy", "准确率": "accuracy", "loss": "loss"}


def _metrics(values):
    if not isinstance(values, dict):
        raise ValueError("metrics 应为指标名称到数值的对象")
    result = {}
    for name, raw in values.items():
        metric = METRICS.get(str(name).casefold(), str(name))
        info = dict(raw) if isinstance(raw, dict) else {"value": raw}
        value = info.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("指标数值必须为有限数字")
        unit = info.get("unit", "scalar" if metric == "loss" else "ratio" if metric in {"macro_f1", "f1", "accuracy"} and 0 <= value <= 1 else "unknown")
        direction = info.get("direction", "min" if metric == "loss" else "max" if metric in {"macro_f1", "f1", "accuracy"} else "unknown")
        if unit == "percent":
            value, unit = value / 100, "ratio"
        if not isinstance(direction, str) or direction not in {"min", "max", "unknown"} or not isinstance(unit, str) or not unit:
            raise ValueError("指标需包含有效 unit 和 direction")
        if unit == "ratio" and metric in {"macro_f1", "f1", "accuracy"} and not 0 <= value <= 1:
            raise ValueError("比例指标需在0至1之间，百分数请提供 percent 单位")
        result[metric] = {"value": value, "unit": unit, "direction": direction}
    return result


def _validate(details):
    if not isinstance(details, dict) or details.keys() - FIELDS:
        raise ValueError("实验字段支持 model、dataset、dataset_version、split、protocol、metrics、config、conclusion")
    result = dict(details)
    for key in FIELDS - {"metrics", "config"}:
        if key in result and (not isinstance(result[key], str) or not result[key].strip()):
            raise ValueError(f"{key} 应为非空文本")
    if "metrics" in result:
        result["metrics"] = _metrics(result["metrics"])
    if "config" in result and not isinstance(result["config"], dict):
        raise ValueError("config 应为对象")
    try:
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise ValueError("实验内容需要是有效 JSON 数据") from exc
    if len(encoded) > 24000:
        raise ValueError("单个实验记录过长，请将原始日志保存在来源中")
    return result


def _upsert(conn, project, *, run_id, source_id, quote, details, branch="main", status=None):
    from .state import _id, _string, _source, _create, _record, _parent, _edge

    _string(run_id, "实验编号")
    _string(branch, "分支")
    if len(run_id) > 100:
        raise ValueError("实验编号最长100字")
    source = _source(conn, project, source_id)
    if not source or not isinstance(quote, str) or not quote.strip() or quote not in source["text"]:
        raise ValueError("实验引文必须逐字出现在当前项目的来源消息中")
    patch = _validate(details)
    if status is not None and (not isinstance(status, str) or status not in {"planned", "in_progress", "reported_done", "proposed", "withdrawn"}):
        raise ValueError("实验状态无效")
    if status == "withdrawn" and source["role"] != "user":
        raise ValueError("撤回实验需要用户消息作为依据")
    key = _id("u_", "experiment", project, run_id.casefold(), branch, source_id, quote,
              json.dumps(patch, ensure_ascii=False, sort_keys=True), status)
    prior = conn.execute("SELECT node_id FROM updates WHERE request_id=?", (key,)).fetchone()
    if prior:
        return prior["node_id"]
    node_id = _id("n_", "experiment", project, branch, run_id.casefold())
    old = conn.execute("SELECT * FROM nodes WHERE project=? AND id=?", (project, node_id)).fetchone()
    if old is None:
        matches = [row for row in conn.execute("SELECT * FROM nodes WHERE project=? AND branch=? AND kind='experiment'", (project, branch))
                   if json.loads(row["details"])["run_id"].casefold() == run_id.casefold()]
        if len(matches) > 1:
            raise ValueError("实验编号重复，请核对已有记录")
        if matches:
            old, node_id = matches[0], matches[0]["id"]
    values = json.loads(old["details"]) if old else {"run_id": run_id, "metrics": {}, "config": {}, "field_sources": {}}
    if old and old["status"] == "withdrawn":
        raise ValueError("此实验已撤回，请使用新编号保存新的运行")
    fields = values.setdefault("field_sources", {})

    def assign(field, value):
        prior_source = fields.get(field)
        if prior_source and _source(conn, project, prior_source)["message_order"] > source["message_order"]:
            raise ValueError("实验更新的证据早于该字段的当前版本，请核对来源")
        fields[field] = source_id
        if "." in field:
            group, name = field.split(".", 1)
            values.setdefault(group, {})[name] = value
        else:
            values[field] = value

    for field, value in patch.items():
        if field in {"metrics", "config"}:
            for name, item in value.items():
                assign(field + "." + name, item)
        else:
            assign(field, value)
    new_status = status or (old["status"] if old else "reported_done" if values["metrics"] else "planned")
    if not old:
        _create(conn, project, node_id, "experiment", "实验 " + run_id, new_status, branch, source_id)
        parent = _parent(conn, project, "experiment", branch, None)
        if parent:
            _edge(conn, parent, node_id, "experiment")
    conn.execute("UPDATE nodes SET details=? WHERE id=?", (json.dumps(values, ensure_ascii=False), node_id))
    action = "create" if old is None else "retract" if new_status == "withdrawn" else "update"
    _record(conn, node_id, action, "实验 " + values["run_id"], new_status, source_id, quote)
    conn.execute("INSERT INTO updates(request_id,node_id) VALUES(?,?)", (key, node_id))
    return node_id


def record_experiment(db, project, **operation):
    from .state import _connect, _string

    _string(project, "项目")
    with closing(_connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        return _upsert(conn, project, **operation)


_RUN = re.compile(r"^(?:更正|更新|撤回|取消)?实验(?:记录)?\s*[「“\[]?([A-Za-z0-9][A-Za-z0-9_.-]{0,99})[」”\]]?(?=\s|[，,:：]|已|正|更|结|完|计|尚|未|取|$)", re.I)
_FIELD = re.compile(r"(模型|数据集|数据版本|版本|划分|评测协议|协议|结论|model|dataset_version|dataset|split|protocol|conclusion)\s*[:=：]\s*([^，,；;\n]+)", re.I)
_MAP = {"模型": "model", "数据集": "dataset", "版本": "dataset_version", "数据版本": "dataset_version",
        "划分": "split", "评测协议": "protocol", "协议": "protocol", "结论": "conclusion"}
_METRIC = re.compile(r"(macro[-_]f1|宏平均F1|accuracy|准确率|(?<![A-Za-z])f1|loss)\s*[:=：]\s*(-?\d+(?:\.\d+)?)(%)?", re.I)
_CONFIG = re.compile(r"(seed|batch_size|learning_rate|lr|epoch|epochs)\s*[:=：]\s*([\w.+-]+)", re.I)


def extract_experiments(conn, project, source_id, role, text):
    from .state import _statements

    for quote, statement, branch in _statements(text):
        match = _RUN.match(statement)
        if not match:
            continue
        details = {_MAP.get(m[1], m[1].lower()): m[2].strip() for m in _FIELD.finditer(statement)}
        if "split" in details:
            details["split"] = {"验证集": "validation", "验证": "validation", "dev": "validation", "val": "validation",
                                "测试集": "test", "测试": "test", "训练集": "train"}.get(details["split"].lower(), details["split"].lower())
        metrics = {}
        for item in _METRIC.finditer(statement):
            value = float(item[2])
            name = METRICS[item[1].casefold()]
            metrics[name] = {"value": value, "unit": "percent" if item[3] else "scalar" if name == "loss" else "ratio" if 0 <= value <= 1 else "unknown"}
        if metrics:
            details["metrics"] = metrics
        config = {m[1].lower(): m[2] for m in _CONFIG.finditer(statement)}
        if config:
            details["config"] = config
        status = None
        if re.search(r"建议|可以考虑|预期|预计|计划", statement):
            status = "proposed" if re.search(r"建议|预期|预计", statement) else "planned"
            details.pop("metrics", None)
        elif re.search(r"尚未|还没|未完成", statement):
            status = "in_progress"
        elif statement.startswith(("撤回", "取消")) and role == "user":
            status = "withdrawn"
        elif re.search(r"已完成|已结束|跑完|结果|完成", statement) or metrics:
            status = "reported_done"
        elif re.search(r"正在|进行中|开始运行", statement):
            status = "in_progress"
        _upsert(conn, project, run_id=match[1], source_id=source_id, quote=quote,
                details=details, branch=branch, status=status)


def comparison_groups(nodes):
    """Return best reported run only within fully specified comparison groups."""
    groups, incomplete = {}, []
    for node in nodes:
        if node["kind"] != "experiment" or node["status"] != "reported_done":
            continue
        info = node.get("details", {})
        for metric, value in info.get("metrics", {}).items():
            dimensions = [node["branch"], info.get("dataset"), info.get("dataset_version"), info.get("split"),
                          info.get("protocol"), metric, value["unit"], value["direction"]]
            if not all(dimensions) or "unknown" in dimensions:
                incomplete.append({"node_id": node["id"], "run_id": info["run_id"], "metric": metric})
                continue
            key = tuple(dimensions)
            group = groups.setdefault(key, {"branch": dimensions[0], "dataset": dimensions[1], "dataset_version": dimensions[2],
                                           "split": dimensions[3], "protocol": dimensions[4], "metric": metric,
                                           "unit": value["unit"], "direction": value["direction"], "runs": []})
            group["runs"].append({"node_id": node["id"], "run_id": info["run_id"], "value": value["value"]})
    for group in groups.values():
        group["runs"].sort(key=lambda r: r["value"], reverse=group["direction"] == "max")
        best = group["runs"][0]["value"]
        group["best_run_ids"] = [r["run_id"] for r in group["runs"] if r["value"] == best]
    return {"groups": list(groups.values()), "incomplete": incomplete}
