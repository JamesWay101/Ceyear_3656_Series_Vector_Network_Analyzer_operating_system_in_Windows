$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$runningApp = Get-Process -Name "3656VNAController" -ErrorAction SilentlyContinue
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
  --name 3656VNAController `
  --hidden-import pyvisa `
  --paths "$projectRoot" `
  "run_vna_controller.py"

if ($LASTEXITCODE -ne 0) {
  throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host "Build complete: $projectRoot\dist\3656VNAController.exe"
