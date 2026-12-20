# ContextViz

ContextViz 是一个面向中文长对话的本地项目助手。它从对话记录中整理当前目标、有效要求、任务进度和实验结果，并提供原文检索、时间线、关系地图和图表工作台。默认演示和分析在本机运行，无需 API 密钥。

## 功能

- 导入或继续浏览对话，追溯目标、约束和实验结果的历史变化。
- 通过上下文地图和时间线查看信息之间的关联，并回到对应原文核对。
- 检索历史消息，整理可供新会话继续使用的上下文摘要。
- 从结构化数据生成柱状图、折线图和流程图，调整布局并导出 PNG。
- 可选启用 OpenAI 兼容的多模态 API，用于开放式问答和图片检查。
- 可选加载 MacBERT 场景分类器。模型权重通过 Git LFS 提供。

仓库中的示例对话和分类样本均为构造数据。研究目录保留方法、脚本和汇总结果，逐参与者偏好表不随仓库发布。

## 运行环境

推荐 Windows 64 位和 Python 3.13。基础工作台依赖 FastAPI 与 Uvicorn。MacBERT 训练和研究脚本需要额外安装研究依赖。工作台使用 Edge 或 Chrome 浏览。

```powershell
git clone https://github.com/victorli077/ContextViz.git
cd ContextViz
python -m venv .venv
```

在 Windows PowerShell 中安装依赖并启动：

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 agent.py --open
```

浏览器会打开 `http://127.0.0.1:8765/`。保持终端开启，按 `Ctrl+C` 停止服务。也可以在文件资源管理器中双击 `启动 ContextViz.cmd`，前提是 `py -3.13` 已安装。

macOS 或 Linux 可以在仓库根目录执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -X utf8 agent.py --open
```

静态示例可以直接用浏览器打开 `context-map/context-map/开始体验.html`。

## MacBERT 权重

仓库用 Git LFS 保存训练后的 MacBERT 权重。安装 Git LFS 后克隆通常会自动下载模型文件。如果克隆后 `research/macbert/model.safetensors` 只有一个小文本文件，可在仓库根目录运行：

```powershell
git lfs install
git lfs pull
```

安装研究依赖后，运行 `启动 MacBERT.cmd`，或在仓库根目录启动工作台：

```powershell
$env:CONTEXTVIZ_CLASSIFIER = 'macbert'
python -X utf8 agent.py --open
```

要重新训练模型，请先安装研究依赖，再按“研究脚本与测试”中的说明下载基座模型并运行训练脚本。

## 可选多模态 API

离线工作台无需密钥。只有在需要 API 问答或图片评审时才设置密钥。以下 PowerShell 命令只在当前会话临时设置环境变量，读取密钥时不会显示输入内容：

```powershell
$env:CONTEXTVIZ_BASE = 'https://api.openai.com/v1'
$env:CONTEXTVIZ_MODEL = '替换为支持图片输入的模型名'
$env:CONTEXTVIZ_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'API Key' -AsSecureString)).Password
python -X utf8 agent.py --open
```

使用结束后可清除当前 PowerShell 会话中的值：

```powershell
Remove-Item Env:CONTEXTVIZ_KEY, Env:CONTEXTVIZ_MODEL, Env:CONTEXTVIZ_BASE -ErrorAction SilentlyContinue
```

API 模式会将问题、检索出的部分上下文或待检查图像发送到所配置的服务。请先核对服务和待发送内容。密钥不应写入源码、提交到 Git 或放入公开 issue。

交大服务入口会在终端中通过隐藏输入读取密钥，并在本次进程结束时失效：

```powershell
python -X utf8 sjtu.py
```

此入口需要校园网或学校 VPN，以及有效的服务授权。普通离线演示无需此服务。

## 浏览器扩展

在 Edge 或 Chrome 的扩展管理页开启开发人员模式，选择“加载解压缩的扩展”，然后选择仓库中的 `extension` 文件夹。启动本地工作台后，可在支持的聊天页面中选择已加载的消息并导入工作台。网页结构变更时可使用工作台的粘贴导入。

## 研究脚本与测试

基础回归测试需要已安装的工作台依赖：

```powershell
python -X utf8 test_agent.py
Push-Location context-map/context-map
python -X utf8 -m unittest discover -s tests -v
Pop-Location
```

浏览器工作流测试需要已安装 Microsoft Edge 和 Playwright：

```powershell
python -m pip install -r requirements-browser-tests.txt
python -X utf8 check_ui.py
```

盲标与研究页面测试运行 `python -X utf8 research/check_study.py`。交大 API 验证脚本 `check_sjtu.py` 会发出真实 API 请求并消耗额度，只有在配置有效密钥且确实需要验证服务时再运行。

训练或运行研究脚本前安装额外依赖：

```powershell
python -m pip install -r requirements-research.txt
```

复现 MacBERT 训练：

```powershell
python -X utf8 research/get_macbert.py
python -X utf8 research/macbert_train.py research/pretrained --output research/macbert
```

`research/get_macbert.py` 需要网络下载基座权重。训练使用 `research/synthetic.jsonl` 中的构造样本。研究指标和限制记录在 `实验报告.md`。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| `agent.py`、`web/` | 本地 FastAPI 服务和图表工作台 |
| `context-map/context-map/context_map/` | 上下文记录、检索、实验解析和地图生成 |
| `extension/` | 浏览器扩展 |
| `research/` | 场景分类、模型训练、偏好分析和评估材料 |
| `requirements*.txt` | 基础、浏览器测试和研究依赖 |
| `使用说明.md` | 工作台操作及可选服务说明 |
| `实验报告.md` | 研究方法、结果和限制 |

## 隐私和数据

本仓库不包含 API 密钥、真实个人资料或真实用户会话。示例对话为构造材料；逐参与者偏好数据、私有导出、浏览器记录、本地数据库和环境配置文件由 `.gitignore` 排除。工作台本地保存的浏览器数据未加密，使用真实对话前请确认设备和服务配置符合你的隐私要求。

