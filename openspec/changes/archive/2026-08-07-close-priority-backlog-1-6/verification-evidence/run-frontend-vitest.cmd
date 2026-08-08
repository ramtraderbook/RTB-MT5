@echo off
cd /d C:\Users\Administrator\Desktop\RTB-MT5\frontend
call npm test > "..\openspec\changes\close-priority-backlog-1-6\verification-evidence\frontend-vitest.txt" 2>&1
set EXIT_CODE=%ERRORLEVEL%
> "..\openspec\changes\close-priority-backlog-1-6\verification-evidence\frontend-vitest.exit" echo %EXIT_CODE%
exit /b %EXIT_CODE%
