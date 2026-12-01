@echo off
chcp 65001 >nul
cd /d "%~dp0"
set ANTHROPIC_API_KEY=
set ANTHROPIC_AUTH_TOKEN=
python keko.py
pause
