@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not defined SAKURA_TRANSLATOR_ROOT set "SAKURA_TRANSLATOR_ROOT=%~dp0..\SakuraTranslator"
if not exist "%SAKURA_TRANSLATOR_ROOT%\desktop\policy.py" (
    echo Place the matching SakuraTranslator checkout next to this repository.
    echo See docs/studio.md for the native studio or run start-web.cmd for the legacy interface.
    pause
    exit /b 1
)
set "PY=.venv-studio\Scripts\python.exe"
if exist "%PY%" (
    "%PY%" -c "import PySide6.QtWidgets, PySide6.QtSvg, httpx, requests, tqdm, pydantic, fastapi, uvicorn; assert pydantic.VERSION.startswith('2.')" >nul 2>&1
    if not errorlevel 1 goto launch
)
where uv >nul 2>&1
if errorlevel 1 goto standard
if not exist "%PY%" (
    uv venv --python 3.12 .venv-studio
    if errorlevel 1 goto failed
)
uv pip install --python "%PY%" -r studio\requirements.txt
if errorlevel 1 goto failed
goto launch
:standard
if not exist "%PY%" (
    python -m venv .venv-studio
    if errorlevel 1 goto failed
)
"%PY%" -m pip install -r studio\requirements.txt
if errorlevel 1 goto failed
:launch
start "" ".venv-studio\Scripts\pythonw.exe" studio_main.py %*
if not errorlevel 1 exit /b 0
:failed
echo See docs/studio.md for setup instructions. Python 3.12 or uv is recommended.
pause
exit /b 1
