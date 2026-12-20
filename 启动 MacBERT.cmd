@echo off
cd /d "%~dp0"
title ContextViz MacBERT
set CONTEXTVIZ_CLASSIFIER=macbert
if not exist research\macbert\model.safetensors goto missing
py -3.13 -X utf8 -c "import agent;print(agent.classify('A vs B'))" || goto missing
py -3.13 -X utf8 agent.py --open
if errorlevel 1 pause
exit /b
:missing
echo Please check research\macbert, torch and transformers.
pause
