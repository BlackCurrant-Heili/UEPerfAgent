<#
.SYNOPSIS
  Example: run a basic live read-only diagnosis on an installed UEPerfAgent project.

.EXAMPLE
  .\diagnose_basic.ps1 -ProjectPath "G:\MyProjects\MyGame" -TargetFps 60
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectPath,
    [int]$TargetFps = 60
)

$tools = Join-Path $ProjectPath "ueperfagent\stage21_2"
$out = Join-Path $ProjectPath "Saved\UEPerfAgent\runs"

if (-not (Test-Path (Join-Path $tools "run_taagent_diagnostic.py"))) {
    throw "UEPerfAgent not installed under $ProjectPath (run install.ps1 first)"
}

Write-Host "== UEPerfAgent basic diagnosis (target ${TargetFps} FPS) =="
python (Join-Path $tools "run_taagent_diagnostic.py") `
    --task full_diagnosis --mode live `
    --csv-seconds 3 --insights-seconds 6 `
    --target-fps $TargetFps `
    --output-base $out

if ($LASTEXITCODE -ne 0) {
    Write-Host "diagnosis finished with exit code $LASTEXITCODE (partial/failed)."
    exit $LASTEXITCODE
}
Write-Host "diagnosis complete. reports under $out"
