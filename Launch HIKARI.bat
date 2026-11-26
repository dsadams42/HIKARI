@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launchers\launch_hikari.ps1" %*
set "HIKARI_EXIT_CODE=%ERRORLEVEL%"
if not "%HIKARI_EXIT_CODE%"=="0" (
  echo.
  echo HIKARI did not start successfully. Review the message above.
  pause
)
exit /b %HIKARI_EXIT_CODE%
