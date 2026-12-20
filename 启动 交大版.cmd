@echo off
cd /d "%~dp0"
title ContextViz - SJTU
py -3.13 -X utf8 sjtu.py
if errorlevel 1 pause
