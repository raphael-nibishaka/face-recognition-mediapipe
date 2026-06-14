param(
    [string]$Name = "raphael",
    [int]$CameraIndex = 1,
    [string]$SerialPort = "",
    [switch]$InvertServo,
    [switch]$Mirror
)

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$argsList = @(
    "src/vision_node.py",
    "--name", $Name,
    "--camera-index", $CameraIndex,
    "--mqtt-broker", "localhost",
    "--mqtt-team", "retinators"
)

if (-not $Mirror) {
    $argsList += "--no-mirror"
}

if ($SerialPort) {
    $argsList += @("--serial-port", $SerialPort)
}

if ($InvertServo) {
    $argsList += "--invert-servo"
}

Write-Host "Starting vision node for '$Name'..." -ForegroundColor Cyan
if ($SerialPort) {
    Write-Host "Arduino serial: $SerialPort"
} else {
    Write-Host "Servo via MQTT -> ESP8266 (flash esp8266/face_servo/face_servo.ino)" -ForegroundColor Cyan
    Write-Host "External camera: index 1 (FalkonEye USB)" -ForegroundColor Cyan
}

python @argsList
