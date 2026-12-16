#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v ffmpeg >/dev/null 2>&1; then echo 'WARNING: ffmpeg is missing; install it to enroll voice recordings'; fi
if [ ! -d .venv ]; then python3 -m venv .venv; fi
. .venv/bin/activate
pip install -r requirements.txt
if [ ! -f .env ]; then cp .env.example .env; fi
exec uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
