@echo off
cd /d "%~dp0"

if "%~1"=="bot" (
  ".venv\Scripts\python.exe" -m app.bot
  exit /b
)
if "%~1"=="web" (
  ".venv\Scripts\python.exe" -m app.web
  exit /b
)

if not exist ".venv\Scripts\python.exe" (
  echo Net .venv. Snachala postav zavisimosti, sm. README.
  pause
  exit /b 1
)

start "insta-saves bot" cmd /k call "%~dp0start.bat" bot
start "insta-saves site" cmd /k call "%~dp0start.bat" web
ping -n 3 127.0.0.1 >nul
start "" "http://127.0.0.1:8000"
