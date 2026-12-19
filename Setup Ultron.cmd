@echo off
rem Double-click: install everything Ultron needs, then start it. Log: setup-ultron.log
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup-ultron.ps1"
