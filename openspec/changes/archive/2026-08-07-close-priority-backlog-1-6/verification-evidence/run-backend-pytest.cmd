@echo off
cd /d C:\Users\Administrator\Desktop\RTB-MT5
.venv\Scripts\python.exe -m pytest -q > "openspec\changes\close-priority-backlog-1-6\verification-evidence\backend-pytest.txt" 2>&1
set EXIT_CODE=%ERRORLEVEL%
> "openspec\changes\close-priority-backlog-1-6\verification-evidence\backend-pytest.exit" echo %EXIT_CODE%
exit /b %EXIT_CODE%
