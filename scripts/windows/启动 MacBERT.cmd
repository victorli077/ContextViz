@echo off
cd /d "%~dp0\..\.."
title ContextViz MacBERT
set CONTEXTVIZ_CLASSIFIER=macbert
if not exist src\research\macbert\model.safetensors goto missing
if defined CONDA_PREFIX goto activeconda
py -3.13 -X utf8 -c "import sys;sys.path.insert(0,'src');import agent;print(agent.classify('A vs B'))" || goto missing
py -3.13 -X utf8 src\agent.py --open
goto done
:activeconda
python -X utf8 -c "import sys;sys.path.insert(0,'src');import agent;print(agent.classify('A vs B'))" || goto missing
python -X utf8 src\agent.py --open
:done
if errorlevel 1 pause
exit /b
:missing
echo Please check src\research\macbert, torch and transformers.
pause
