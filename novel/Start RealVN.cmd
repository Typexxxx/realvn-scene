@echo off
rem Starts RealVN without leaving a console window open.
set "ELECTRON=%~dp0node_modules\electron\dist\electron.exe"
if not exist "%ELECTRON%" goto missing
set ELECTRON_RUN_AS_NODE=
start "" "%ELECTRON%" "%~dp0."
exit /b 0
:missing
echo RealVN cannot start: Electron, the program that gives it its window, is not installed.
echo It belongs in "%~dp0node_modules\electron".
pause
exit /b 1
