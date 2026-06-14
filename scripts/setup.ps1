$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "=== Face Locking setup ===" -ForegroundColor Cyan

Write-Host "`n[1/3] Python dependencies..."
Set-Location $Root
python -m pip install -r requirements.txt

Write-Host "`n[2/3] Node backend dependencies..."
Set-Location (Join-Path $Root "backend")
npm install

Write-Host "`n[3/3] Verifying installation..."
Set-Location $Root
python (Join-Path $Root "scripts/verify_setup.py")

Write-Host "`nSetup complete." -ForegroundColor Green
Write-Host "Next:"
Write-Host "  1. scripts/start-backend.ps1"
Write-Host "  2. python src/enroll.py --name raphael --samples 20"
Write-Host "  3. scripts/start-vision.ps1 -Name raphael -Mirror"
Write-Host "  4. Open http://localhost:8080/"
Write-Host "  5. Session logs: data/logs/"
