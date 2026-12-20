<#
.SYNOPSIS
  Install UEPerfAgent (read-only performance diagnosis) into a UE project.

.DESCRIPTION
  Copies the TAAgentTools UE plugin and the read-only Python toolchain into the
  target UE project, enables the required engine plugins in the .uproject, and
  writes a project-local taagent_config.json with the engine path.

.PARAMETER ProjectPath
  Root of the target UE project (the directory containing <Project>.uproject).

.PARAMETER EnginePath
  Root of the UE engine installation (the directory containing
  Engine/Binaries/Win64/UnrealInsights.exe). Optional; if omitted, falls back
  to the TAAGENT_UE_ENGINE_ROOT environment variable. There is NO automatic
  engine detection - provide the path explicitly or set the env var.

.EXAMPLE
  .\install.ps1 -ProjectPath "G:\MyProjects\BlankProj" -EnginePath "F:\UE_5.5"
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectPath,
    [Parameter(Mandatory = $false)][string]$EnginePath
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectPath = (Resolve-Path $ProjectPath).Path

Write-Host "== UEPerfAgent install =="
Write-Host "  project: $ProjectPath"

# 1. locate the .uproject
$uproject = Get-ChildItem -Path $ProjectPath -Filter "*.uproject" | Select-Object -First 1
if (-not $uproject) {
    throw "No .uproject found under $ProjectPath"
}
Write-Host "  uproject: $($uproject.FullName)"

# 2. copy the TAAgentTools plugin (read-only)
$pluginSrc = Join-Path $ScriptDir "plugins\TAAgentTools"
$pluginDst = Join-Path $ProjectPath "plugins\TAAgentTools"
if (-not (Test-Path $pluginSrc)) { throw "Plugin source missing: $pluginSrc" }
if (Test-Path $pluginDst) { Remove-Item $pluginDst -Recurse -Force }
Copy-Item $pluginSrc $pluginDst -Recurse
Write-Host "  plugin -> $pluginDst"

# 3. copy the read-only Python toolchain
$toolsSrc = Join-Path $ScriptDir "ueperfagent"
$toolsDst = Join-Path $ProjectPath "ueperfagent"
if (Test-Path $toolsDst) { Remove-Item $toolsDst -Recurse -Force }
Copy-Item $toolsSrc $toolsDst -Recurse
Write-Host "  tools   -> $toolsDst"

# 4. enable required engine plugins in the .uproject (MCP + toolset registry +
#    RenderDoc + PCG).  These are engine plugins the read-only toolset needs.
$requiredPlugins = @(
    "ModelContextProtocol",
    "AllToolsets",
    "ToolsetRegistry",
    "RenderDocPlugin",
    "PCG"
)
$uprojectObj = Get-Content $uproject.FullName -Raw | ConvertFrom-Json
if (-not ($uprojectObj.PSObject.Properties.Name -contains "Plugins")) {
    $uprojectObj | Add-Member -MemberType NoteProperty -Name "Plugins" -Value @()
}
# back up the .uproject before any modification (safe re-install)
$uprojectBackup = "$($uproject.FullName).ueperfagent.bak"
Copy-Item $uproject.FullName $uprojectBackup -Force
Write-Host "  uproject backup -> $uprojectBackup"
$added = @()
foreach ($p in $requiredPlugins) {
    $existingPlugin = @($uprojectObj.Plugins | Where-Object { $_.Name -eq $p })
    if ($existingPlugin.Count -eq 0) {
        $uprojectObj.Plugins += [PSCustomObject]@{ Name = $p; Enabled = $true }
        $added += $p
    } elseif ($existingPlugin[0].Enabled -ne $true) {
        # a plugin already present but DISABLED is re-enabled (never silently
        # left disabled, which would break the toolset at runtime)
        $existingPlugin[0].Enabled = $true
        $added += "$p (re-enabled)"
    }
}
$uprojectObj | ConvertTo-Json -Depth 10 | Set-Content -Path $uproject.FullName -Encoding UTF8
Write-Host "  uproject plugins enabled: $($added -join ', ')"

# 5. enable the Unreal MCP HTTP server auto-start (bAutoStartServer defaults to
#    false; the editor hosts the MCP on :8000 only when this is on).
$mcpSettingsDst = Join-Path $ProjectPath "Config\DefaultEditorPerProjectUserSettings.ini"
$mcpSection = @"
[/Script/ModelContextProtocolEngine.ModelContextProtocolSettings]
ServerPortNumber=8000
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

# 6. write project-local taagent_config.json with the engine path
$configDst = Join-Path $toolsDst "taagent_config.json"
$config = [ordered]@{}
$config["ueEngineRoot"] = $EnginePath
$config["unrealInsightsExe"] = ""
$config["mcpBaseUrl"] = "http://127.0.0.1"
$config["mcpPort"] = 8000
$config["mcpUrlPath"] = "/mcp"
$config["outputBase"] = ""
$config | ConvertTo-Json | Set-Content -Path $configDst -Encoding UTF8
Write-Host "  config -> $configDst"

Write-Host ""
Write-Host "== install complete =="
Write-Host "Next steps:"
Write-Host "  1. Open the project in the Unreal Editor (first open compiles the plugin)."
Write-Host "  2. Keep the editor open (it hosts the MCP server on http://127.0.0.1:8000/mcp)."
Write-Host "  3. Run: .\check_environment.ps1 -ProjectPath '$ProjectPath'"
Write-Host "  4. Run a diagnosis (see README.md)."
