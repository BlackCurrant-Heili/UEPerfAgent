<#
.SYNOPSIS
  Install UEPerfAgent (read-only performance diagnosis) into a UE project.

.DESCRIPTION
  Copies the TAAgentTools UE plugin and the read-only Python toolchain into the
  target UE project, enables the required engine plugins in the .uproject, and
  writes a project-local taagent_config.json.

  SAFE install:
    - existing plugin/python/config files are BACKED UP (renamed to .bak.<ts>)
      instead of deleted, and restored on failure;
    - a failed install performs a CONTROLLED rollback (removes files created by
      this run, restores pre-existing files) and reports any restore failures;
    - never touches the level/assets.

  INSTALL MODE (-Mode, default auto):
    - source      : install the plugin SOURCE (user compiles; needs VS/SDK/UBT).
    - precompiled : install the precompiled DLL (no compile; BuildId is checked
                    against the target engine's CompatibleChangelist).
    - auto        : detect from the plugin package (Binaries present = precompiled).

.PARAMETER ProjectPath
  Root of the target UE project. If omitted, auto-detects a single .uproject.

.PARAMETER EnginePath
  Root of the UE engine. If omitted, auto-detects (priority: EngineAssociation
  of the target .uproject > TAAGENT_UE_ENGINE_ROOT > registry > common paths).

.PARAMETER Mode
  source | precompiled | auto (default auto).

.PARAMETER Port
  MCP server port (default 8000).

.EXAMPLE
  .\install.ps1
  .\install.ps1 -ProjectPath "G:\MyProjects\BlankProj" -Mode precompiled
#>
param(
    [Parameter(Mandatory = $false)][string]$ProjectPath,
    [Parameter(Mandatory = $false)][string]$EnginePath,
    [Parameter(Mandatory = $false)][ValidateSet("auto", "source", "precompiled")][string]$Mode = "auto",
    [Parameter(Mandatory = $false)][int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$script:Actions = @()   # transaction log: @{ Type="backup"|"create"; Path=...; Backup=... }

function Add-Action([string]$Type, [string]$Path, [string]$Backup = $null) {
    $script:Actions += [PSCustomObject]@{ Type = $Type; Path = $Path; Backup = $Backup }
}

function Backup-Path {
    param([string]$Path)
    if (Test-Path $Path) {
        $bak = "$Path.bak.$Timestamp"
        Rename-Item -Path $Path -NewName (Split-Path $bak -Leaf)
        Add-Action "backup" $Path $bak
        Write-Host "  backed up -> $bak"
    }
}

function Resolve-UProject {
    param([string]$Hint)
    if ($Hint) {
        $up = Get-ChildItem -Path $Hint -Filter "*.uproject" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($up) { return $up.FullName }
        throw "No .uproject found under $Hint"
    }
    $candidates = @(Get-ChildItem -Path (Get-Location) -Filter "*.uproject" -ErrorAction SilentlyContinue)
    if ($candidates.Count -eq 1) { return $candidates[0].FullName }
    if ($candidates.Count -gt 1) {
        Write-Host "Multiple .uproject found; re-run with -ProjectPath:"
        $candidates | ForEach-Object { Write-Host "  - $($_.FullName)" }
        throw "Multiple .uproject candidates; specify -ProjectPath explicitly."
    }
    throw "No .uproject found; specify -ProjectPath explicitly."
}

function Get-EngineFromRegistry {
    # Returns the first registry-registered engine path whose Build.version exists.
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
    return $null
}

function Resolve-EngineFromAssociation {
    param([string]$Uproject)
    try {
        $assoc = (Get-Content $Uproject -Raw | ConvertFrom-Json).EngineAssociation
    } catch { return $null }
    if (-not $assoc) { return $null }
    # GUID -> registry lookup
    if ($assoc -match "^\{[0-9A-Fa-f-]+\}$") {
        $reg = Get-ItemProperty -Path "HKCU:\Software\Epic Games\Unreal Engine\Builds" -ErrorAction SilentlyContinue
        if ($reg) {
            $val = $reg.PSObject.Properties | Where-Object { $_.Name -eq $assoc } | Select-Object -First 1
            if ($val -and $val.Value -and (Test-Path (Join-Path $val.Value "Engine\Build\Build.version"))) {
                return $val.Value
            }
        }
        return $null
    }
    # version string (e.g. "5.8") -> Launcher install
    $launcherRoots = @("C:\Program Files\Epic Games", "D:\Epic Games", "D:\TA\Unreal")
    foreach ($root in $launcherRoots) {
        if (Test-Path $root) {
            $found = Get-ChildItem -Path $root -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match [regex]::Escape($assoc) -and (Test-Path (Join-Path $_.FullName "Engine\Build\Build.version")) } |
                Select-Object -First 1
            if ($found) { return $found.FullName }
        }
    }
    return $null
}

function Resolve-Engine {
    param([string]$Hint, [string]$Uproject)
    if ($Hint) {
        if (-not (Test-Path (Join-Path $Hint "Engine\Build\Build.version"))) {
            throw "EnginePath '$Hint' does not contain Engine\Build\Build.version"
        }
        return (Resolve-Path $Hint).Path
    }
    # 1. EngineAssociation of the TARGET .uproject (highest priority)
    if ($Uproject) {
        $fromAssoc = Resolve-EngineFromAssociation $Uproject
        if ($fromAssoc) { return $fromAssoc }
    }
    # 2. env var
    if ($env:TAAGENT_UE_ENGINE_ROOT) { return $env:TAAGENT_UE_ENGINE_ROOT }
    # 3. registry
    $fromReg = Get-EngineFromRegistry
    if ($fromReg) { return $fromReg }
    # 4. common Launcher paths
    foreach ($base in @("C:\Program Files\Epic Games", "D:\Epic Games", "D:\TA\Unreal")) {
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

function Get-EngineBuildId {
    param([string]$Engine)
    $ver = Get-Content (Join-Path $Engine "Engine\Build\Build.version") -Raw | ConvertFrom-Json
    return $ver.CompatibleChangelist
}

function Get-PluginBuildId {
    param([string]$PluginDir)
    $mod = Join-Path $PluginDir "Binaries\Win64\UnrealEditor.modules"
    if (-not (Test-Path $mod)) { return $null }
    try {
        $m = Get-Content $mod -Raw | ConvertFrom-Json
        return $m.BuildId
    } catch { return $null }
}

function Detect-Mode {
    param([string]$Mode, [string]$PluginDir)
    if ($Mode -ne "auto") { return $Mode }
    if (Test-Path (Join-Path $PluginDir "Binaries\Win64\UnrealEditor-TAAgentTools.dll")) {
        return "precompiled"
    }
    return "source"
}

# ---- resolve project + engine ----
$uproject = Resolve-UProject $ProjectPath
$ProjectPath = Split-Path $uproject -Parent
$EnginePath = Resolve-Engine $EnginePath $uproject
$EngineVersion = Get-EngineVersion $EnginePath
$EngineBuildId = Get-EngineBuildId $EnginePath

$pluginSrc = Join-Path $ScriptDir "plugins\TAAgentTools"
if (-not (Test-Path $pluginSrc)) { throw "Plugin source missing: $pluginSrc" }
$InstallMode = Detect-Mode $Mode $pluginSrc

Write-Host "== UEPerfAgent install =="
Write-Host "  project: $ProjectPath"
Write-Host "  engine : $EnginePath (UE $EngineVersion, CompatibleChangelist $EngineBuildId)"
Write-Host "  mode   : $InstallMode"
Write-Host "  port   : $Port"

if ($EngineVersion -ne "5.8.1") {
    Write-Warning "Only UE 5.8.1 is verified. Detected $EngineVersion - result may be unverified."
}

# ---- precompiled BuildId gate (P1-2) ----
if ($InstallMode -eq "precompiled") {
    $pluginBuildId = Get-PluginBuildId $pluginSrc
    if (-not $pluginBuildId) {
        throw "Precompiled mode: plugin Binaries/Win64/UnrealEditor.modules is missing (no BuildId to verify)."
    }
    if ($pluginBuildId -ne "$EngineBuildId") {
        throw ("Precompiled plugin BuildId '$pluginBuildId' does NOT match target engine CompatibleChangelist '$EngineBuildId'. " +
               "Use the matching release package, or install with -Mode source (requires a C++ toolchain).")
    }
    Write-Host "  BuildId  : $pluginBuildId (matches engine)"
}

try {
    # 1. copy the TAAgentTools plugin (backup not delete)
    $pluginDst = Join-Path $ProjectPath "plugins\TAAgentTools"
    $pluginParent = Split-Path $pluginDst
    $pluginParentExisted = Test-Path $pluginParent
    Backup-Path $pluginDst
    if (-not $pluginParentExisted) {
        New-Item -ItemType Directory -Path $pluginParent -Force | Out-Null
        Add-Action "create" $pluginParent   # only register if newly created
    }
    Copy-Item $pluginSrc $pluginDst -Recurse
    Add-Action "create" $pluginDst
    Write-Host "  plugin -> $pluginDst"

    # 2. copy the read-only Python toolchain
    $toolsSrc = Join-Path $ScriptDir "ueperfagent"
    $toolsDst = Join-Path $ProjectPath "ueperfagent"
    Backup-Path $toolsDst
    Copy-Item $toolsSrc $toolsDst -Recurse
    Add-Action "create" $toolsDst
    Write-Host "  tools   -> $toolsDst"

    # 3. enable required engine plugins in the .uproject (backed up)
    $requiredPlugins = @("ModelContextProtocol","AllToolsets","ToolsetRegistry","RenderDocPlugin","PCG")
    $uprojectObj = Get-Content $uproject -Raw | ConvertFrom-Json
    if (-not ($uprojectObj.PSObject.Properties.Name -contains "Plugins")) {
        $uprojectObj | Add-Member -MemberType NoteProperty -Name "Plugins" -Value @()
    }
    Backup-Path $uproject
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
        Add-Action "create" (Split-Path $mcpSettingsDst)
    }
    $mcpExisted = Test-Path $mcpSettingsDst
    if ($mcpExisted) {
        Backup-Path $mcpSettingsDst
    }
    if ($mcpExisted) {
        $existingCfg = Get-Content $mcpSettingsDst -Raw
        if ($existingCfg -notmatch "bAutoStartServer") {
            Add-Content -Path $mcpSettingsDst -Value "`n$mcpSection"
        }
    } else {
        Set-Content -Path $mcpSettingsDst -Value $mcpSection -Encoding UTF8
        Add-Action "create" $mcpSettingsDst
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
    $err = $_.Exception.Message
    # ---- controlled rollback FIRST, then report (P0-1: never write-error before rollback) ----
    $restoreFailures = @()
    for ($i = $script:Actions.Count - 1; $i -ge 0; $i--) {
        $a = $script:Actions[$i]
        try {
            if ($a.Type -eq "backup") {
                if (Test-Path $a.Path) { Remove-Item $a.Path -Recurse -Force }  # remove the new copy
                if (Test-Path $a.Backup) { Rename-Item -Path $a.Backup -NewName (Split-Path $a.Path -Leaf) }
                Write-Host "  restored -> $($a.Path)"
            } elseif ($a.Type -eq "create") {
                if (Test-Path $a.Path) { Remove-Item $a.Path -Recurse -Force }
                Write-Host "  removed  -> $($a.Path)"
            }
        } catch {
            $restoreFailures += "$($a.Path): $_"
        }
    }
    Write-Host "== install FAILED ==" -ForegroundColor Red
    Write-Host "  reason: $err"
    if ($restoreFailures.Count -gt 0) {
        Write-Host "  ROLLBACK ISSUES (NOT fully restored):" -ForegroundColor Yellow
        $restoreFailures | ForEach-Object { Write-Host "    - $_" }
    } else {
        Write-Host "  previous state restored."
    }
    exit 1
}

Write-Host ""
Write-Host "== install complete =="
Write-Host "Next steps:"
Write-Host "  1. Open the project in the Unreal Editor (source mode compiles; precompiled mode loads the DLL directly)."
Write-Host "  2. Keep the editor open (it hosts the MCP server on http://127.0.0.1:$Port/mcp)."
Write-Host "  3. Run: .\check_environment.ps1 -ProjectPath '$ProjectPath'"
Write-Host "  4. Run a diagnosis (see README.md)."
