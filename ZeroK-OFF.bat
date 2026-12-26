@echo off
chcp 65001 >nul
setlocal
for %%I in ("%~dp0.") do set "ROOT=%%~fI"
set "PYTHONUTF8=1"
%SystemRoot%\System32\schtasks.exe /Run /TN "ZeroK-Bypass-Off" >nul 2>&1
if errorlevel 1 (
  echo ERROR: could not start task ZeroK-Bypass-Off. Run Install.bat as administrator.
  if /I not "%~1"=="nopause" pause
  exit /b 1
)
"%ROOT%\python\python.exe" "%ROOT%\scripts\wait_state.py" "%ROOT%" off 30
if errorlevel 1 (
  echo Tunnel did not stop in time. See %ROOT%\logs\zerok.log
  if /I not "%~1"=="nopause" pause
  exit /b 1
)
echo Zero-K WARP tunnel is OFF. Normal internet is direct again.
if /I not "%~1"=="nopause" pause
exit /b 0
