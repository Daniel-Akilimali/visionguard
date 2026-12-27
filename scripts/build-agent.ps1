# Builds the installable desktop agent: agent\dist\VisionGuardAgent-windows.zip
$ErrorActionPreference = 'Stop'
$agent = Join-Path (Split-Path $PSScriptRoot) 'agent'
$python = "$agent\.venv\Scripts\python.exe"
& $python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) { throw "PyInstaller is missing: $python -m pip install pyinstaller" }
& $python -m PyInstaller --noconfirm --log-level WARN --distpath "$agent\dist" --workpath "$agent\build" "$agent\packaging\visionguard.spec"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Copy-Item "$agent\packaging\install.ps1" "$agent\dist\install.ps1" -Force
Remove-Item "$agent\dist\VisionGuardAgent-windows.zip" -Force -ErrorAction SilentlyContinue
# Built into Windows and far quicker than Compress-Archive
& "$env:SystemRoot\System32\tar.exe" -a -c -f "$agent\dist\VisionGuardAgent-windows.zip" -C "$agent\dist" VisionGuardAgent install.ps1
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed' }
Write-Output "Built $agent\dist\VisionGuardAgent-windows.zip"
