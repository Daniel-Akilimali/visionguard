# Installs the packaged agent for the current user. No administrator rights are needed.
#   .\install.ps1              install or update
#   .\install.ps1 -Uninstall   remove the program (add -RemoveData to delete local records too)
param([switch]$Uninstall, [switch]$RemoveData)
$ErrorActionPreference = 'Stop'
$target   = Join-Path $env:LOCALAPPDATA 'Programs\VisionGuard Agent'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'VisionGuard Agent.lnk'
$exe      = Join-Path $target 'VisionGuardAgent.exe'

Get-Process VisionGuardAgent -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe } | ForEach-Object {
    $_ | Stop-Process -Force
    $_.WaitForExit(10000) | Out-Null
}
if (Test-Path $target)   { Remove-Item $target -Recurse -Force }
if (Test-Path $shortcut) { Remove-Item $shortcut -Force }

if ($Uninstall) {
    $data = Join-Path $env:LOCALAPPDATA 'VisionGuard'
    if ($RemoveData -and (Test-Path $data)) { Remove-Item $data -Recurse -Force }
    Write-Output 'VisionGuard Agent was removed.'
    return
}
$source = Join-Path $PSScriptRoot 'VisionGuardAgent'
if (-not (Test-Path (Join-Path $source 'VisionGuardAgent.exe'))) { throw "VisionGuardAgent folder not found next to this script" }
Copy-Item $source $target -Recurse
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$link.TargetPath = $exe
$link.WorkingDirectory = $target
$link.Description = 'VisionGuard local AI monitoring agent'
$link.Save()
Write-Output 'Installed. Open "VisionGuard Agent" from the Start menu.'
