@echo off
setlocal DisableDelayedExpansion
title Venus MCP Installer

if not exist "%~dp0install.ps1" (
    echo Missing install.ps1. Extract the entire release archive before running install.bat.
    pause
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "venus_exit_code=%ERRORLEVEL%"
echo(
if "%venus_exit_code%"=="0" (
    echo Installation completed. Copy the service URL and connection token shown above into the extension settings.
    echo The service runs in the background. You can close this window after copying them.
) else (
    echo Installation failed. Read or copy the error above before closing this window.
)
echo(
pause
exit /b %venus_exit_code%
