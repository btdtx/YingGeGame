@echo off
setlocal
cd /d "%~dp0"
title Drumbeat M0 - Gesture Mode

rem ASCII-only on purpose: see launcher notes. Gesture mode adds
rem camera + MediaPipe on top of the keyboard build.

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0drumbeat-m0\.venv\Scripts\python.exe" set "PY=%~dp0drumbeat-m0\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0..\.venv\Scripts\python.exe" set "PY=%~dp0..\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0..\..\.venv\Scripts\python.exe" set "PY=%~dp0..\..\.venv\Scripts\python.exe"
if not defined PY goto NOPY

echo [1/3] python : %PY%
"%PY%" -c "import pygame, cv2, mediapipe" >nul 2>&1
if errorlevel 1 goto NODEP

echo [2/3] camera model : drumbeat-m0\models\hand_landmarker.task
if not exist "%~dp0drumbeat-m0\models\hand_landmarker.task" echo         [WARN] model missing, gesture mode will fail to start

echo [3/3] launching gesture mode ...
echo.
echo   right hand right  = walk right
echo   left  hand left   = walk left
echo   hands back center = stop
echo   both up  = jump        both down = crouch
echo   one fist = attack      both fists = finisher
echo   in game: F1 diag  F4 beat hint  F5 toggle gesture  F6 recenter
echo.
cd /d "%~dp0drumbeat-m0"
"%PY%" run.py --pose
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
echo     .venv\Scripts\python.exe -m pip install -r requirements-pose.txt
echo.
pause
exit /b 1

:NODEP
echo.
echo [ERROR] .venv exists but pygame / cv2 / mediapipe is missing.
echo.
echo Fix:
echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
echo     .venv\Scripts\python.exe -m pip install -r requirements-pose.txt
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
