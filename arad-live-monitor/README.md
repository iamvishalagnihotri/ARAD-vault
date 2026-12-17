# ARAD Live Monitor (Vault Mini-Project)

Standalone live monitoring & interactive testing UI integrated over `C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework` (zero edits to ARAD).

## Run

Double-click **`start-monitor.bat`** (opens `http://127.0.0.1:5175` automatically) or run:

```powershell
uv --directory "C:\sasivan\Project\ARAD\ARAD-Control-Plane-Rework\api" run uvicorn --app-dir "C:\sasivan\Project\ARAD\ARAD vault\arad-live-monitor" server:app --port 5175
```

Open **`http://127.0.0.1:5175`**.
