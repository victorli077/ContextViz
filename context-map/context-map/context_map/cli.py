"""Local entry points used by both PowerShell and the repository Codex skill."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from .connector import read_rollout, read_thread_with_source
from .render import render_handoff, render_map
from .state import apply_update, snapshot, sync
from .experiments import record_experiment
from .retrieval import search, recall


def project_dir(root, project):
    label = re.sub(r"[^\w-]+", "-", project).strip("-")[:28] or "project"
    digest = hashlib.sha256(project.encode("utf-8")).hexdigest()[:10]
    return root.resolve() / f"{label}-{digest}"


def load_json(path):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as temp:
            tmp = Path(temp.name)
            temp.write(text)
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def export(data, destination, *, include_sources=False, redact_literals=(), context_thread=None, context_turn=None,
           summary_only=False):
    output = destination.resolve()
    map_name = "map.private.html" if include_sources else "map.html"
    handoff_name = "handoff.private.md" if include_sources else "handoff.md"
    files = {map_name: render_map(data, include_sources=include_sources, redact_literals=redact_literals,
                                handoff_name=handoff_name, summary_only=summary_only),
             handoff_name: render_handoff(data, include_sources=include_sources, redact_literals=redact_literals,
                                         context_thread=context_thread, context_turn=context_turn, map_name=map_name)}
    for name, content in files.items():
        write_text(output / name, content)
    return {"map": str(output / map_name), "handoff": str(output / handoff_name),
            "visibility": "private" if include_sources else "share", "contains_sources": include_sources,
            "contains_excerpts": not include_sources and not summary_only}


def parser():
    cli = argparse.ArgumentParser(prog="context-map", description="本地 Codex 会话上下文地图与续聊助手")
    commands = cli.add_subparsers(dest="command", required=True)
    project_options = argparse.ArgumentParser(add_help=False)
    project_options.add_argument("--project", required=True, help="项目名称，跨会话续聊时使用相同名称")
    project_options.add_argument("--data-dir", type=Path, default=Path(".context-map"), help="本地数据根目录")
    output_options = argparse.ArgumentParser(add_help=False)
    output_options.add_argument("--out", type=Path, help="导出目录，默认在该项目的数据目录中")
    visibility = output_options.add_mutually_exclusive_group()
    visibility.add_argument("--share", dest="include_sources", action="store_false", default=False,
                            help="脱敏分享版（默认）：仅保留节点相关对话片段，不导出完整会话或原始标识")
    visibility.add_argument("--include-sources", action="store_true", help="显式导出含原文的私有版，使用独立文件名")
    output_options.add_argument("--redact", action="append", default=[], metavar="文本", help="分享时额外遮盖指定文本，可重复使用")
    output_options.add_argument("--summary-only", action="store_true", help="仅导出摘要，不保留任何对话片段")
    output_options.add_argument("--context-thread", help="私有续聊资料的目标会话；默认只带入项目长期要求")
    output_options.add_argument("--context-turn", help="私有续聊资料的目标轮次，需同时指定 --context-thread")
    syncing = commands.add_parser("sync", parents=[project_options, output_options], help="同步指定 Codex 会话并生成地图和续聊资料")
    source = syncing.add_mutually_exclusive_group()
    source.add_argument("--thread", help="Codex 会话 UUID；未指定时读取当前 CODEX_THREAD_ID")
    source.add_argument("--rollout", type=Path, help="明确指定的 Codex 原始 JSONL 日志")
    demo = commands.add_parser("demo", parents=[output_options], help="使用随附的中文示例演示完整流程")
    demo.add_argument("--data-dir", type=Path, default=Path(".context-map"))
    commands.add_parser("export", parents=[project_options, output_options], help="从已保存的状态重新生成地图和续聊资料")
    commands.add_parser("status", parents=[project_options], help="查看节点及其状态、分支和证据编号")
    messages = commands.add_parser("messages", parents=[project_options], help="按编号读取原文或列出消息摘要")
    select = messages.add_mutually_exclusive_group()
    select.add_argument("--source", help="读取这一条消息的完整原文")
    select.add_argument("--thread", help="只列该会话的消息")
    messages.add_argument("--limit", type=int, default=20, help="列出最近几条消息")
    update = commands.add_parser("update", parents=[project_options, output_options], help="依据原文补录或修订状态并重新导出")
    update.add_argument("--file", type=Path, required=True, help="包含一个有原文依据的更新操作的 JSON 文件")
    experiment = commands.add_parser("experiment", parents=[project_options, output_options], help="按实验编号补录或更正配置和结果")
    experiment.add_argument("--file", type=Path, required=True, help="含 run_id、source_id、quote、details 的 JSON 文件")
    for name, help_text in (("search", "从本地完整历史检索原文和当前记录"), ("recall", "生成有字符预算的继续工作上下文包")):
        finding = commands.add_parser(name, parents=[project_options], help=help_text)
        finding.add_argument("--query", required=True, help="希望找回的问题或关键词")
        finding.add_argument("--limit", type=int, default=5)
        finding.add_argument("--history", action="store_true", help="检索结果同时列出已退出的历史节点")
        finding.add_argument("--context-thread", help="判断会话范围要求是否适用")
        finding.add_argument("--context-turn", help="判断轮次范围要求是否适用")
        if name == "recall":
            finding.add_argument("--max-chars", type=int, default=6000, help="包含JSON结构的Unicode字符预算")
    return cli


def run(args):
    demo = args.command == "demo"
    project = "课堂演示" if demo else args.project.strip()
    if not project:
        raise ValueError("项目名称不能为空。")
    if hasattr(args, "include_sources"):
        if args.context_turn and not args.context_thread:
            raise ValueError("--context-turn 需要同时指定 --context-thread")
        if not args.include_sources and (args.context_thread or args.context_turn):
            raise ValueError("分享版仅包含项目长期要求；会话和轮次上下文仅用于 --include-sources 私有版")
        if args.include_sources and args.redact:
            raise ValueError("--redact 仅用于分享版；含原文私有版不会脱敏")
        if args.include_sources and args.summary_only:
            raise ValueError("--summary-only 仅用于分享版，不能与 --include-sources 同时使用")
    directory = project_dir(args.data_dir, project)
    db = directory / "state.sqlite3"

    def finish(data):
        destination = args.out or directory / ("private" if args.include_sources else "share")
        return export(data, destination, include_sources=args.include_sources, redact_literals=args.redact,
                      context_thread=args.context_thread, context_turn=args.context_turn, summary_only=args.summary_only)
    if args.command in {"sync", "demo"}:
        if demo:
            fixture = load_json(Path(__file__).with_name("demo.json"))
            thread, messages, method = fixture["thread_id"], fixture["messages"], "demo"
        elif args.rollout is not None:
            thread, messages = read_rollout(args.rollout)
            method = "rollout"
        else:
            thread = args.thread or os.environ.get("CODEX_THREAD_ID")
            if not thread:
                raise ValueError("未取得当前会话 ID。请传入 --thread 会话UUID 或 --rollout 日志文件。")
            try:
                thread = str(UUID(thread))
            except ValueError as exc:
                raise ValueError("会话 ID 应为完整的 UUID。") from exc
            messages, method = read_thread_with_source(thread)
        counts = sync(db, project, thread, messages)
        data = snapshot(db, project)
        return {"project": project, "source": method, "thread": thread, **counts,
                "messages": len(data["messages"]), "nodes": len(data["nodes"]),
                **finish(data)}

    if not db.is_file():
        raise ValueError("尚无此项目，请先用相同项目名和数据目录运行 sync。")
    if args.command in {"search", "recall"}:
        options = dict(limit=args.limit, context_thread=args.context_thread, context_turn=args.context_turn,
                       include_history=args.history)
        if args.command == "recall":
            return recall(db, project, args.query, max_chars=args.max_chars, **options)
        return search(db, project, args.query, **options)
    if args.command == "experiment":
        operation = load_json(args.file)
        allowed = {"run_id", "source_id", "quote", "details", "branch", "status"}
        if not isinstance(operation, dict) or not {"run_id", "source_id", "quote", "details"} <= operation.keys() or operation.keys() - allowed:
            raise ValueError("实验文件需包含 run_id、source_id、quote、details，可选 branch、status")
        node = record_experiment(db, project, **operation)
        return {"node": node, **finish(snapshot(db, project))}
    if args.command == "update":
        operation = load_json(args.file)
        if not isinstance(operation, dict):
            raise ValueError("更新文件应为一个 JSON 对象。")
        allowed = {"action", "source_id", "quote", "title", "kind", "node_id", "branch", "status", "parent_id", "scope"}
        if not {"action", "source_id", "quote"} <= operation.keys() or operation.keys() - allowed:
            raise ValueError("更新需包含 action、source_id 和 quote，可选字段为 title、kind、node_id、branch、status、parent_id、scope。")
        if not all(isinstance(value, str) for value in operation.values()):
            raise ValueError("更新字段均须为文本。")
        node = apply_update(db, project, **operation)
        return {"node": node, **finish(snapshot(db, project))}

    data = snapshot(db, project)
    if args.command == "export":
        return finish(data)
    if args.command == "status":
        return {"project": project, "nodes": [{k: v for k, v in n.items() if k != "history"} for n in data["nodes"]]}
    if args.source:
        for message in data["messages"]:
            if message["id"] == args.source:
                return message
        raise ValueError("此项目没有该原文编号。")
    if args.limit < 1:
        raise ValueError("--limit 必须为正数。")
    messages = [m for m in data["messages"] if not args.thread or m["thread_id"] == args.thread]
    return [{"id": m["id"], "thread_id": m["thread_id"], "role": m["role"], "preview": m["text"][:180]}
            for m in messages[-args.limit:]]


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = run(args)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")) if args.command == "recall"
              else json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"上下文地图：{exc}", file=sys.stderr)
        return 1
    return 0
