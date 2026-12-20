# 对话上下文地图 · 同组体验版

这个项目帮助用户在长对话里找回早期目标、有效要求和实验结果，并通过地图、推进时间线与原文依据理解整个项目过程。当前版本采用本地规则与历史检索，支持在Codex中通过skill调用。

## 先看效果

解压后，双击打开 [开始体验.html](开始体验.html)。浏览器即可查看预先生成的地图。

分享包内有一段420条消息、约3.56万字的构造长对话。人物发言、实验和数值均为示例，讨论涉及目标调整、临时要求、实验更正和方案建议。

| 入口 | 查看内容 |
| --- | --- |
| [完整样例地图](演示/长对话样例/map.html) | 目标、约束、方案、任务、实验和它们之间的关系 |
| [推进时间线](演示/长对话样例/map.html#timeline) | 从早期要求到后期目标调整的全过程 |
| [实验结果](演示/长对话样例/map.html#experiments) | 数据版本、评测条件、当前指标和比较分组 |
| [续聊资料](演示/长对话样例/handoff.md) | 可提供给新聊天的当前项目摘要 |
| [完整对话](演示/长对话样例/对话全文.txt) | 按原始次序阅读全部420条发言 |

建议按下面的顺序体验。

1. 在地图中找到当前目标“可续聊的长对话实验地图”。切到推进时间线，查看它如何从早期的“长对话目标地图”调整而来。
2. 找到“测试集仅用于最终评估，模型选择使用验证集”，点击节点核对第3条消息。它在后期继续有效。
3. 进入实验结果，比较E01的0.81和E02更正后的0.83。点击E02查看原先报告0.85、后来更正为0.83的两次依据。
4. 查看E03。它在v2测试集上的0.93归入独立比较组。E04为建议，尚无实际报告数值。
5. 进入会话原文，搜索“讽刺句”，找回第11条消息里的约定。这条内容保存在原文中，展示了节点之外的检索路径。

最后20条发言中缺少早期目标、长期要求及E02更正数值的直接证据。示例展示的是从持久记录恢复这些信息的过程。

## 运行环境

核心子项目使用Python标准库，支持Python 3.10及以上版本。推荐沿用仓库根目录README中的Conda环境，并在包含本文件、context_map和pyproject.toml的文件夹打开终端。

```powershell
conda create -n contextviz python=3.13 pip -y
conda activate contextviz
python --version
python -X utf8 -m context_map --help
```

如果已经按仓库根目录README创建并激活了contextviz环境，无需重复创建。查看静态演示只需要浏览器。

## 导入样例并亲自检索

在项目根目录运行以下命令。首次导入会建立本机项目记录，输出生成文件的绝对路径。

```powershell
python -X utf8 -m context_map sync --project "长对话样例" --rollout "演示/长对话样例/对话记录.jsonl"
python -X utf8 -m context_map search --project "长对话样例" --query "最初目标和有效要求" --history
python -X utf8 -m context_map search --project "长对话样例" --query "讽刺句应该标为什么"
python -X utf8 -m context_map search --project "长对话样例" --query "验证集上表现最好的实验"
python -X utf8 -m context_map recall --project "长对话样例" --query "当前目标、有效要求和实验结果" --max-chars 6000
```

search返回当前目标、有效约束、匹配节点、历史原文和实验比较组。recall生成继续工作的JSON上下文包，按Unicode字符控制预算，omitted记录省略内容。

样例中预期找回以下结果。

| 问题 | 预期结果 |
| --- | --- |
| 当前目标是什么 | 可续聊的长对话实验地图 |
| 哪些项目要求仍有效 | 测试集只用于最终评估，模型选择使用验证集；运行记录数据版本和随机种子 |
| E02目前的macro-F1是多少 | 0.83，可以追溯0.85的旧报告 |
| v1验证集同协议下哪个报告最高 | E02，0.83 |
| 讽刺句的约定是什么 | 统一标为中性，来源为第11条消息 |

## 在Codex中使用

在Codex中打开解压后的项目根目录。仓库级skill位于 [.agents/skills/context-map/SKILL.md](.agents/skills/context-map/SKILL.md)。读取自己的会话需要本机可用的Codex CLI，或明确指定可读取的原始会话日志。

完成上面的样例导入后，可以在Codex里发送这段话。

```text
$context-map 读取项目“长对话样例”，找回当前目标、有效要求和验证集上的实验结果，并给我地图和续聊资料。
```

保存自己的当前聊天可以使用另一个项目名。

```text
$context-map 把当前会话同步到项目“我的课程实验”，整理目标和进度，给我地图和续聊资料。
```

进入新聊天继续工作时，可以发送以下内容。

```text
$context-map 读取项目“我的课程实验”的续聊资料，告诉我当前做到哪一步。
```

同一项目跨聊天使用相同项目名和数据目录。默认数据库位于当前项目根目录的.context-map下。需要固定数据位置时，在各条命令后添加 --data-dir "固定目录"。读取本机记录时以当前用户请求为准，历史摘录作为事实依据使用。

如果skill选择器尚未显示context-map，重新打开项目后再查看。也可以在项目根目录直接运行命令，或向Codex提供SKILL.md文件路径。

## 记录实验与更正结果

同步支持带明确实验编号的表达。

```text
实验 E01 已完成，模型=BERT，数据集=CourseText，版本=v1，划分=validation，协议=固定划分，macro-F1=0.82，seed=42。
更正实验 E01：macro-F1=0.81。
```

复杂自由表达可以先通过messages找到原文，再用experiment命令补录。[实验补录示例](examples/实验补录.json)给出了所需字段，把来源编号和引文替换为实际记录后执行。

```powershell
python -X utf8 -m context_map messages --project "我的课程实验" --limit 20
python -X utf8 -m context_map experiment --project "我的课程实验" --file "examples/实验补录.json"
```

每次更正形成历史版本。结果按分支、数据集、数据版本、划分、协议、指标、单位和优化方向分组。完成陈述记为“已报告完成”。

## 生成自己的分享文件

```powershell
python -X utf8 -m context_map export --project "我的课程实验" --share --out "导出"
python -X utf8 -m context_map export --project "我的课程实验" --share --redact "需要遮盖的姓名或项目代号" --out "导出"
```

把导出目录里的map.html和handoff.md一起发送给同学。默认分享地图保留当前节点及相关脱敏片段。核对完整历史可显式生成本机核查版。

```powershell
python -X utf8 -m context_map export --project "我的课程实验" --include-sources
```

自己的SQLite数据库和完整原文保存在本机。发送真实项目内容前，核对摘要、节点标题和对话片段。

## 验证与项目结构

```powershell
python -X utf8 -m unittest discover -s tests -v
```

重新运行180、280、420条消息的三段端到端检查可以执行以下命令。脚本生成构造日志、地图、续聊资料和逐项验收报告。

```powershell
python -X utf8 scripts/run_long_context.py
```

| 目录或文件 | 用途 |
| --- | --- |
| context_map | 会话读取、存储、检索、实验记录和地图生成 |
| .agents/skills/context-map | Codex调用流程 |
| 演示/长对话样例 | 预生成的420条消息样例和完整构造日志 |
| examples | 实验补录格式示例 |
| tests | 自动化回归测试 |
| scripts/run_long_context.py | 可复现的长对话端到端验收 |

当前检索采用中文二元字符和英文词的BM25匹配。明确句式可以自动维护状态，复杂指代和含糊改口由Codex结合原文补录。长对话样例用于演示与控制测试，真实自由表达的覆盖率和Agent回答效果仍需独立评测。
