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

:menu
cls
echo ============================================================
echo   Zero-K WARP - service menu
echo   Folder: %ROOT%
echo ============================================================
echo   1. Install (Install.bat)
echo   2. WARP-ON
echo   3. WARP-OFF
echo   4. Status check (check all methods, choose the best)
echo   5. Uninstall (Uninstall.bat)
echo   6. Connection check (check.py)
echo   7. Show log (last 30 lines)
echo   0. Exit
echo.
set "SEL="
set /p "SEL=Enter a number and press Enter: "
if not defined SEL goto end
set "SEL=%SEL: =%"
if not defined SEL goto end
if "%SEL%"=="0" goto end
if "%SEL%"=="1" goto do_install
if "%SEL%"=="2" goto do_on
if "%SEL%"=="3" goto do_off
if "%SEL%"=="4" goto do_best
if "%SEL%"=="5" goto do_uninstall
if "%SEL%"=="6" goto do_check
if "%SEL%"=="7" goto do_log
echo.
echo Unknown item: "%SEL%"
goto wait_key

:do_install
echo.
call "%ROOT%\Install.bat" nopause
goto wait_key

:do_on
echo.
if not exist "%ROOT%\ZeroK-ON.bat" (echo ZeroK-ON.bat not found in %ROOT% & goto wait_key)
call "%ROOT%\ZeroK-ON.bat" nopause
goto wait_key

:do_off
echo.
if not exist "%ROOT%\ZeroK-OFF.bat" (echo ZeroK-OFF.bat not found in %ROOT% & goto wait_key)
call "%ROOT%\ZeroK-OFF.bat" nopause
goto wait_key

:do_best
echo.
if not exist "%ROOT%\bin\watchdog.py" (echo Not installed. Run Install first. & goto wait_key)
echo Stopping the watchdog and checking all bypass methods...
%SystemRoot%\System32\schtasks.exe /End /TN "ZeroK-WARP-On" >nul 2>&1
%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\bin\stop-ours.ps1" -Root "%ROOT%" >nul 2>&1
%SystemRoot%\System32\ping.exe -n 2 127.0.0.1 >nul
"%ROOT%\python\python.exe" "%ROOT%\bin\watchdog.py" best
goto wait_key

:do_uninstall
echo.
if not exist "%ROOT%\Uninstall.bat" (echo Uninstall.bat not found in %ROOT% & goto wait_key)
call "%ROOT%\Uninstall.bat" nopause
echo.
echo Press any key to continue...
pause >nul
echo The folder %ROOT% is being deleted now. Menu closed.
goto end

:do_check
echo.
if not exist "%ROOT%\scripts\check.py" (echo Not installed. Run Install first. & goto wait_key)
"%ROOT%\python\python.exe" "%ROOT%\scripts\check.py"
goto wait_key

:do_log
echo.
if exist "%ROOT%\logs\zerok.log" (
  %SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -Command "Get-Content -Tail 30 -Encoding UTF8 -LiteralPath '%ROOT%\logs\zerok.log'"
) else (
  echo Log not found: %ROOT%\logs\zerok.log
)
goto wait_key

:wait_key
echo.
echo Press any key to continue...
pause >nul
goto menu

:end
exit /b 0
