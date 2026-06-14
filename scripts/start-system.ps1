param(
    [string]$Name = "raphael",
    [int]$CameraIndex = 1,
    [string]$SerialPort = "",
    [switch]$UseSerial,
    [switch]$NoMirror
)

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "`n=== Face Locking — full system start ===" -ForegroundColor Cyan

Write-Host "`n[1/5] Verifying setup..." -ForegroundColor Yellow
python scripts/verify_setup.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "Setup verification failed. Fix issues above first." -ForegroundColor Red
    exit 1
}

Write-Host "`n[2/5] Syncing WiFi + MQTT config for ESP8266..." -ForegroundColor Yellow
& "$PSScriptRoot\sync-network-config.ps1"

Write-Host "`n[3/5] Allowing MQTT through Windows Firewall..." -ForegroundColor Yellow
& "$PSScriptRoot\allow-mqtt-firewall.ps1"

Write-Host "`n[4/5] Listing cameras..." -ForegroundColor Yellow
& "$PSScriptRoot\list-cameras.ps1"

Write-Host "`n[5/5] Starting backend (new window) + vision node..." -ForegroundColor Yellow

$backendRunning = $false
try {
    $health = Invoke-WebRequest -Uri "http://localhost:8080/health" -UseBasicParsing -TimeoutSec 2
    if ($health.StatusCode -eq 200) { $backendRunning = $true }
} catch {}

if (-not $backendRunning) {
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root'; .\scripts\start-backend.ps1"
    Start-Sleep -Seconds 4
} else {
    Write-Host "Backend already running at http://localhost:8080" -ForegroundColor Green
}

$visionArgs = @("-Name", $Name, "-CameraIndex", $CameraIndex)
if (-not $NoMirror) { $visionArgs += "-Mirror" }
if ($UseSerial -and $SerialPort) {
    $visionArgs += "-SerialPort"; $visionArgs += $SerialPort
}

& "$PSScriptRoot\start-vision.ps1" @visionArgs
