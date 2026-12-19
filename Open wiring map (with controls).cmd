@echo off
rem HinksPix wiring map WITH controls (test ports, change settings, fixes, undo).
rem Starts in PRACTICE MODE: nothing is sent to your controllers until you press
rem "Turn on live controls" on the page. Keep this window open while you use it.
rem First run asks for your xLights show folder; to pick a different one later,
rem run:  "Open wiring map (with controls).cmd" --change-folder
title HinksPix wiring map - keep this window open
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
%PY% -I "%~dp0hinkscontrol.py" --practice %*
pause
