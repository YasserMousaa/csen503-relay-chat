@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=python"
python -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>&1
    if errorlevel 1 (
        echo Install Python 3.10 or newer and open this file again.
        pause
        exit /b 1
    )
    set "PYTHON=py -3"
)

%PYTHON% -c "import aiohttp, segno" >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies from requirements.txt...
    %PYTHON% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Dependency installation failed. Check the messages above.
        pause
        exit /b 1
    )
)

%PYTHON% -m server.main %*
set "RELAY_EXIT=%ERRORLEVEL%"
pause
exit /b %RELAY_EXIT%
