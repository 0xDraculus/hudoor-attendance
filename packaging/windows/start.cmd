@echo off
setlocal DisableDelayedExpansion
title Hudoor - LIVE v2
rem Self-contained Windows launcher for the Hudoor LIVE v2 Python ZIP application.
rem The ZIP archive following the batch program contains __main__.py and the unmodified release ZIP.
rem This installs the app under LOCALAPPDATA and runs live.py locally. No elevation needed.
echo Hudoor LIVE v2 - starting the local attendance application...
set "PYBIN="
set "PROFILEDIR=%LOCALAPPDATA%\Hudoor\Desktop\Live"
if not "%~1"=="" set "PROFILEDIR=%~f1"
if exist "%PROFILEDIR%\hudoor\app\main.py" set "PROFILEDIR=%PROFILEDIR%\hudoor"
if exist "%PROFILEDIR%\.venv\Scripts\python.exe" set "PYBIN=%PROFILEDIR%\.venv\Scripts\python.exe"
for %%V in (313 312 311 314) do if not defined PYBIN if exist "%LocalAppData%\Programs\Python\Python%%V\python.exe" set "PYBIN=%LocalAppData%\Programs\Python\Python%%V\python.exe"
for %%V in (313 312 311 314) do if not defined PYBIN if exist "%ProgramFiles%\Python%%V\python.exe" set "PYBIN=%ProgramFiles%\Python%%V\python.exe"
if defined PYBIN goto found
where.exe py.exe >nul 2>&1
if not errorlevel 1 goto usepy
python.exe -I -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if errorlevel 1 goto nopython
set "PYBIN=python.exe"
:found
"%PYBIN%" -I "%~f0" "%~1"
goto finish
:usepy
py.exe -3 -I "%~f0" "%~1"
goto finish
:nopython
echo Python 3.11 or newer is required. Install Python 3.13 and try again.
pause
exit /b 1
:finish
if not errorlevel 1 exit /b 0
echo Hudoor could not start. Review the message above. Do not share passwords or .env.
pause
exit /b 1
