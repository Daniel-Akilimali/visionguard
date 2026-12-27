# Prepares a Windows computer for development or source installs. Run from anywhere.
#   .\scripts\setup.ps1              everything
#   .\scripts\setup.ps1 -AgentOnly   only the monitoring agent
param([switch]$AgentOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
function Invoke-Checked { param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE" }
}
$python = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python31[1-3]\python.exe", "$env:ProgramFiles\Python31[1-3]\python.exe" -ErrorAction SilentlyContinue |
    Select-Object -Last 1 -ExpandProperty FullName
if (-not $python) { throw 'Python 3.11 to 3.13 is required:  winget install Python.Python.3.12 --scope user' }
$parts = if ($AgentOnly) { @('agent') } else { @('agent', 'server') }
foreach ($part in $parts) {
    $venv = Join-Path $root "$part\.venv"
    if (-not (Test-Path $venv)) { Invoke-Checked $python @('-m', 'venv', $venv) }
    Invoke-Checked "$venv\Scripts\python.exe" @('-m', 'pip', 'install', '-q', '-e', "$root\shared", '-e', "$root\$part[dev]")
}
if (-not $AgentOnly) {
    Push-Location "$root\web"
    try { Invoke-Checked 'npm.cmd' @('ci', '--no-audit', '--no-fund'); Invoke-Checked 'npm.cmd' @('run', 'build') } finally { Pop-Location }
}
Write-Output 'Ready. Start the platform with scripts\run-cloud.ps1 and the agent with scripts\run-agent.ps1'
