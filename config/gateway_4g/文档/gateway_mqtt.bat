@echo off
setlocal DisableDelayedExpansion
set "GW_DOC=%~dp0"
powershell.exe -NoProfile -Command "& ([scriptblock]::Create([IO.File]::ReadAllText(($env:GW_DOC+'gateway_mqtt.ps1'))))"
if errorlevel 1 (
    pause
    exit /b 1
)
endlocal
