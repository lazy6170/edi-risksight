@echo off
rem RiskSight / EDI app: double-click this file (or run it from PowerShell) to start the server.
cd /d "%~dp0"
where python >nul 2>nul || ( echo Python was not found. Install Python 3.11, 3.12 or 3.13 from python.org and tick "Add python.exe to PATH". & pause & exit /b 1 )
if not exist .venv\Scripts\python.exe ( python -m venv .venv || ( echo Could not create the .venv folder. & pause & exit /b 1 ) )
.venv\Scripts\python.exe -m pip install -r requirements.txt || ( echo. & echo Installing the requirements failed. Read the error above. Python 3.11 to 3.13 is recommended. & pause & exit /b 1 )
if not exist .env copy .env.example .env >nul
if not exist data mkdir data
rem Open the browser only once the server answers, so it never shows a page without a server.
start "" /b powershell -NoProfile -ExecutionPolicy Bypass -Command "for($i=0;$i -lt 90;$i++){try{Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/health -TimeoutSec 2 | Out-Null; Start-Process 'http://localhost:8000'; break}catch{Start-Sleep 1}}"
echo.
echo Starting the server. Keep this window open while you use the app: http://localhost:8000
echo.
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
echo.
echo The server stopped. If you see an error above, copy it and ask for help.
pause
