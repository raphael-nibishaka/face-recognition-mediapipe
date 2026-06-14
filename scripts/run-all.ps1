# Face Locking — complete startup (backend MUST run before vision node)
#
# Usage:
#   .\scripts\run-all.ps1                         # ESP8266 servo via MQTT (default)
#   .\scripts\run-all.ps1 -UseArduino             # Arduino UNO on COM5 over USB
#   .\scripts\run-all.ps1 -UseArduino -SerialPort COM3

param(
    [string]$Name = "raphael",
    [string]$SerialPort = "COM5",
    [switch]$UseArduino
)

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "  Face Locking — Full System Startup" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

# --- Step 1: Verify Python setup ---
Write-Host "[1/6] Verifying Python setup..." -ForegroundColor Yellow
python scripts/verify_setup.py
if ($LASTEXITCODE -ne 0) { exit 1 }

# --- Step 2: Sync WiFi config for ESP8266 (if used) ---
Write-Host "`n[2/6] Syncing network config for ESP8266..." -ForegroundColor Yellow
& "$PSScriptRoot\sync-network-config.ps1"

# --- Step 3: Start backend + MQTT broker ---
Write-Host "`n[3/6] Starting backend + MQTT broker..." -ForegroundColor Yellow
$backendUp = $false
try {
    $health = Invoke-WebRequest -Uri "http://localhost:8080/health" -UseBasicParsing -TimeoutSec 2
    if ($health.StatusCode -eq 200) { $backendUp = $true }
} catch {}

if (-not $backendUp) {
    Write-Host "  Opening backend in new window (keep it open)..." -ForegroundColor Gray
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root'; .\scripts\start-backend.ps1"

    Write-Host "  Waiting for backend..." -ForegroundColor Gray
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        try {
            $health = Invoke-WebRequest -Uri "http://localhost:8080/health" -UseBasicParsing -TimeoutSec 2
            if ($health.StatusCode -eq 200) {
                $backendUp = $true
                break
            }
        } catch {}
    }
}

if (-not $backendUp) {
    Write-Host "  ERROR: Backend did not start. Run manually: .\scripts\start-backend.ps1" -ForegroundColor Red
    exit 1
}
Write-Host "  Backend OK: http://localhost:8080" -ForegroundColor Green

# --- Step 4: Test MQTT ---
Write-Host "`n[4/6] Testing MQTT broker..." -ForegroundColor Yellow
python -c "import paho.mqtt.client as mqtt; c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2); c.connect('localhost',1883,60); c.disconnect(); print('  MQTT broker OK')"
if ($LASTEXITCODE -ne 0) {
    Write-Host "  ERROR: MQTT broker not reachable on port 1883" -ForegroundColor Red
    exit 1
}

# --- Step 5: Camera check ---
Write-Host "`n[5/6] Checking external camera (index 1)..." -ForegroundColor Yellow
python -c "import sys; sys.path.insert(0,'src'); from camera_utils import format_camera_list; print(format_camera_list())"

# --- Step 6: Start vision node ---
Write-Host "`n[6/6] Starting vision node..." -ForegroundColor Yellow
Write-Host "  Camera : index 1 (FalkonEye USB external)" -ForegroundColor Gray
Write-Host "  Speaker: $Name" -ForegroundColor Gray
if ($UseArduino) {
    Write-Host "  Servo  : USB serial $SerialPort (Arduino UNO) + MQTT dashboard" -ForegroundColor Gray
} else {
    Write-Host "  Servo  : MQTT -> ESP8266 (WiFi, topic vision/retinators/servo)" -ForegroundColor Gray
}
Write-Host "  Dashboard: http://localhost:8080" -ForegroundColor Gray
Write-Host "  Press q in the Face Locking window to quit.`n" -ForegroundColor Gray

$visionArgs = @(
    "src/vision_node.py",
    "--name", $Name,
    "--camera-index", "1",
    "--mqtt-broker", "localhost",
    "--mqtt-team", "retinators"
)
if ($UseArduino -and $SerialPort) {
    $visionArgs += @("--serial-port", $SerialPort)
}

python @visionArgs
