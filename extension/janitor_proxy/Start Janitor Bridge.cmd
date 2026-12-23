@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_janitor.ps1" %*
set "bridgeExit=%errorlevel%"
pause
exit /b %bridgeExit%
