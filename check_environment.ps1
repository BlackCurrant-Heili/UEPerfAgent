<#
.SYNOPSIS
  Check the UEPerfAgent runtime environment (Source or Precompiled install).

.DESCRIPTION
  Reads the project-local taagent_config.json for the unified config source
  (engine root / UnrealInsights / MCP host / port / path / renderdoc), then
  checks: Python, UnrealInsights, engine version, the TAAgentTools plugin,
  the MCP server (real tool call to the target project), and — only for a
  Source install — the C++ compile toolchain (dotnet + Visual Studio).

  A Precompiled install does NOT require Visual Studio or dotnet.

.PARAMETER ProjectPath
  Root of the target UE project (optional; auto-detects a single .uproject).

.PARAMETER EnginePath
  Root of the UE engine (optional; falls back to config / env).

.PARAMETER Mode
  source | precompiled | auto (default auto = detect from plugin Binaries).

.EXAMPLE
  .\check_environment.ps1 -ProjectPath "G:\MyProjects\BlankProj"
#>
param(
    [Parameter(Mandatory = $false)][string]$ProjectPath,
    [Parameter(Mandatory = $false)][string]$EnginePath,
    [Parameter(Mandatory = $false)][ValidateSet("auto", "source", "precompiled")][string]$Mode = "auto"
)

$ErrorActionPreference = "SilentlyContinue"
$ok = 0
$fail = 0

function Check([string]$name, [bool]$cond, [string]$detail) {
    if ($cond) {
        Write-Host ("[PASS] {0}  {1}" -f $name, $detail)
        $script:ok++
    } else {
        Write-Host ("[FAIL] {0}  {1}" -f $name, $detail)
        $script:fail++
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
    throw "Specify -ProjectPath explicitly (multiple or no .uproject found)."
}

Write-Host "== UEPerfAgent environment check =="

$uproject = Resolve-UProject $ProjectPath
$ProjectPath = Split-Path $uproject -Parent

# ---- unified config source: env > project config > default ----
$config = @{}
$configPath = Join-Path $ProjectPath "ueperfagent\taagent_config.json"
if (Test-Path $configPath) {
    try { $config = Get-Content $configPath -Raw | ConvertFrom-Json } catch {}
}

$engine = $EnginePath
if (-not $engine) { $engine = $env:TAAGENT_UE_ENGINE_ROOT }
if (-not $engine) { $engine = $config.ueEngineRoot }

$insights = $env:TAAGENT_UNREALINSIGHTS_EXE
if (-not $insights) { $insights = $config.unrealInsightsExe }
if (-not $insights -and $engine) { $insights = Join-Path $engine "Engine\Binaries\Win64\UnrealInsights.exe" }

$mcpBaseUrl = $env:TAAGENT_MCP_BASE_URL
if (-not $mcpBaseUrl) { $mcpBaseUrl = $config.mcpBaseUrl }
if (-not $mcpBaseUrl) { $mcpBaseUrl = "http://127.0.0.1" }
$mcpPort = $env:TAAGENT_MCP_PORT
if (-not $mcpPort) { $mcpPort = $config.mcpPort }
if (-not $mcpPort) { $mcpPort = 8000 }
$mcpUrlPath = $env:TAAGENT_MCP_URL_PATH
if (-not $mcpUrlPath) { $mcpUrlPath = $config.mcpUrlPath }
if (-not $mcpUrlPath) { $mcpUrlPath = "/mcp" }
$mcpUrl = "$mcpBaseUrl`:$mcpPort$mcpUrlPath"

# ---- Python ----
$py = Get-Command python -ErrorAction SilentlyContinue
$pyOk = $false
if ($py) {
    $pyVer = & python -c "import sys; print('%d.%d' % (sys.version_info.major, sys.version_info.minor))" 2>$null
    $pyOk = $null -ne $pyVer -and ([version]("$pyVer") -ge [version]"3.10")
    Check "Python >= 3.10" $pyOk ("python " + $pyVer)
} else {
    Check "Python >= 3.10" $false "python not on PATH"
}

# ---- Engine / UnrealInsights / version ----
$engineVersion = ""
if ($engine) {
    $buildVer = Join-Path $engine "Engine\Build\Build.version"
    if (Test-Path $buildVer) {
        try {
            $bv = Get-Content $buildVer -Raw | ConvertFrom-Json
            $engineVersion = ("{0}.{1}.{2}" -f $bv.MajorVersion, $bv.MinorVersion, $bv.PatchVersion)
        } catch {}
    }
}
Check "UnrealInsights.exe" ($insights -ne "" -and (Test-Path $insights)) $insights
Check "Engine version (5.8.1 verified)" ($engineVersion -eq "5.8.1") ($engineVersion + " (only 5.8.1 is verified)")

# ---- TAAgentTools plugin + install mode ----
$pluginUplugin = Join-Path $ProjectPath "plugins\TAAgentTools\TAAgentTools.uplugin"
Check "TAAgentTools plugin installed" (Test-Path $pluginUplugin) $pluginUplugin

$pluginDll = Join-Path $ProjectPath "plugins\TAAgentTools\Binaries\Win64\UnrealEditor-TAAgentTools.dll"
$isPrecompiled = Test-Path $pluginDll
$installMode = if ($Mode -ne "auto") { $Mode } else { if ($isPrecompiled) { "precompiled" } else { "source" } }
Write-Host ("[INFO] install mode: {0}" -f $installMode)

# ---- Python toolchain ----
$tools = Join-Path $ProjectPath "ueperfagent\stage21_2\run_taagent_diagnostic.py"
Check "read-only diagnosis entry" (Test-Path $tools) $tools

# ---- Compile toolchain (SOURCE mode only) ----
if ($installMode -eq "source") {
    $dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
    Check "dotnet (UnrealBuildTool)" ($null -ne $dotnet) ($dotnet.Source)
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $vs = ""
    if (Test-Path $vswhere) { $vs = & $vswhere -latest -products * -property installationPath 2>$null }
    Check "Visual Studio (C++ toolset)" ($vs -ne "") $vs
} else {
    Write-Host "[INFO] precompiled mode: Visual Studio / dotnet not required."
}

# ---- Optional renderdoc-mcp ----
$rdExe = $env:TAAGENT_RENDERDOC_MCP_EXE
if (-not $rdExe) { $rdExe = $config.renderdocMcpExe }
if ($rdExe -and (Test-Path $rdExe)) {
    Write-Host ("[INFO] renderdoc-mcp detected ({0}) - Draw-level GPU timing / forensics enabled" -f $rdExe)
} else {
    Write-Host "[INFO] renderdoc-mcp not detected - Draw-level GPU timing / forensics unavailable (pass-level diagnosis still works)"
}

# ---- Unreal MCP server (real tool call to the TARGET project) ----
$mcpOk = $false
$mcpDetail = "no MCP tool reply (unavailable)"
if ($pyOk) {
    $pyProbe = @"
import sys, json
sys.path.insert(0, r'$ProjectPath\ueperfagent')
try:
    import unreal_mcp_bridge, taagent_config
    b = unreal_mcp_bridge.connect(base_url=taagent_config.MCP_BASE_URL, port=taagent_config.MCP_PORT, url_path=taagent_config.MCP_URL_PATH)
    r = b.call_tool('TAAgentTools.TARuntimeContextToolset', 'GetRuntimeCaptureContext', {'explicitCameraObjectPath': ''})
    close = getattr(b, 'close', None)
    if close:
        close()
    raw = r.get('returnValue') if isinstance(r, dict) and 'returnValue' in r else r
    pi = (raw or {}).get('projectIdentity', {}) or {}
    print(pi.get('projectPath', ''))
except Exception as e:
    print('ERROR: %s' % e)
"@
    $projPath = & python -c $pyProbe 2>$null
    if ($projPath -and ($projPath -notmatch "^ERROR:")) {
        $targetUp = (Split-Path $uproject -Leaf)
        $mcpOk = ($projPath -like "*$targetUp*")
        $mcpDetail = "MCP tool reply projectPath='$projPath' (target='$uproject')"
        if (-not $mcpOk) {
            $mcpDetail += " - MISMATCH (editor is hosting a DIFFERENT project)"
        }
    } else {
        $mcpDetail = "MCP unreachable at $mcpUrl ($projPath)"
    }
}
Check "Unreal MCP server ($mcpUrl)" $mcpOk $mcpDetail

Write-Host ""
Write-Host ("== result: {0} passed, {1} failed ==" -f $ok, $fail)
if ($fail -gt 0) {
    Write-Host "Resolve the FAIL items above before running a diagnosis."
    exit 1
}
Write-Host "Environment ready. Run a diagnosis (see README.md)."
exit 0
