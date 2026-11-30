# Create the simulator's Python virtual environment and install dependencies.
#   powershell -ExecutionPolicy Bypass -File setup_env.ps1            -> .venv inside sim/
#   powershell -ExecutionPolicy Bypass -File setup_env.ps1 -VenvPath C:\venvs\golfsim
# Windows limits paths to 260 characters unless long paths are enabled. If the
# project sits in a deep folder, pass a short -VenvPath.
param([string]$VenvPath = (Join-Path $PSScriptRoot ".venv"))

python -m venv $VenvPath
if (-not $?) { Write-Error "venv creation failed (path too long? use -VenvPath)"; exit 1 }
& (Join-Path $VenvPath "Scripts\python.exe") -m pip install -q -r (Join-Path $PSScriptRoot "requirements.txt")
& (Join-Path $VenvPath "Scripts\python.exe") -c "import numpy, scipy, matplotlib, pytest; print('environment OK')"
Write-Host "Activate with:  $VenvPath\Scripts\Activate.ps1"
