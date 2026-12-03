@echo off
setlocal
rem Double-click for the graphical interface. Explicit launch only.
set "COMMAND=%*"
if "%~1"=="" set "COMMAND=gui"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0capture.py" %COMMAND%
  exit /b %errorlevel%
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0capture.py" %COMMAND%
  exit /b %errorlevel%
)
echo Python 3.11+ is required. Read CAPABILITY.md.
exit /b 2
