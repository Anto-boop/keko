@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0keko_ctl.ps1" detener
timeout /t 4 >nul
