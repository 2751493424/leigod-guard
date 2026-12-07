@echo off
cd /d "%~dp0"

rem LeiGod Guard launcher
rem ASCII only on purpose: cmd parses .bat with the system ANSI codepage,
rem Chinese characters here would break the script.

set "PYEXE=.venv\Scripts\python.exe"

if not exist "%PYEXE%" (
    echo [setup] creating python venv ...
    if exist "C:\Python314\python.exe" (
        "C:\Python314\python.exe" -m venv .venv
    ) else (
        python -m venv .venv
    )
    if not exist "%PYEXE%" goto :novenv
    "%PYEXE%" -m pip install -r app\requirements.txt
)

start "" ".venv\Scripts\pythonw.exe" "app\main.py"
exit /b 0

:novenv
echo [error] failed to create venv, please install Python 3.10+ and retry.
pause
exit /b 1
