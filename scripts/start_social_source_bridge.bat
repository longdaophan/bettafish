@echo off
setlocal
cd /d "%~dp0\.."

if defined BETTAFISH_PYTHON (
    "%BETTAFISH_PYTHON%" -m SocialSourceBridge
    goto :eof
)
if exist ".venv311\Scripts\python.exe" (
    ".venv311\Scripts\python.exe" -m SocialSourceBridge
    goto :eof
)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m SocialSourceBridge
    goto :eof
)
py -3.11 -m SocialSourceBridge
