@echo off
chcp 65001 >nul
setlocal EnableExtensions
for %%I in ("%~dp0.") do set "SRC=%%~fI"
set "DEST=C:\ZeroK-WARP"
set "PYTHONUTF8=1"

net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Requesting administrator rights...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

if not exist "%DEST%\logs" mkdir "%DEST%\logs"
echo [%date% %time%] Install started from "%SRC%" to "%DEST%" >> "%DEST%\logs\zerok.log"

if /I not "%SRC%"=="%DEST%" (
  echo Copying files to %DEST% ...
  robocopy "%SRC%" "%DEST%" /E /XD logs state __pycache__ /XF config.json config.wg.json run-config.json wg.json /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >> "%DEST%\logs\zerok.log" 2>&1
  if errorlevel 8 (
    echo ERROR: could not copy files to %DEST%. See %DEST%\logs\zerok.log
    if /I not "%~1"=="nopause" pause
    exit /b 1
  )
)

echo Stopping old ZeroK-WARP processes of this folder...
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%DEST%\bin\stop-ours.ps1" -Root "%DEST%" >nul 2>&1
%SystemRoot%\System32\ping.exe -n 2 127.0.0.1 >nul

echo Installing scheduled tasks...
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%DEST%\bin\install-tasks.ps1" -Root "%DEST%" >> "%DEST%\logs\zerok.log" 2>&1
if errorlevel 1 (
  echo ERROR: could not create scheduled tasks. See %DEST%\logs\zerok.log
  if /I not "%~1"=="nopause" pause
  exit /b 1
)

if exist "%DEST%\sing-box\config.json" del /q "%DEST%\sing-box\config.json" >nul 2>&1
"%DEST%\python\python.exe" "%DEST%\bin\gen-config.py" "%DEST%" >> "%DEST%\logs\zerok.log" 2>&1

if exist "%DEST%\usque\config.json" goto have_profile
echo Registering a new Cloudflare WARP profile for this computer...
"%DEST%\usque\usque.exe" register -a -n "ZeroK-%COMPUTERNAME%" -c "%DEST%\usque\config.json" >> "%DEST%\logs\zerok.log" 2>&1
if exist "%DEST%\usque\config.json" goto have_profile
echo Registration did not succeed, retrying once...
%SystemRoot%\System32\ping.exe -n 6 127.0.0.1 >nul
"%DEST%\usque\usque.exe" register -a -n "ZeroK-%COMPUTERNAME%" -c "%DEST%\usque\config.json" >> "%DEST%\logs\zerok.log" 2>&1
if exist "%DEST%\usque\config.json" goto have_profile
echo ERROR: WARP registration failed ^(Cloudflare rate limit or no internet^).
echo Wait 5-10 minutes and run Install.bat again. See %DEST%\logs\zerok.log
if /I not "%~1"=="nopause" pause
exit /b 1
:have_profile

if not exist "%DEST%\usque\wg.json" (
  echo Registering a backup WireGuard WARP profile for this computer...
  "%DEST%\python\python.exe" "%DEST%\bin\wg-register.py" "%DEST%" >> "%DEST%\logs\zerok.log" 2>&1
  if not exist "%DEST%\usque\wg.json" echo WARNING: WireGuard fallback profile was not created now; it will be retried automatically when needed. >> "%DEST%\logs\zerok.log"
)

echo Starting the tunnel and checking the connection...
call "%DEST%\ZeroK-ON.bat" nopause
echo.
echo Installation complete. Folder: %DEST%
echo Use %DEST%\ZeroK-ON.bat and %DEST%\ZeroK-OFF.bat every day.
echo The tunnel guard starts automatically at Windows logon.
echo Tasks: ZeroK-WARP-On, ZeroK-WARP-Off, ZeroK-WARP-Guard.
echo Logs: %DEST%\logs\zerok.log
if /I not "%~1"=="nopause" pause
exit /b 0
