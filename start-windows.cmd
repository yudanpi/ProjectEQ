@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-windows.ps1"
if not errorlevel 1 exit /b 0

echo Project EQ could not start. See the details above.
pause
exit /b 1
