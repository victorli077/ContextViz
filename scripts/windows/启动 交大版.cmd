@echo off
cd /d "%~dp0\..\.."
title ContextViz - SJTU
if defined CONDA_PREFIX goto activeconda
py -3.13 -X utf8 src\sjtu.py
goto done
:activeconda
python -X utf8 src\sjtu.py
:done
if errorlevel 1 pause
