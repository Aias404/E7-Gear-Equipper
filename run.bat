@echo off
REM Starts E7 Gear Equipper and opens it in your browser.
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3.15 -m e7ge %*
) else (
  python -m e7ge %*
)
pause
