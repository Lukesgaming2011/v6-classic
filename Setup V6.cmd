@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="--console" goto console
if exist "%~dp0V6.exe" (
  start "" "%~dp0V6.exe" --setup
  exit /b 0
)
:console
set "V6PY=%~dp0.venv\Scripts\python.exe"

:menu
echo.
echo V6 Classic Setup
echo.
echo [1] Install desktop dependencies
echo [2] Download and select a chat model
echo [3] Launch V6 Classic
echo [4] Install the reusable-tool sandbox
echo [5] Exit
echo [6] Install optional Python model dependencies
choice /c 123456 /n /m "Choose an option: "
if errorlevel 255 exit /b 1
if errorlevel 6 goto pythonmodel
if errorlevel 5 exit /b 0
if errorlevel 4 goto sandbox
if errorlevel 3 goto launch
if errorlevel 2 goto model
if not errorlevel 1 exit /b 0

call :venv
if errorlevel 1 goto menu
"%V6PY%" -m pip install -r requirements\beta.txt
if errorlevel 1 echo Desktop dependency installation failed. See the pip message above.
goto menu

:model
call :venv
if errorlevel 1 goto menu
if not exist ".venv\Lib\site-packages\webview" (
  "%V6PY%" -m pip install -r requirements\beta.txt
  if errorlevel 1 goto menu
)
"%V6PY%" scripts\setup_models.py
goto menu

:pythonmodel
call :venv
if errorlevel 1 goto menu
"%V6PY%" -m pip install -r requirements.txt
if errorlevel 1 echo Model dependency installation failed. See the pip message and README.
goto menu

:sandbox
call npm ci --ignore-scripts --prefix runtime/learning-sandbox
if errorlevel 1 echo Install Node.js with npm or check the installation error above.
goto menu

:launch
if exist "%V6PY%" if exist ".venv\Lib\site-packages\fastapi" if exist ".venv\Lib\site-packages\uvicorn" if exist ".venv\Lib\site-packages\webview" (
  if exist "V6.exe" (
    start "" "%~dp0V6.exe"
  ) else (
    "%V6PY%" scripts\beta_ui.py --desktop
  )
  goto menu
)
echo Install the desktop dependencies with option 1 first.
goto menu

:venv
if exist "%V6PY%" exit /b 0
py -3.12 -m venv .venv
if exist "%V6PY%" exit /b 0
echo Install Python 3.12 with the Windows py launcher and try again.
exit /b 1
