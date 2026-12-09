@echo off
REM Double-click this file to start the chat server on Windows.
cd /d "%~dp0"
echo Installing / checking the two Python libraries we need...
python -m pip install --quiet -r requirements.txt
echo.
python -m server.main
echo.
pause
