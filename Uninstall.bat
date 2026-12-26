@echo off
chcp 65001 >nul
setlocal
for %%I in ("%~dp0.") do set "HERE=%%~fI"

net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting administrator rights...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

echo Stopping Zero-K WARP watchdog and tunnel in %HERE% ...
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%HERE%\bin\stop-ours.ps1" -Root "%HERE%" >nul 2>&1
%SystemRoot%\System32\ping.exe -n 2 127.0.0.1 >nul

echo Removing scheduled tasks of this folder...
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%HERE%\bin\remove-tasks.ps1" -Root "%HERE%" >nul 2>&1

rem Remove the Wintun adapter only if no other ZeroK-WARP install remains.
%SystemRoot%\System32\schtasks.exe /Query /TN "ZeroK-WARP-On" >nul 2>&1
if errorlevel 1 (
  %SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%HERE%\bin\cleanup-wintun.ps1" -Name "ZeroK-WARP" >nul 2>&1
)

echo Tunnel stopped, watchdog stopped, scheduled tasks of this folder removed.
echo Deleting this folder: %HERE%
start "" /min cmd /c "ping -n 3 127.0.0.1 >nul & rmdir /s /q ""%HERE%"""
if /I not "%~1"=="nopause" pause
exit /b 0
