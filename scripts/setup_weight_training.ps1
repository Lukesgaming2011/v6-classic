$ErrorActionPreference = 'Stop'
$trainingRoot = Split-Path -Parent $PSScriptRoot
$trainingEnv = Join-Path $trainingRoot '.venv-training'
if (-not (Test-Path -LiteralPath (Join-Path $trainingEnv 'Scripts\python.exe'))) {
    python -m venv --system-site-packages $trainingEnv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the training environment.' }
}
& (Join-Path $trainingEnv 'Scripts\python.exe') -m pip install -r (Join-Path $trainingRoot 'requirements-training.txt')
if ($LASTEXITCODE -ne 0) { throw 'Training dependency installation failed.' }
