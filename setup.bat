@echo off
setlocal
cd /d "%~dp0" || exit /b 1

where uv >nul 2>nul
if errorlevel 1 (
  echo ERROR: uv is required. Install it and ensure it is on PATH.
  exit /b 1
)
where node >nul 2>nul
if errorlevel 1 (
  echo ERROR: Node.js 22.12 or newer is required.
  exit /b 1
)
where npm.cmd >nul 2>nul
if errorlevel 1 (
  echo ERROR: npm is required.
  exit /b 1
)
node -e "const [major,minor]=process.versions.node.split('.').map(Number); process.exit(major>22||(major===22&&minor>=12)?0:1)"
if errorlevel 1 (
  echo ERROR: Node.js 22.12 or newer is required.
  exit /b 1
)

if not exist ".env" copy ".env.example" ".env" >nul
if errorlevel 1 exit /b 1

set "UV_CACHE_DIR=%CD%\.cache\uv"
set "UV_PYTHON_INSTALL_DIR=%CD%\.tools\python"
uv sync --project backend --locked --python 3.12 --link-mode copy
if errorlevel 1 exit /b 1

pushd frontend
call npm.cmd ci --cache ..\.cache\npm
set "INSTALL_EXIT=%ERRORLEVEL%"
popd
if not "%INSTALL_EXIT%"=="0" exit /b %INSTALL_EXIT%

echo Setup complete. Run start.bat to launch FactoryTrace AI.
exit /b 0
