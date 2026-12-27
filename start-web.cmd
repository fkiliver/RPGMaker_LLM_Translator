@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import fastapi, httpx, uvicorn, requests, tqdm, pydantic; assert pydantic.VERSION.startswith('2.')" >nul 2>&1
    if not errorlevel 1 goto launch
)
where uv >nul 2>&1
if errorlevel 1 goto standard
if not exist ".venv\Scripts\python.exe" (
    uv venv --python 3.12 .venv
    if errorlevel 1 goto failed
)
uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt
if errorlevel 1 goto failed
goto launch
:standard
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
:launch
".venv\Scripts\python.exe" workbench.py %*
if not errorlevel 1 exit /b 0
:failed
echo See README.md for setup instructions. Python 3.12 or uv is recommended.
pause
exit /b 1
