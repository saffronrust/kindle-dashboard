@echo off
cd /d "%~dp0"
echo Starting Kindle Voyage Desk Dashboard...
".venv\Scripts\python.exe" server.py --port 8080 --refresh 15
pause
