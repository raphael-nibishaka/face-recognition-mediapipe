# Allow inbound MQTT (port 1883) so the ESP8266 can reach the PC broker.
$ruleName = "FaceLocking MQTT Broker 1883"

$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Firewall rule already exists: $ruleName" -ForegroundColor Green
    exit 0
}

Write-Host "Adding firewall rule for TCP port 1883..." -ForegroundColor Cyan
try {
    New-NetFirewallRule `
        -DisplayName $ruleName `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort 1883 `
        -Profile Any | Out-Null
    Write-Host "Done. ESP8266 can now connect to this PC on port 1883." -ForegroundColor Green
} catch {
    Write-Host "Could not add firewall rule (run PowerShell as Administrator):" -ForegroundColor Yellow
    Write-Host $_.Exception.Message -ForegroundColor Yellow
    Write-Host "Manually allow inbound TCP 1883, or use USB serial fallback on COM5." -ForegroundColor Yellow
}
