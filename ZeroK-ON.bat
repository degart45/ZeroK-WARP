@echo off
chcp 65001 >nul
setlocal
for %%I in ("%~dp0.") do set "ROOT=%%~fI"
set "PYTHONUTF8=1"
if not exist "%ROOT%\sing-box\config.json" (
  echo Zero-K WARP is not installed yet. Run Install.bat first.
  if /I not "%~1"=="nopause" pause
  exit /b 1
)
%SystemRoot%\System32\schtasks.exe /Run /TN "ZeroK-WARP-On" >nul 2>&1
if errorlevel 1 (
  echo ERROR: could not start task ZeroK-WARP-On. Run Install.bat as administrator.
  if /I not "%~1"=="nopause" pause
  exit /b 1
)
echo Starting Zero-K WARP tunnel (watchdog will pick a working method)...
"%ROOT%\python\python.exe" "%ROOT%\scripts\wait_state.py" "%ROOT%" up 120
set "UP=%errorlevel%"
echo.
if not "%UP%"=="0" (
  echo Tunnel is not ready yet. The watchdog keeps trying in the background.
  echo Where to look: %ROOT%\logs\zerok.log
  echo.
  if /I not "%~1"=="nopause" pause
  exit /b 1
)
echo Zero-K WARP tunnel is ON.
echo.
echo === Connection check via WARP ===
"%ROOT%\python\python.exe" "%ROOT%\scripts\check.py"
echo.
if /I not "%~1"=="nopause" pause
exit /b 0
