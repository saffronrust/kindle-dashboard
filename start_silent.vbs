Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\saffr\.gemini\antigravity\scratch\kindle-dashboard"
WshShell.Run """C:\Users\saffr\.gemini\antigravity\scratch\kindle-dashboard\.venv\Scripts\pythonw.exe"" server.py --port 8080 --refresh 15", 0, False
