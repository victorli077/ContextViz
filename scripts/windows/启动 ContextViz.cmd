@echo off
cd /d "%~dp0\..\.."
title ContextViz - http://127.0.0.1:8765
echo ContextViz - keep this window open. Press Ctrl+C to stop.
if defined CONDA_PREFIX goto activeconda
where py >nul 2>nul
if errorlevel 1 goto usepython
py -3.13 -X utf8 src\agent.py --open
goto done
:activeconda
python -X utf8 src\agent.py --open
goto done
:usepython
python -X utf8 src\agent.py --open
:done
if errorlevel 1 pause
