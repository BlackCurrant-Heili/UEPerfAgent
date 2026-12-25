<#
.SYNOPSIS
  Install UEPerfAgent (read-only performance diagnosis) into a UE project.

.DESCRIPTION
  Copies the TAAgentTools UE plugin and the read-only Python toolchain into the
  target UE project, enables the required engine plugins in the .uproject, and
  writes a project-local taagent_config.json with the engine path.

  SAFE install: existing plugin/python directories are BACKED UP (renamed to
  .bak) instead of deleted. A failed install restores the previous state and
  never touches the level/assets.

.PARAMETER ProjectPath
  Root of the target UE project (the directory containing <Project>.uproject).
  If omitted, auto-detects a single .uproject under the current directory (or
  asks when multiple candidates exist).

.PARAMETER EnginePath
  Root of the UE engine (the directory containing Engine/Binaries/Win64).
  If omitted, auto-detects from the Windows registry / common paths.

.PARAMETER Port
  MCP server port (default 8000).

.EXAMPLE
  .\install.ps1
  .\install.ps1 -ProjectPath "G:\MyProjects\BlankProj"
  .\install.ps1 -ProjectPath "G:\MyProjects\BlankProj" -EnginePath "D:\TA\Unreal\UE5.8\UE_5.8"
#>
param(
    [Parameter(Mandatory = $false)][string]$ProjectPath,
    [Parameter(Mandatory = $false)][string]$EnginePath,
    [Parameter(Mandatory = $false)][int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$InstallLog = Join-Path $ScriptDir ".install-backup"
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"

function Resolve-UProject {
    param([string]$Hint)
    if ($Hint) {
        $up = Get-ChildItem -Path $Hint -Filter "*.uproject" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($up) { return $up.FullName }
        throw "No .uproject found under $Hint"
    }
    # Auto-detect: a single .uproject under the current directory tree.
    $candidates = @(Get-ChildItem -Path (Get-Location) -Filter "*.uproject" -ErrorAction SilentlyContinue)
    if ($candidates.Count -eq 1) { return $candidates[0].FullName }
    if ($candidates.Count -gt 1) {
        Write-Host "Multiple .uproject found; please re-run with -ProjectPath:"
        $candidates | ForEach-Object { Write-Host "  - $($_.FullName)" }
        throw "Multiple .uproject candidates; specify -ProjectPath explicitly."
    }
    throw "No .uproject found; specify -ProjectPath explicitly."
}

function Resolve-Engine {
    param([string]$Hint)
    if ($Hint) {
        if (-not (Test-Path (Join-Path $Hint "Engine\Build\Build.version"))) {
            throw "EnginePath '$Hint' does not contain Engine\Build\Build.version"
        }
        return (Resolve-Path $Hint).Path
    }
    if ($env:TAAGENT_UE_ENGINE_ROOT) { return $env:TAAGENT_UE_ENGINE_ROOT }
    # 1. Windows registry (source builds registered via UnrealVersionSelector)
    $reg = Get-ItemProperty -Path "HKCU:\Software\Epic Games\Unreal Engine\Builds" -ErrorAction SilentlyContinue
    if ($reg) {
        foreach ($prop in $reg.PSObject.Properties) {
            if ($prop.Name -like "PS*") { continue }
            $cand = $prop.Value
            if ($cand -and ($cand -is [string]) -and (Test-Path (Join-Path $cand "Engine\Build\Build.version"))) {
                return $cand
            }
        }
    }
    # 2. Common Launcher install paths
    $common = @(
        "C:\Program Files\Epic Games",
        "D:\Epic Games",
        "D:\TA\Unreal"
    )
    foreach ($base in $common) {
        if (Test-Path $base) {
            $found = Get-ChildItem -Path $base -Directory -ErrorAction SilentlyContinue |
                Where-Object { Test-Path (Join-Path $_.FullName "Engine\Build\Build.version") } |
                Select-Object -First 1
            if ($found) { return $found.FullName }
        }
    }
    throw "Could not auto-detect UE engine; set -EnginePath or TAAGENT_UE_ENGINE_ROOT."
}

function Get-EngineVersion {
    param([string]$Engine)
    $ver = Get-Content (Join-Path $Engine "Engine\Build\Build.version") -Raw | ConvertFrom-Json
    return ("{0}.{1}.{2}" -f $ver.MajorVersion, $ver.MinorVersion, $ver.PatchVersion)
}

function Backup-IfExists {
    param([string]$Path)
    if (Test-Path $Path) {
        $bak = "$Path.bak.$Timestamp"
        Rename-Item -Path $Path -NewName (Split-Path $bak -Leaf)
        Write-Host "  backed up -> $bak"
        return $bak
    }
    return $null
}

# ---- resolve project + engine ----
$uproject = Resolve-UProject $ProjectPath
$ProjectPath = Split-Path $uproject -Parent
$EnginePath = Resolve-Engine $EnginePath
$EngineVersion = Get-EngineVersion $EnginePath

Write-Host "== UEPerfAgent install =="
Write-Host "  project: $ProjectPath"
Write-Host "  engine : $EnginePath (UE $EngineVersion)"
Write-Host "  port   : $Port"

if ($EngineVersion -ne "5.8.1") {
    Write-Warning "Only UE 5.8.1 is verified. Detected $EngineVersion - result may be unverified."
}

# ---- backup tracker (for rollback on failure) ----
$backups = @()

try {
    # 1. copy the TAAgentTools plugin (read-only) - BACKUP not delete
    $pluginSrc = Join-Path $ScriptDir "plugins\TAAgentTools"
    $pluginDst = Join-Path $ProjectPath "plugins\TAAgentTools"
    if (-not (Test-Path $pluginSrc)) { throw "Plugin source missing: $pluginSrc" }
    $backups += Backup-IfExists $pluginDst
    New-Item -ItemType Directory -Path (Split-Path $pluginDst) -Force | Out-Null
    Copy-Item $pluginSrc $pluginDst -Recurse
    Write-Host "  plugin -> $pluginDst"

    # 2. copy the read-only Python toolchain - BACKUP not delete
    $toolsSrc = Join-Path $ScriptDir "ueperfagent"
    $toolsDst = Join-Path $ProjectPath "ueperfagent"
    $backups += Backup-IfExists $toolsDst
    Copy-Item $toolsSrc $toolsDst -Recurse
    Write-Host "  tools   -> $toolsDst"

    # 3. enable required engine plugins in the .uproject (backed up)
    $requiredPlugins = @("ModelContextProtocol","AllToolsets","ToolsetRegistry","RenderDocPlugin","PCG")
    $uprojectObj = Get-Content $uproject -Raw | ConvertFrom-Json
    if (-not ($uprojectObj.PSObject.Properties.Name -contains "Plugins")) {
        $uprojectObj | Add-Member -MemberType NoteProperty -Name "Plugins" -Value @()
    }
    $backups += Backup-IfExists $uproject
    $added = @()
    foreach ($p in $requiredPlugins) {
        $existingPlugin = @($uprojectObj.Plugins | Where-Object { $_.Name -eq $p })
        if ($existingPlugin.Count -eq 0) {
            $uprojectObj.Plugins += [PSCustomObject]@{ Name = $p; Enabled = $true }
            $added += $p
        } elseif ($existingPlugin[0].Enabled -ne $true) {
            $existingPlugin[0].Enabled = $true
            $added += "$p (re-enabled)"
        }
    }
    $uprojectObj | ConvertTo-Json -Depth 10 | Set-Content -Path $uproject -Encoding UTF8
    Write-Host "  uproject plugins enabled: $($added -join ', ')"

    # 4. enable the Unreal MCP HTTP server auto-start (preserve existing section)
    $mcpSettingsDst = Join-Path $ProjectPath "Config\DefaultEditorPerProjectUserSettings.ini"
    $mcpSection = @"
[/Script/ModelContextProtocolEngine.ModelContextProtocolSettings]
ServerPortNumber=$Port
bAutoStartServer=True
"@
    if (-not (Test-Path (Split-Path $mcpSettingsDst))) {
        New-Item -ItemType Directory -Path (Split-Path $mcpSettingsDst) -Force | Out-Null
    }
    if (Test-Path $mcpSettingsDst) {
        $existingCfg = Get-Content $mcpSettingsDst -Raw
        if ($existingCfg -notmatch "bAutoStartServer") {
            Add-Content -Path $mcpSettingsDst -Value "`n$mcpSection"
        }
    } else {
        Set-Content -Path $mcpSettingsDst -Value $mcpSection -Encoding UTF8
    }
    Write-Host "  MCP auto-start -> $mcpSettingsDst"

    # 5. write project-local taagent_config.json
    $configDst = Join-Path $toolsDst "taagent_config.json"
    $config = [ordered]@{}
    $config["ueEngineRoot"] = $EnginePath
    $config["unrealInsightsExe"] = (Join-Path $EnginePath "Engine\Binaries\Win64\UnrealInsights.exe")
    $config["renderdocMcpExe"] = ""
    $config["mcpBaseUrl"] = "http://127.0.0.1"
    $config["mcpPort"] = $Port
    $config["mcpUrlPath"] = "/mcp"
    $config["outputBase"] = ""
    $config | ConvertTo-Json | Set-Content -Path $configDst -Encoding UTF8
    Write-Host "  config -> $configDst"
}
catch {
    Write-Error "Install failed: $_"
    # rollback: restore any backed-up paths
    foreach ($bak in $backups) {
        $orig = $bak -replace "\.bak\.$Timestamp$", ""
        if (Test-Path $orig) { Remove-Item $orig -Recurse -Force }
        Rename-Item -Path $bak -NewName (Split-Path $orig -Leaf)
        Write-Host "  restored -> $orig"
    }
    Write-Error "Install aborted; previous state restored."
    exit 1
}

Write-Host ""
Write-Host "== install complete =="
Write-Host "Next steps:"
Write-Host "  1. Open the project in the Unreal Editor (first open compiles the plugin, or use a precompiled package)."
Write-Host "  2. Keep the editor open (it hosts the MCP server on http://127.0.0.1:$Port/mcp)."
Write-Host "  3. Run: .\check_environment.ps1 -ProjectPath '$ProjectPath'"
Write-Host "  4. Run a diagnosis (see README.md)."
