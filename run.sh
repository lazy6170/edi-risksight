#!/bin/sh
# RiskSight / EDI app: run ./run.sh to start the server.
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || python3 -m venv .venv || { echo "Could not create .venv (is python3 installed?)"; exit 1; }
.venv/bin/python -m pip install -r requirements.txt || { echo "Installing the requirements failed. Read the error above."; exit 1; }
[ -f .env ] || cp .env.example .env
mkdir -p data
echo "Starting the server. Keep this terminal open and visit http://localhost:8000"
exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
