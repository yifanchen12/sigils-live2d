@echo off
cd /d "%~dp0"
if not exist models\index.json (
  echo [x] models\index.json 不存在，先跑 build_rig.py
  pause
  exit /b 1
)
start "" http://127.0.0.1:8765/index.html
python -m http.server 8765 --bind 127.0.0.1
