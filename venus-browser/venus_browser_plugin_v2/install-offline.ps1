$ErrorActionPreference = 'Stop'
$SourceDir = $PSScriptRoot
$Offline = Join-Path $SourceDir 'offline'
$InstallDir = if ($env:VENUS_INSTALL_DIR) { $env:VENUS_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA 'VenusMcp' }
$Architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$Platform = switch ($Architecture) { 'AMD64' { 'windows-x64' } 'ARM64' { 'windows-arm64' } default { 'unsupported' } }
$ManifestPath = Join-Path $Offline 'manifest.json'
if (!(Test-Path -LiteralPath $ManifestPath)) { throw 'Offline payload is incomplete. Extract the entire offline release archive again.' }
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
if ($Manifest.format -ne 1) { throw 'Unsupported offline package format.' }
if ($Manifest.platform -ne $Platform) { throw "Wrong offline package: $($Manifest.platform). This computer needs $Platform." }
Write-Host 'Offline installation: verifying bundled Python, uv and packages. No downloads will be made.'
foreach ($Entry in $Manifest.files.PSObject.Properties) {
    $File = Join-Path $Offline $Entry.Name
    if (!(Test-Path -LiteralPath $File -PathType Leaf)) { throw "Missing offline file: $($Entry.Name)" }
    if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Entry.Value) {
        throw "Offline file checksum mismatch: $($Entry.Name). Extract a fresh copy of the release."
    }
}
$BundledPython = Join-Path $Offline 'python\python.exe'
& $BundledPython -I -c "import sys, ssl, venv; assert sys.version_info[:2] == (3, 12); print('Bundled Python:', sys.version)"
if ($LASTEXITCODE) { throw 'Bundled Python could not start. The existing service has not been stopped.' }
$UvPath = Join-Path $Offline 'uv.exe'
& $UvPath --version
if ($LASTEXITCODE) { throw 'Bundled uv could not start. The existing service has not been stopped.' }
# A dry run with Windows markers checks dependency completeness before stopping
# the old service. These flags also prohibit downloads if a wheel is missing.
$Requirements = Join-Path $Offline 'requirements.txt'
$Wheels = Join-Path $Offline 'wheels'
& $UvPath pip install --dry-run --ignore-installed --offline --no-index --no-config --only-binary :all: --require-hashes --find-links $Wheels --python $BundledPython -r $Requirements
if ($LASTEXITCODE) { throw 'Offline dependency validation failed. The existing service has not been stopped.' }
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$Python = Join-Path $InstallDir 'venv\Scripts\python.exe'
if ((Test-Path -LiteralPath (Join-Path $InstallDir 'service.cmd')) -or (Test-Path -LiteralPath (Join-Path $InstallDir 'venv\Scripts\venus-mcp-service.exe'))) {
    & $Python -m venus_mcp.background stop --install-dir $InstallDir
    if ($LASTEXITCODE) { throw 'Could not stop the existing background service.' }
}
# Versioned paths avoid overwriting the base interpreter of an earlier install.
$PayloadId = (Get-FileHash -LiteralPath $ManifestPath -Algorithm SHA256).Hash.Substring(0, 12)
$PythonDir = Join-Path $InstallDir "python-$PayloadId"
if (!(Test-Path -LiteralPath $PythonDir)) {
    $Staging = "$PythonDir.partial-$([Guid]::NewGuid().ToString('N'))"
    Copy-Item -LiteralPath (Join-Path $Offline 'python') -Destination $Staging -Recurse
    Move-Item -LiteralPath $Staging -Destination $PythonDir
}
$InstalledPython = Join-Path $PythonDir 'python.exe'
& $UvPath venv --offline --no-config --no-python-downloads --python $InstalledPython --allow-existing (Join-Path $InstallDir 'venv')
if ($LASTEXITCODE) { throw 'Offline virtual environment creation failed.' }
& $UvPath pip install --offline --no-index --no-config --only-binary :all: --require-hashes --reinstall --find-links $Wheels --python $Python -r $Requirements
if ($LASTEXITCODE) { throw 'Offline package installation failed.' }
& $Python -c "from docx import Document; from pptx import Presentation; from openpyxl import Workbook; import websockets, playwright.async_api, venus_mcp.server; print('MCP and document dependencies verified.')"
if ($LASTEXITCODE) { throw 'Installed dependency import check failed.' }
& $Python -m venus_mcp.installation $SourceDir $InstallDir
if ($LASTEXITCODE) { throw 'Extension copy failed.' }
@'
@echo off
"%~dp0venv\Scripts\python.exe" -m venus_mcp.server %*
pause
'@ | Set-Content (Join-Path $InstallDir 'start.cmd') -Encoding ascii
@'
@echo off
"%~dp0venv\Scripts\python.exe" -m venus_mcp.background %* --install-dir "%~dp0."
'@ | Set-Content (Join-Path $InstallDir 'service.cmd') -Encoding ascii
Write-Host "Installed. Load $InstallDir\extension in chrome://extensions (Developer mode)."
& $Python -m venus_mcp.background install --install-dir $InstallDir @args
if ($LASTEXITCODE) { throw 'Background registration or startup failed; see the reported log path.' }
Write-Host "Background service is ready. You can close this window after copying the connection details."
Write-Host "Status:  `"$InstallDir\service.cmd`" status"
Write-Host "Stop:    `"$InstallDir\service.cmd`" stop"
Write-Host "Restart: `"$InstallDir\service.cmd`" restart"
Write-Host "Disable: `"$InstallDir\service.cmd`" uninstall"
exit 0
