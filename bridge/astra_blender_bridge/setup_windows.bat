@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3 setup_codex.py %*
goto done
:use_python
python setup_codex.py %*
:done
if errorlevel 1 echo Setup failed. Python 3.11 or newer is required. See README.md.
pause
