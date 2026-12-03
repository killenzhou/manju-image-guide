@echo off
setlocal
set "PYTHONUTF8=1"
where.exe python.exe >nul 2>&1
if errorlevel 1 goto try_py
python.exe "%~dp0review_server.py" open %*
goto result
:try_py
py.exe -3 "%~dp0review_server.py" open %*
:result
set "TX_EXIT=%ERRORLEVEL%"
if "%TX_EXIT%"=="0" exit /b 0
echo.
echo TX Review startup failed. Check the message above.
echo Startup log: "%~dp0.server.log"
pause
exit /b %TX_EXIT%
