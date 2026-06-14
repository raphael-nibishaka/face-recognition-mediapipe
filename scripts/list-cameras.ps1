$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "Scanning USB cameras..." -ForegroundColor Cyan
python -c "import sys; sys.path.insert(0, 'src'); from camera_utils import format_camera_list; print(format_camera_list())"
