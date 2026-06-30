$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$appName = "3656VNAController_V5"
$oldAppName = "3656VNAController", "3656VNAController_V4"
$processNames = @($appName) + $oldAppName

$runningApp = Get-Process -Name $processNames -ErrorAction SilentlyContinue
if ($runningApp) {
  $runningApp | Stop-Process -Force
  Start-Sleep -Seconds 1
}

python --version
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m PyInstaller `
  --noconfirm `
  --onefile `
  --windowed `
  --name $appName `
  --hidden-import pyvisa `
  --paths "$projectRoot" `
  "run_vna_controller.py"

if ($LASTEXITCODE -ne 0) {
  throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host "Build complete: $projectRoot\dist\$appName.exe"
