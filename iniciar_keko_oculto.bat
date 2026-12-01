@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0keko_ctl.ps1" iniciar
timeout /t 5 >nul
