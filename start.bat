@echo off
rem One command on Windows (PowerShell or Command Prompt): set up once, then open the dashboard.
rem   .\start.bat           your own exports
rem   .\start.bat --demo    fictional contacts, simulated Claude
rem   .\start.bat --check   check this computer can run it (Python, packages, port)
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3 is not installed. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run start.bat again.
  exit /b 1
)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
if errorlevel 1 (
  echo Python 3.9 or newer is needed.
  exit /b 1
)
if "%~1"=="--check" (
  if exist ".venv\Scripts\python.exe" ( ".venv\Scripts\python.exe" -m contacts_sorter.doctor ) else ( %PY% -m contacts_sorter.doctor )
  exit /b
)
if not exist ".venv\Scripts\python.exe" (
  echo First run: installing into .venv\ ...
  %PY% -m venv .venv || exit /b 1
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || exit /b 1
)
".venv\Scripts\python.exe" -m contacts_sorter serve %*
