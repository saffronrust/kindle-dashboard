@echo off
taskkill /F /IM pythonw.exe >nul 2>&1
wscript.exe "%~dp0start_silent.vbs"
echo Kindle Dashboard server restarted silently.
