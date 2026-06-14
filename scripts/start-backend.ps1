$Root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $Root "backend")

Write-Host "Starting dashboard + MQTT broker on http://localhost:8080" -ForegroundColor Cyan
npm start
