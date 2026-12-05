@echo off
setlocal
cd /d "%~dp0"
title Drumbeat M0

rem ASCII-only on purpose: cmd.exe reads .bat with the active OEM codepage.
rem Any non-ASCII byte here can shift line offsets and produce garbage commands.

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0drumbeat-m0\.venv\Scripts\python.exe" set "PY=%~dp0drumbeat-m0\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0..\..\.venv\Scripts\python.exe" set "PY=%~dp0..\..\.venv\Scripts\python.exe"
if not defined PY goto NOPY

echo [1/2] python : %PY%
"%PY%" -c "import pygame, numpy" >nul 2>&1
if errorlevel 1 goto NODEP

echo [2/2] launching game ...
cd /d "%~dp0drumbeat-m0"
"%PY%" run.py
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" goto FAILED
exit /b 0

:NOPY
echo.
echo [ERROR] .venv not found. Expected one of:
echo     .venv\Scripts\python.exe
echo     drumbeat-m0\.venv\Scripts\python.exe
echo.
echo Fix:
echo     python -m venv .venv
echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
exit /b 1

:NODEP
echo.
echo [ERROR] .venv exists but pygame / numpy is missing.
echo.
echo Fix:
echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
exit /b 1

:FAILED
echo.
echo [FAILED] exit code %CODE%
echo See drumbeat-m0\crash.log for details.
echo.
pause
exit /b %CODE%
