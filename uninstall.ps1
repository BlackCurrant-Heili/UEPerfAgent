<#
.SYNOPSIS
  Uninstall UEPerfAgent from a UE project (SAFE - backs up, never deletes).

.DESCRIPTION
  Removes the TAAgentTools plugin, the Python toolchain, and the MCP auto-start
  setting. Existing directories are BACKED UP (renamed to .bak) rather than
  permanently deleted, so user config and historical diagnostic evidence are
  preserved. Does NOT touch levels or assets.

.PARAMETER ProjectPath
  Root of the target UE project. If omitted, auto-detects a single .uproject.

.EXAMPLE
  .\uninstall.ps1 -ProjectPath "G:\MyProjects\BlankProj"
#>
param(
    [Parameter(Mandatory = $false)][string]$ProjectPath
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"

function Resolve-UProject {
    param([string]$Hint)
    if ($Hint) {
        $up = Get-ChildItem -Path $Hint -Filter "*.uproject" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($up) { return $up.FullName }
        throw "No .uproject found under $Hint"
    }
    $candidates = @(Get-ChildItem -Path (Get-Location) -Filter "*.uproject" -ErrorAction SilentlyContinue)
    if ($candidates.Count -eq 1) { return $candidates[0].FullName }
    throw "Specify -ProjectPath explicitly (multiple or no .uproject found)."
}

$uproject = Resolve-UProject $ProjectPath
$ProjectPath = Split-Path $uproject -Parent

Write-Host "== UEPerfAgent uninstall =="
Write-Host "  project: $ProjectPath"

$removed = @()

# 1. back up + remove the plugin directory
$pluginDst = Join-Path $ProjectPath "plugins\TAAgentTools"
if (Test-Path $pluginDst) {
    $bak = "$pluginDst.bak.$Timestamp"
    Rename-Item -Path $pluginDst -NewName (Split-Path $bak -Leaf)
    $removed += $bak
    Write-Host "  plugin backed up -> $bak"
}

# 2. back up + remove the Python toolchain
$toolsDst = Join-Path $ProjectPath "ueperfagent"
if (Test-Path $toolsDst) {
    $bak = "$toolsDst.bak.$Timestamp"
    Rename-Item -Path $toolsDst -NewName (Split-Path $bak -Leaf)
    $removed += $bak
    Write-Host "  tools backed up -> $bak"
}

# 3. disable MCP auto-start (leave the .uproject plugins; they are harmless and
#    shared engine plugins - only the toolset-specific auto-start is removed)
$mcpSettings = Join-Path $ProjectPath "Config\DefaultEditorPerProjectUserSettings.ini"
if (Test-Path $mcpSettings) {
    $cfg = Get-Content $mcpSettings -Raw
    if ($cfg -match "bAutoStartServer") {
        $bak = "$mcpSettings.bak.$Timestamp"
        Copy-Item $mcpSettings $bak -Force
        # remove the bAutoStartServer=True line (keep the rest of the user settings)
        $newCfg = ($cfg -split "`r?`n" | Where-Object { $_ -notmatch "^\s*bAutoStartServer\s*=" }) -join "`r`n"
        Set-Content -Path $mcpSettings -Value $newCfg -Encoding UTF8
        $removed += $bak
        Write-Host "  MCP auto-start disabled (backup -> $bak)"
    }
}

Write-Host ""
Write-Host "== uninstall complete =="
if ($removed.Count -gt 0) {
    Write-Host "Backups preserved (rename to original path to restore):"
    $removed | ForEach-Object { Write-Host "  $_" }
}
Write-Host "Your levels/assets were NOT modified."
