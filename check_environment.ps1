<#
.SYNOPSIS
  Check the UEPerfAgent runtime + compile environment.

.DESCRIPTION
  Verifies: Python >= 3.10, UE engine + UnrealInsights.exe, the TAAgentTools
  plugin in the target project, the Unreal MCP server (:8000), and the plugin
  compile toolchain (dotnet / UnrealBuildTool + Visual Studio).

.PARAMETER ProjectPath
  Root of the target UE project.

.PARAMETER EnginePath
  Root of the UE engine installation (optional; falls back to env TAAGENT_UE_ENGINE_ROOT).

.EXAMPLE
  .\check_environment.ps1 -ProjectPath "G:\MyProjects\BlankProj" -EnginePath "F:\UE_5.5"
#>
param(
    [Parameter(Mandatory = $true)][string]$ProjectPath,
    [Parameter(Mandatory = $false)][string]$EnginePath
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

Write-Host "== UEPerfAgent environment check =="

# ---- Python ----
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) {
    $pyVer = & python -c "import sys; print('%d.%d' % (sys.version_info.major, sys.version_info.minor))" 2>$null
    $pyOk = $null -ne $pyVer -and ([version]("$pyVer") -ge [version]"3.10")
    Check "Python >= 3.10" $pyOk ("python " + $pyVer)
} else {
    Check "Python >= 3.10" $false "python not on PATH"
}

# ---- Engine / UnrealInsights / version ----
$engine = $EnginePath
if (-not $engine) { $engine = $env:TAAGENT_UE_ENGINE_ROOT }
$insights = ""
$engineVersion = ""
if ($engine) {
    $insights = Join-Path $engine "Engine\Binaries\Win64\UnrealInsights.exe"
    $buildVer = Join-Path $engine "Engine\Build\Build.version"
    if (Test-Path $buildVer) {
        $bv = Get-Content $buildVer -Raw | ConvertFrom-Json
        $engineVersion = ("{0}.{1}.{2}" -f $bv.MajorVersion, $bv.MinorVersion, $bv.PatchVersion)
    }
}
$hasInsights = ($insights -ne "") -and (Test-Path $insights)
Check "UnrealInsights.exe" $hasInsights $insights
Check "Engine version (5.8.1 verified)" ($engineVersion -eq "5.8.1") ($engineVersion + " (only 5.8.1 is verified)")

# ---- TAAgentTools plugin ----
$plugin = Join-Path $ProjectPath "plugins\TAAgentTools\TAAgentTools.uplugin"
Check "TAAgentTools plugin installed" (Test-Path $plugin) $plugin

# ---- Python toolchain ----
$tools = Join-Path $ProjectPath "ueperfagent\stage21_2\run_taagent_diagnostic.py"
Check "read-only diagnosis entry" (Test-Path $tools) $tools

# ---- Unreal MCP server (:8000) ----
# The MCP HttpListener rejects a plain GET with 405, so probe the TCP port
# instead of the HTTP status (the port being open = the editor is hosting MCP).
$tcp = Test-NetConnection -ComputerName 127.0.0.1 -Port 8000 -WarningAction SilentlyContinue
$mcpAlive = $tcp.TcpTestSucceeded
Check "Unreal MCP server (:8000)" $mcpAlive "http://127.0.0.1:8000/mcp"

# ---- Compile toolchain ----
$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
Check "dotnet (UnrealBuildTool)" ($null -ne $dotnet) ($dotnet.Source)

# ---- Optional renderdoc-mcp (Draw-level GPU timing / forensics) ----
$rdExe = $env:TAAGENT_RENDERDOC_MCP_EXE
if (-not $rdExe) {
    $cfgPath = Join-Path $ProjectPath "ueperfagent\taagent_config.json"
    if (Test-Path $cfgPath) {
        try { $rdExe = (Get-Content $cfgPath -Raw | ConvertFrom-Json).renderdocMcpExe } catch {}
    }
}
$rdAvailable = ($rdExe -ne "") -and (Test-Path $rdExe)
if ($rdAvailable) {
    Write-Host ("[INFO] renderdoc-mcp detected ({0}) - Draw-level GPU timing / forensics enabled" -f $rdExe)
} else {
    Write-Host "[INFO] renderdoc-mcp not detected - Draw-level GPU timing / forensics unavailable (pass-level diagnosis still works)"
}

# Visual Studio (for C++ plugin compilation) via vswhere
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = ""
if (Test-Path $vswhere) {
    $vs = & $vswhere -latest -products * -property installationPath 2>$null
}
Check "Visual Studio (C++ toolset)" ($vs -ne "") $vs

Write-Host ""
Write-Host ("== result: {0} passed, {1} failed ==" -f $ok, $fail)
if ($fail -gt 0) {
    Write-Host "Resolve the FAIL items above before running a diagnosis."
    exit 1
}
Write-Host "Environment ready. Run a diagnosis (see README.md)."
exit 0
