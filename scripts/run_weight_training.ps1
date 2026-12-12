param([int]$Steps = 40)
$ErrorActionPreference = 'Stop'
$trainingRoot = Split-Path -Parent $PSScriptRoot
$trainingPython = Join-Path $trainingRoot '.venv-training\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $trainingPython)) { throw 'Run setup_weight_training.ps1 first.' }
if ($Steps -lt 1) { throw 'Steps must be positive.' }
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
$jobFolder = Join-Path $trainingRoot "logs\weight-training\$stamp"
$adapterFolder = Join-Path $trainingRoot "adapters\weight-training-candidate-$stamp"
$null = New-Item -ItemType Directory -Path $jobFolder
$statusPath = Join-Path $jobFolder 'status.json'
$jobState = [ordered]@{ status='preparing'; started_utc=[DateTime]::UtcNow.ToString('o'); steps=$Steps; adapter=$adapterFolder; activated=$false }
function Save-JobState {
    $jobState.updated_utc = [DateTime]::UtcNow.ToString('o')
    $jobState | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $statusPath -Encoding UTF8
}
function Run-TrainingStage([string]$stage, [string[]]$stageArguments) {
    $jobState.status = $stage
    Save-JobState
    $quoted = @('-u') + @($stageArguments | ForEach-Object { '"' + $_ + '"' })
    $stageProcess = Start-Process -FilePath $trainingPython -ArgumentList $quoted -WorkingDirectory $trainingRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $jobFolder "$stage.stdout.log") -RedirectStandardError (Join-Path $jobFolder "$stage.stderr.log")
    # Retain the native handle before exit so Windows can cache the exit code.
    $null = $stageProcess.Handle
    $jobState.process_id = $stageProcess.Id
    Save-JobState
    $stageProcess.WaitForExit()
    $stageProcess.Refresh()
    if ($stageProcess.ExitCode -ne 0) { throw "$stage failed with exit code $($stageProcess.ExitCode). See stage logs." }
}
try {
    Run-TrainingStage 'downloading' @((Join-Path $PSScriptRoot 'prepare_weight_training.py'), '--ranged-download')
    Run-TrainingStage 'preflight' @((Join-Path $PSScriptRoot 'train_weight_adapter.py'), '--check-only')
    Run-TrainingStage 'training-and-evaluation' @((Join-Path $PSScriptRoot 'train_weight_adapter.py'), '--steps', "$Steps", '--output', $adapterFolder)
    $jobState.status = 'completed'
    $jobState.report = Join-Path $adapterFolder 'training-report.json'
    Save-JobState
} catch {
    $jobState.status = 'failed'
    $jobState.error = $_.Exception.Message
    Save-JobState
    throw
}
