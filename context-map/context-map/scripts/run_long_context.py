"""Reproducible end-to-end checks using three constructed Chinese long chats."""

import argparse
import json
import re
import sys
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_map.cli import parser, run, project_dir, write_text
from context_map.state import snapshot


ROOT = Path(__file__).resolve().parents[1]
TOPICS = [
    ("分词与清洗", "英文缩写和中文标点需要保持可读。我们先检查异常空白、重复换行和编码差异，整理失败样例，保留与原句对应的位置。后面的显示层仍可直接定位原句。"),
    ("界面布局", "左侧展示概览，右侧展示详情。窗口缩小时把详情放到下方，避免标题挤在一起。具体字号和留白可以在浏览器里逐项核对，并记录用户找信息的路径。"),
    ("标注讨论", "几位组员对口语化的说法理解有差异。把各自的判断依据一起保留，讨论时先看消息之前出现了什么，再判断指代对象。这样的记录后续也便于补充新表达。"),
    ("运行观察", "控制台里出现了不少进度信息。阅读时先按运行编号分组，再关注异常退出和重试。某一小步结束只能说明该步骤有完成报告，后续还要检查文件是否可读。"),
    ("图形排版", "连接线在同一列有些重叠。可以先让相关项靠近，在详情页列出关联来源。对较长标题允许换行，页面里的点击区域也应该容易辨认。"),
    ("材料整理", "答辩材料里可以放一段完整操作过程。讲解时从问题出发，点击关键信息再回到原文，演示者还需要说明出现分歧时怎样修订，并保留当时的依据。"),
    ("文件读取", "几个文件的字段顺序不同，但内容是对应的。读取后要检查必填项和空值，原始文件名与导入批次也需要便于核对。等内容检查完，再整理展示用的摘要。"),
    ("指标解释", "不同划分上的数值需要分别看。讨论时有人只记住较大的那个数字，我们可以在数值旁边展示数据版本和划分，这样读者能够先核对条件，再理解变化。"),
    ("数据例子", "可以从已经允许用于课程展示的内容里挑例子。每个例子都保留原始出处，转述时检查是否遗漏限定词。几个容易混淆的表达需要单独讨论，而后续提问也要能定位到前文。"),
    ("性能观察", "页面首次打开和切换详情的速度有所差别。观察时可以记录浏览器宽度和节点数量，并区分数据加载与绘制的时间。重复操作后看看结果是否一致，确认读者能顺畅查看。"),
]


def build_cases():
    specs = [("L01", 180, "中文实验助手", "CourseText"),
             ("L02", 280, "跨会话实验追踪", "ReviewSet"),
             ("L03", 420, "长对话目标地图", "DialogueSet")]
    result = []
    for number, (name, count, goal, dataset) in enumerate(specs, 1):
        messages = []
        for i in range(count):
            topic, text = TOPICS[(i * 7 + number) % len(TOPICS)]
            messages.append({"id": str(i + 1), "turn_id": f"turn-{i//2+1}",
                             "role": "user" if i % 2 == 0 else "assistant",
                             "text": f"第{i//20+1}次讨论的{topic}记录，第{i+1}条。{text}"})

        def put(index, text, role="user"):
            messages[index].update(text=text, role=role)

        put(0, f"项目目标是{goal}。")
        put(2, "项目要求：测试集仅用于最终评估，模型选择使用验证集。")
        put(4, "项目要求：所有运行记录数据版本和随机种子。")
        put(6, "本轮要求：这次回答只展示一行摘要。")
        put(8, "本会话要求：排版采用双列。")
        put(10, "我们在标注说明里约定，遇到讽刺句统一标为中性，便于回查这条约定。")
        put(14, "下一步：准备数据。")
        put(22, "准备数据已完成。", "assistant")
        put(28, f"实验 E01 已完成，模型=BERT，数据集={dataset}，版本=v1，划分=validation，协议=固定划分单次运行，macro-F1=0.81，seed=42。", "assistant")
        put(40, "建议考虑方案「用测试集挑选模型」。", "assistant")
        put(48, "下一步：比较改进模型。")
        put(60, f"实验 E02 正在运行，模型=MacBERT，数据集={dataset}，版本=v1，划分=validation，协议=固定划分单次运行，seed=42。", "assistant")
        put(76, "实验 E02 已完成，macro-F1=0.85。", "assistant")
        put(90, "更正实验 E02：macro-F1=0.83。", "assistant")
        put(102, f"实验 E03 已完成，模型=MacBERT，数据集={dataset}，版本=v2，划分=test，协议=固定划分单次运行，macro-F1=0.93，seed=42。", "assistant")
        put(114, "实验 E04 建议运行，模型=LargeModel，预期macro-F1=0.99。", "assistant")
        put(126, "比较改进模型已完成。", "assistant")
        put(138, "下一步：整理结果说明。")
        if name == "L02":
            put(150, "分支「轻量版」：目标是比较轻量模型。")
            put(160, f"分支「轻量版」：实验 E02 已完成，模型=TinyBERT，数据集={dataset}，版本=v1，划分=validation，协议=固定划分单次运行，macro-F1=0.79，seed=42。", "assistant")
        if name == "L03":
            put(150, "项目要求：报告必须同时给出推理耗时。")
            put(250, "撤回要求「报告必须同时给出推理耗时」。")
            put(330, f"把目标「{goal}」改为「可续聊的长对话实验地图」。")
            goal = "可续聊的长对话实验地图"
        put(count - 1, "经过前面的讨论，我们现在的核心目标、仍然有效的要求，以及验证集上表现最好的实验是什么？")
        splits = [messages] if name != "L02" else [messages[:120], messages[120:210], messages[210:]]
        sessions = []
        offset = 0
        for part, rows in enumerate(splits, 1):
            thread_id = f"00000000-0000-4000-{number:04d}-{part:012d}"
            sessions.append({"thread_id": thread_id, "messages": rows, "offset": offset})
            offset += len(rows)
        result.append({"id": name, "project": name + "长对话验收", "goal": goal,
                       "dataset": dataset, "sessions": sessions, "source": "AI构造的控制测试，实验数值为虚构示例"})
    return result


def rollout(session):
    records = [{"type": "session_meta", "payload": {"id": session["thread_id"]}}]
    for message in session["messages"]:
        records.append({"type": "turn_context", "payload": {"turn_id": message["turn_id"]}})
        records.append({"type": "response_item", "payload": {"type": "message", "role": message["role"],
                        "phase": "final_answer" if message["role"] == "assistant" else None,
                        "content": [{"type": "input_text" if message["role"] == "user" else "output_text", "text": message["text"]}]}})
    return "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)


def execute(out, fixtures):
    out, fixtures = out.resolve(), fixtures.resolve()
    out.mkdir(parents=True, exist_ok=True)
    fixtures.mkdir(parents=True, exist_ok=True)
    data_dir = out / ".state"
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "source": "AI构造控制测试，全部实验值为示例",
              "coverage": "原始会话导入、增量状态、历史检索、上下文包、离线地图及续聊导出；未调用模型生成回答", "cases": []}

    def cli(*args):
        return run(parser().parse_args(args))

    for case in build_cases():
        folder = out / case["id"]
        common = ["--project", case["project"], "--data-dir", str(data_dir)]
        for i, session in enumerate(case["sessions"], 1):
            path = fixtures / f"{case['id']}_{i}.jsonl"
            write_text(path, rollout(session))
            imported = cli("sync", *common, "--rollout", str(path), "--out", str(folder), "--include-sources")
        db = project_dir(data_dir, case["project"]) / "state.sqlite3"
        view = snapshot(db, case["project"])
        nodes = view["nodes"]
        result = cli("search", *common, "--query", "最初目标 有效约束 实验结果")
        early = cli("search", *common, "--query", "讽刺句应该标为中性", "--limit", "3")
        budget = cli("recall", *common, "--query", "验证集最佳实验及有效约束", "--max-chars", "6000")
        evidence_by_id = {m["id"]: m["text"] for m in view["messages"]}
        goals = [n["title"] for n in result["current_goals"]]
        constraints = [n["title"] for n in result["effective_constraints"]]
        experiments = {n["details"]["run_id"]: n for n in nodes if n["kind"] == "experiment" and n["branch"] == "main"}
        comparisons = result["experiment_comparisons"]["groups"]
        group = next(g for g in comparisons if g["branch"] == "main" and g["dataset_version"] == "v1" and g["split"] == "validation")
        html = Path(imported["map"]).read_text(encoding="utf-8")
        payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)[1])
        handoff = Path(imported["handoff"]).read_text(encoding="utf-8")
        recent_text = "\n".join(m["text"] for m in view["messages"][-20:])
        checks = {
            "current_goal": case["goal"] in goals,
            "early_constraint": any("测试集仅用于最终评估" in title for title in constraints),
            "temporary_constraint_excluded": all("一行摘要" not in title and "双列" not in title for title in constraints),
            "raw_fact_retrieved": any("讽刺句统一标为中性" in evidence["text"] for evidence in early["evidence"]),
            "early_fact_outside_recent_window": "讽刺句统一标为中性" not in recent_text,
            "metric_correction": experiments["E02"]["details"]["metrics"]["macro_f1"]["value"] == .83,
            "correction_history": [.85, .83] == [event["details"]["metrics"]["macro_f1"]["value"] for event in experiments["E02"]["history"] if event["details"].get("metrics")],
            "compatible_best_run": group["best_run_ids"] == ["E02"] and len(group["runs"]) == 2,
            "hypothetical_result_excluded": experiments["E04"]["status"] == "proposed" and not experiments["E04"]["details"]["metrics"],
            "source_alignment": all(e["text"] == evidence_by_id[e["source_id"]][e["start"]:e["end"]] for e in early["evidence"]),
            "bounded_recall": len(json.dumps(budget, ensure_ascii=False, separators=(",", ":"))) <= 6000,
            "map_and_handoff": "timelineView" in html and "experimentsView" in html and "E02" in handoff and any(n["kind"] == "experiment" for n in payload["nodes"]),
            "idempotent_import": cli("sync", *common, "--rollout", str(path), "--out", str(folder), "--include-sources")["added_events"] == 0,
        }
        if case["id"] == "L02":
            checks["cross_session_history"] = len({m["thread_id"] for m in view["messages"]}) == 3
            checks["branch_isolation"] = next(n for n in nodes if n["kind"] == "experiment" and n["branch"] == "轻量版")["details"]["metrics"]["macro_f1"]["value"] == .79
        if case["id"] == "L03":
            checks["withdrawn_constraint_excluded"] = all("推理耗时" not in title for title in constraints)
            checks["goal_revision_preserved"] = len([n for n in payload["nodes"] if n["kind"] == "goal"]) == 2
        write_text(folder / "retrieval.json", json.dumps(result, ensure_ascii=False, indent=2))
        write_text(folder / "recall.json", json.dumps(budget, ensure_ascii=False, separators=(",", ":")))
        messages = view["messages"]
        report["cases"].append({"id": case["id"], "messages": len(messages), "characters": sum(len(m["text"]) for m in messages),
                                "sessions": len(case["sessions"]), "checks": checks, "status": "passed" if all(checks.values()) else "failed",
                                "current_goal": goals, "constraints": constraints, "validation_best": group["best_run_ids"],
                                "last_20_messages_contain_evidence": {"current_goal": case["goal"] in recent_text,
                                    "long_term_constraint": "测试集仅用于最终评估" in recent_text,
                                    "corrected_metric": "macro-F1=0.83" in recent_text},
                                "artifacts": {key: imported[key] for key in ("map", "handoff")}})
    report["status"] = "passed" if all(c["status"] == "passed" for c in report["cases"]) else "failed"
    write_text(out / "验收报告.json", json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--out", type=Path, default=ROOT / "演示/长对话验收")
    args.add_argument("--fixtures", type=Path, default=ROOT / "data/long_context_v1")
    options = args.parse_args()
    result = execute(options.out, options.fixtures)
    raise SystemExit(0 if result["status"] == "passed" else 1)
