$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Warning 'FFmpeg missing. Install it before recording and enrolling voices.'
}
if (-not (Test-Path '.venv')) { py -3.11 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path '.env')) { Copy-Item .env.example .env }
Write-Host 'Open http://127.0.0.1:8000 after startup'
& .\.venv\Scripts\python.exe -m uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
