$ErrorActionPreference = 'Stop'
$SourceDir = $PSScriptRoot
$InstallDir = if ($env:VENUS_INSTALL_DIR) { $env:VENUS_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA 'VenusMcp' }
$DownloadSource = if ($env:VENUS_DOWNLOAD_SOURCE) { $env:VENUS_DOWNLOAD_SOURCE } else { 'china' }
$UseUvWheel = $DownloadSource -eq 'china' -and !$env:VENUS_UV_INSTALLER_URL -and !$env:UV_DOWNLOAD_URL
switch ($DownloadSource) {
    'china' {
        $UvInstallerUrl = if ($env:VENUS_UV_INSTALLER_URL) { $env:VENUS_UV_INSTALLER_URL } else { 'https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease/uv-installer.ps1' }
        if (!$env:UV_DOWNLOAD_URL) { $env:UV_DOWNLOAD_URL = 'https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease' }
        if (!$env:UV_PYTHON_INSTALL_MIRROR) { $env:UV_PYTHON_INSTALL_MIRROR = 'https://mirrors.ustc.edu.cn/github-release/astral-sh/python-build-standalone' }
        if (!$env:UV_DEFAULT_INDEX -and !$env:UV_INDEX_URL) { $env:UV_DEFAULT_INDEX = 'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple' }
    }
    'official' {
        $UvInstallerUrl = if ($env:VENUS_UV_INSTALLER_URL) { $env:VENUS_UV_INSTALLER_URL } else { 'https://astral.sh/uv/0.9.5/install.ps1' }
    }
    default { throw "Unknown VENUS_DOWNLOAD_SOURCE: $DownloadSource (use china or official)" }
}
Write-Host "Download source: $DownloadSource (explicit mirror environment variables take precedence)"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$LocalUv = Join-Path $InstallDir 'bin\uv.exe'
$UvBootstrapped = $false
function Install-VenusUv {
    if ($UseUvWheel) {
        & (Join-Path $SourceDir 'install-uv.ps1') -BinDir (Join-Path $InstallDir 'bin')
        if (!(Test-Path -LiteralPath $LocalUv)) { throw 'uv installation failed' }
        $script:UvPath = $LocalUv
        $script:UvBootstrapped = $true
        return
    }
    $Installer = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName() + '.ps1')
    $PreviousInstallDir = $env:UV_INSTALL_DIR
    $PreviousModifyPath = $env:UV_NO_MODIFY_PATH
    try {
        Invoke-WebRequest -UseBasicParsing $UvInstallerUrl -OutFile $Installer -TimeoutSec 180
        $env:UV_INSTALL_DIR = Join-Path $InstallDir 'bin'
        $env:UV_NO_MODIFY_PATH = '1'
        & $Installer
        if (!(Test-Path $LocalUv)) { throw 'uv installation failed' }
        $script:UvPath = $LocalUv
        $script:UvBootstrapped = $true
    } finally {
        Remove-Item $Installer -ErrorAction SilentlyContinue
        $env:UV_INSTALL_DIR = $PreviousInstallDir
        $env:UV_NO_MODIFY_PATH = $PreviousModifyPath
    }
}
$Uv = Get-Command uv -ErrorAction SilentlyContinue
if (Test-Path $LocalUv) {
    $UvPath = $LocalUv
} elseif ($Uv) {
    $UvPath = $Uv.Source
} else {
    Install-VenusUv
}
try {
    & $UvPath python find --managed-python --no-python-downloads 3.12 *> $null
    $PythonFound = $LASTEXITCODE -eq 0
} catch {
    $PythonFound = $false
}
if (!$PythonFound) {
    if ($DownloadSource -eq 'china' -and !$UvBootstrapped) {
        Write-Host 'Refreshing installer metadata from the mirror before downloading Python.'
        Install-VenusUv
    }
    & $UvPath python install 3.12
    if ($LASTEXITCODE) { throw 'Python installation failed' }
}
& $UvPath --version
$ServiceManager = Join-Path $InstallDir 'venv\Scripts\venus-mcp-service.exe'
if (Test-Path $ServiceManager) {
    & $ServiceManager stop --install-dir $InstallDir
    if ($LASTEXITCODE) { throw 'Could not stop the existing background service' }
}
$Python = Join-Path $InstallDir 'venv\Scripts\python.exe'
& $UvPath venv --python 3.12 --allow-existing (Join-Path $InstallDir 'venv')
if ($LASTEXITCODE) { throw 'Virtual environment creation failed' }
& $UvPath pip install --reinstall-package venus-local-mcp --python $Python (Join-Path $SourceDir 'local-mcp')
if ($LASTEXITCODE) { throw 'MCP installation failed' }
& $Python -m venus_mcp.installation $SourceDir $InstallDir
if ($LASTEXITCODE) { throw 'Extension copy failed' }
@'
@echo off
"%~dp0venv\Scripts\venus-mcp.exe" %*
pause
'@ | Set-Content (Join-Path $InstallDir 'start.cmd') -Encoding ascii
@'
@echo off
"%~dp0venv\Scripts\venus-mcp-service.exe" %* --install-dir "%~dp0."
'@ | Set-Content (Join-Path $InstallDir 'service.cmd') -Encoding ascii
Write-Host "Installed. Load $InstallDir\extension in chrome://extensions (Developer mode)."
Write-Host "Manage background service: $InstallDir\service.cmd status | restart | stop | uninstall"
& $ServiceManager install --install-dir $InstallDir @args
if ($LASTEXITCODE) { throw 'Background registration or startup failed; see the reported log path' }
