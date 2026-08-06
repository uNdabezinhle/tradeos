# Full partner demo stack: API + Celery worker + Beat (Windows).
# Prefer this over runserver-only so scheduled ticks work.
#
# Usage:
#   .\scripts\dev_demo.ps1
#   .\scripts\dev_demo.ps1 -Docker   # use docker compose instead

param(
    [switch]$Docker
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if ($Docker) {
    Write-Host "Starting docker compose (api + worker + beat + db + redis)..."
    if (-not $env:CREDENTIAL_KEY) {
        $env:CREDENTIAL_KEY = (python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
        Write-Host "Generated CREDENTIAL_KEY for this session (export it to keep credentials)."
    }
    docker compose up --build
    exit $LASTEXITCODE
}

if (-not (Test-Path .\.venv\Scripts\Activate.ps1)) {
    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r backend\requirements.txt
} else {
    .\.venv\Scripts\Activate.ps1
}

Set-Location backend
python manage.py migrate --noinput

# Ensure beat is not stuck paused from a prior kill-switch drill
python manage.py pause_beat --resume 2>$null

Write-Host ""
Write-Host "=== TRADΞOS partner demo ==="
Write-Host "API:     http://127.0.0.1:8000"
Write-Host "Health:  http://127.0.0.1:8000/api/v1/ops/health/"
Write-Host "Demo:    http://127.0.0.1:8000/api/v1/ops/demo-status/"
Write-Host "Flutter: flutter run -d chrome --dart-define=TRADEOS_API=http://127.0.0.1:8000"
Write-Host "Smoke:   python ..\scripts\smoke_api.py"
Write-Host "Staging: python ..\scripts\staging_smoke.py"
Write-Host ""
Write-Host "Starting API + worker + beat (three processes)..."
Write-Host "Close this window or Ctrl+C to stop (stop child windows manually if needed)."
Write-Host ""

$env:CELERY_TASK_ALWAYS_EAGER = "False"
$py = (Get-Command python).Source

# Worker + beat in separate windows so logs stay readable
Start-Process -FilePath $py -ArgumentList "-m","celery","-A","config","worker","-l","info" -WorkingDirectory (Get-Location)
Start-Sleep -Seconds 1
Start-Process -FilePath $py -ArgumentList "-m","celery","-A","config","beat","-l","info" -WorkingDirectory (Get-Location)
Start-Sleep -Seconds 1

# API in foreground
python manage.py runserver 0.0.0.0:8000
