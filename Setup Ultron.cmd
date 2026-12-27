@echo off
rem Double-click: install everything Ultron needs, then start it. Log: setup-ultron.log
cd /d "%~dp0"
if not exist "%~dp0scripts\setup-ultron.ps1" (
  echo Please extract the whole ZIP first: right-click it, "Extract All", then open the new folder.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup-ultron.ps1"
