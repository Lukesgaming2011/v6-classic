@echo off
cd /d "%~dp0"
if exist "V6.exe" (
    start "" "%~dp0V6.exe"
) else (
    call "%~dp0Setup V6.cmd"
)
