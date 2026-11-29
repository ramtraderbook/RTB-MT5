@echo off
cd /d <REPO>\frontend
call npm run build > "..\openspec\changes\close-priority-backlog-1-6\verification-evidence\frontend-build.txt" 2>&1
set EXIT_CODE=%ERRORLEVEL%
> "..\openspec\changes\close-priority-backlog-1-6\verification-evidence\frontend-build.exit" echo %EXIT_CODE%
exit /b %EXIT_CODE%
