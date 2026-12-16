@echo off
rem Double-click to install or update the contacts sorter (see install.ps1 for what it does).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 pause
