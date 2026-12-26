@echo off
chcp 65001 >nul
setlocal
for %%I in ("%~dp0.") do set "HERE=%%~fI"
set "DEST=C:\ZeroK-WARP"

net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting administrator rights...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

set "STOPROOT=%DEST%"
if not exist "%DEST%\bin\stop-ours.ps1" set "STOPROOT=%HERE%"
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%STOPROOT%\bin\stop-ours.ps1" -Root "%DEST%" >nul 2>&1
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%STOPROOT%\bin\stop-ours.ps1" -Root "%HERE%" >nul 2>&1
%SystemRoot%\System32\ping.exe -n 2 127.0.0.1 >nul
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%STOPROOT%\bin\cleanup-wintun.ps1" -Name "ZeroK-WARP" >nul 2>&1

if exist "%STOPROOT%\bin\remove-tasks.ps1" (
  %SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%STOPROOT%\bin\remove-tasks.ps1" -Root "%DEST%" >nul 2>&1
) else (
  %SystemRoot%\System32\schtasks.exe /Delete /TN "ZeroK-WARP-Guard" /F >nul 2>&1
  %SystemRoot%\System32\schtasks.exe /Delete /TN "ZeroK-WARP-Off" /F >nul 2>&1
  %SystemRoot%\System32\schtasks.exe /Delete /TN "ZeroK-WARP-On" /F >nul 2>&1
)

echo Tunnel stopped, watchdog stopped, scheduled tasks removed.
if exist "%DEST%" (
  echo Deleting %DEST% ...
  start "" /min cmd /c "ping -n 3 127.0.0.1 >nul & rmdir /s /q ""%DEST%"""
)
if /I not "%HERE%"=="%DEST%" echo This folder (%HERE%) is the unpacked installer - you can delete it manually.
exit /b 0
