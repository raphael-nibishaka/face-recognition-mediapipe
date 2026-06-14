param(
    [string]$PcIp = "",
    [string]$WifiName = "",
    [string]$WifiPassword = ""
)

$Root = Split-Path -Parent $PSScriptRoot

if (-not $WifiName) {
    $WifiName = (Get-NetConnectionProfile | Where-Object {
        $_.IPv4Connectivity -eq "Internet" -or $_.IPv4Connectivity -eq "LocalNetwork"
    } | Select-Object -First 1).Name
}

if (-not $PcIp) {
    $PcIp = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
        $_.IPAddress -notlike "127.*" -and $_.InterfaceAlias -match "Wi-?Fi|Ethernet"
    } | Select-Object -First 1).IPAddress
}

if (-not $WifiName -or -not $PcIp) {
    Write-Host "Could not detect WiFi name or PC IP. Pass -WifiName and -PcIp manually." -ForegroundColor Red
    exit 1
}

if (-not $WifiPassword) {
    $profileOutput = netsh wlan show profile name="$WifiName" key=clear 2>$null
    $match = $profileOutput | Select-String "Key Content\s+:\s+(.+)$"
    if ($match) {
        $WifiPassword = $match.Matches[0].Groups[1].Value.Trim()
    }
}

if (-not $WifiPassword) {
    Write-Host "Could not read WiFi password. Pass -WifiPassword manually." -ForegroundColor Red
    exit 1
}

function Update-InoNetworkConfig {
    param(
        [string]$InoPath,
        [string]$Wifi,
        [string]$Password,
        [string]$Broker
    )

    if (-not (Test-Path $InoPath)) {
        Write-Host "Skipped (not found): $InoPath" -ForegroundColor Yellow
        return
    }

    $content = Get-Content -Path $InoPath -Raw -Encoding UTF8
    $content = $content -replace '(?m)^const char\* WIFI_SSID = ".*";', "const char* WIFI_SSID = `"$Wifi`";"
    $content = $content -replace '(?m)^const char\* WIFI_PASSWORD = ".*";', "const char* WIFI_PASSWORD = `"$Password`";"
    $content = $content -replace '(?m)^const char\* MQTT_BROKER = ".*";', "const char* MQTT_BROKER = `"$Broker`";"

    Set-Content -Path $InoPath -Value $content -Encoding UTF8 -NoNewline
}

$esp8266Ino = Join-Path $Root "esp8266\face_servo\face_servo.ino"

Update-InoNetworkConfig -InoPath $esp8266Ino -Wifi $WifiName -Password $WifiPassword -Broker $PcIp

Write-Host "Network config synced:" -ForegroundColor Green
Write-Host "  WiFi SSID : $WifiName"
Write-Host "  PC IP     : $PcIp (MQTT broker + dashboard host for ESP8266)"
Write-Host "  Updated   : $esp8266Ino"
Write-Host ""
Write-Host "Upload esp8266/face_servo/face_servo.ino to your board in Arduino IDE." -ForegroundColor Cyan
