@echo off
rem HinksPix wiring map, LOOK ONLY: reads the controllers (never changes them),
rem writes "HinksPix wiring map.html" in this folder and opens it.
rem First run asks for your xLights show folder; add --change-folder to pick another.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3 is needed. Get it free from https://www.python.org/downloads/
  echo During install, tick "Add python.exe to PATH". Then run this again.
  pause & exit /b
)
%PY% -I "%~dp0hinksmap.py" %*
if errorlevel 1 (pause & exit /b)
start "" "%~dp0HinksPix wiring map.html"
