@echo off
setlocal DisableDelayedExpansion
title Hudoor - LIVE
if not exist "%~dp0live.py" (
    echo Extract the entire ZIP to a new folder before running Hudoor.
    pause
    exit /b 1
)
set "PROJECT=%LOCALAPPDATA%\Hudoor\Desktop\Live"
if not "%~1"=="" set "PROJECT=%~f1"
if exist "%PROJECT%\hudoor\app\main.py" set "PROJECT=%PROJECT%\hudoor"
set "PYBIN="
if exist "%PROJECT%\.venv\Scripts\python.exe" set "PYBIN=%PROJECT%\.venv\Scripts\python.exe"
if exist "%~dp0.venv-live\Scripts\python.exe" set "PYBIN=%~dp0.venv-live\Scripts\python.exe"
for %%V in (313 312 311 314) do if not defined PYBIN if exist "%LocalAppData%\Programs\Python\Python%%V\python.exe" set "PYBIN=%LocalAppData%\Programs\Python\Python%%V\python.exe"
for %%V in (313 312 311 314) do if not defined PYBIN if exist "%ProgramFiles%\Python%%V\python.exe" set "PYBIN=%ProgramFiles%\Python%%V\python.exe"
if defined PYBIN goto found
where.exe py.exe >nul 2>&1
if not errorlevel 1 goto usepy
python.exe -I -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if errorlevel 1 goto nopython
set "PYBIN=python.exe"
:found
if "%~1"=="" (
    "%PYBIN%" -I "%~dp0live.py"
) else (
    "%PYBIN%" -I "%~dp0live.py" "%~f1"
)
goto finish
:usepy
if "%~1"=="" (
    py.exe -3 -I "%~dp0live.py"
) else (
    py.exe -3 -I "%~dp0live.py" "%~f1"
)
goto finish
:nopython
echo Python 3.11 or newer is required. Install Python 3.13 and run again.
pause
exit /b 1
:finish
if not errorlevel 1 exit /b 0
echo See the message above and READ_ME_AR.txt.
pause
exit /b 1
