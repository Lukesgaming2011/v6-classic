@echo off
title Gemma V6 - Local API Server
chcp 65001 > nul
cd /d "%~dp0"
echo.
echo  Starting Gemma V6 API Server...
echo  The default endpoint is http://127.0.0.1:8000.
echo.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" api_server.py
) else (
    py -3.12 api_server.py
)
pause
