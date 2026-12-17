@echo off
title ARAD Live Monitor (http://127.0.0.1:5175)
echo Starting ARAD Live Monitor on http://127.0.0.1:5175 ...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:5175"
uv --directory "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api" run uvicorn --app-dir "%~dp0." server:app --port 5175
pause
