@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "backend\.venv\Scripts\python.exe" (
  echo ERROR: Run setup.bat first.
  exit /b 1
)
if not exist "frontend\node_modules\vite\bin\vite.js" (
  echo ERROR: Run setup.bat first.
  exit /b 1
)
"backend\.venv\Scripts\python.exe" scripts\start_local.py
exit /b %ERRORLEVEL%
