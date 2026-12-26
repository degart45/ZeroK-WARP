@echo off
chcp 65001 >nul
setlocal EnableExtensions
for %%I in ("%~dp0.") do set "ROOT=%%~fI"
set "PYTHONUTF8=1"

net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting administrator rights...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"
echo [%date% %time%] Install started in "%ROOT%" >> "%ROOT%\logs\zerok.log"
echo Installing Zero-K WARP in its own folder: %ROOT%
echo Nothing is copied to another folder. Scheduled tasks will point to this folder.

echo Stopping this folder's old ZeroK-WARP process (if any)...
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\bin\stop-ours.ps1" -Root "%ROOT%" >nul 2>&1
%SystemRoot%\System32\ping.exe -n 2 127.0.0.1 >nul

echo Installing scheduled tasks...
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\bin\install-tasks.ps1" -Root "%ROOT%" >> "%ROOT%\logs\zerok.log" 2>&1
if errorlevel 1 (
  echo ERROR: could not create scheduled tasks. See %ROOT%\logs\zerok.log
  if /I not "%~1"=="nopause" pause
  exit /b 1
)

if exist "%ROOT%\sing-box\config.json" del /q "%ROOT%\sing-box\config.json" >nul 2>&1
"%ROOT%\python\python.exe" "%ROOT%\bin\gen-config.py" "%ROOT%" >> "%ROOT%\logs\zerok.log" 2>&1

if exist "%ROOT%\usque\config.json" goto have_profile
echo Registering a new Cloudflare WARP profile for this computer...
"%ROOT%\usque\usque.exe" register -a -n "ZeroK-%COMPUTERNAME%" -c "%ROOT%\usque\config.json" >> "%ROOT%\logs\zerok.log" 2>&1
if exist "%ROOT%\usque\config.json" goto have_profile
echo Registration did not succeed, retrying once...
%SystemRoot%\System32\ping.exe -n 6 127.0.0.1 >nul
"%ROOT%\usque\usque.exe" register -a -n "ZeroK-%COMPUTERNAME%" -c "%ROOT%\usque\config.json" >> "%ROOT%\logs\zerok.log" 2>&1
if exist "%ROOT%\usque\config.json" goto have_profile
echo ERROR: WARP registration failed ^(Cloudflare rate limit or no internet^).
echo Wait 5-10 minutes and run Install.bat again. See %ROOT%\logs\zerok.log
if /I not "%~1"=="nopause" pause
exit /b 1
:have_profile

if not exist "%ROOT%\usque\wg.json" (
  echo Registering a backup WireGuard WARP profile for this computer...
  "%ROOT%\python\python.exe" "%ROOT%\bin\wg-register.py" "%ROOT%" >> "%ROOT%\logs\zerok.log" 2>&1
  if not exist "%ROOT%\usque\wg.json" echo WARNING: WireGuard fallback profile was not created now; it will be retried automatically when needed. >> "%ROOT%\logs\zerok.log"
)

echo Starting the tunnel and checking the connection...
call "%ROOT%\ZeroK-ON.bat" nopause
echo.
echo Installation complete. Folder: %ROOT%
echo Do NOT move or delete this folder: scheduled tasks point to this path.
echo To move to another folder: unpack the archive there and run Install.bat again.
echo Daily use: ZeroK-WARP-service.bat (menu) or ZeroK-ON.bat / ZeroK-OFF.bat.
echo Tasks: ZeroK-WARP-On, ZeroK-WARP-Off, ZeroK-WARP-Guard.
echo Logs: %ROOT%\logs\zerok.log
if /I not "%~1"=="nopause" pause
exit /b 0
