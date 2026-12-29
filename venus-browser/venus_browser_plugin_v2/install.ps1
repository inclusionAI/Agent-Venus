# Windows PowerShell 5.1 or PowerShell 7. Keep this file beside local-mcp.
$ErrorActionPreference = 'Stop'
$SourceDir = $PSScriptRoot
$InstallDir = if ($env:VENUS_INSTALL_DIR) { $env:VENUS_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA 'VenusMcp' }
$DownloadSource = if ($env:VENUS_DOWNLOAD_SOURCE) { $env:VENUS_DOWNLOAD_SOURCE } else { 'china' }
$Architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$BinDir = Join-Path $InstallDir 'bin'
$LocalUv = Join-Path $BinDir 'uv.exe'
$Venv = Join-Path $InstallDir 'venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Offline = Join-Path $SourceDir 'offline'
$IsOffline = Test-Path -LiteralPath $Offline -PathType Container
$UsePip = $false

function Test-VenusVenv {
    if (!(Test-Path -LiteralPath (Join-Path $Venv 'Scripts\pythonw.exe'))) { return $false }
    try {
        & $Python -I -c 'import os, sys; sys.exit(sys.version_info < (3,11) or sys.prefix == sys.base_prefix or not os.path.samefile(sys.prefix, sys.argv[1]))' $Venv *> $null
        if ($LASTEXITCODE) { return $false }
        & $Python -I -c "import importlib.util, sys; sys.exit(importlib.util.find_spec('pip') is None)" *> $null
        if ($LASTEXITCODE) {
            # uv usually creates environments without pip. Seed it offline on upgrade.
            & $Python -I -m ensurepip --upgrade *> $null
            if ($LASTEXITCODE) { return $false }
        }
        & $Python -I -m pip --version *> $null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Initialize-VenusVenv {
    if (Test-Path -LiteralPath $Venv) { return (Test-VenusVenv) }
    foreach ($Name in 'python.exe','py.exe','python3.exe') {
        $Candidates = Get-Command $Name -CommandType Application -All -ErrorAction SilentlyContinue
        foreach ($Candidate in $Candidates) {
            # Do not open the Microsoft Store via an uninstalled Python alias.
            if ($Candidate.Source -match '[\\/]WindowsApps[\\/]python3?\.exe$') { continue }
            $Prefix = @()
            if ($Name -eq 'py.exe') { $Prefix = @('-3') }
            try {
                & $Candidate.Source @Prefix -I -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3,11))' *> $null
                if ($LASTEXITCODE) { continue }
            } catch { continue }
            # Never remove an existing environment when probing interpreters.
            New-Item -ItemType Directory -Path $Venv | Out-Null
            try {
                & $Candidate.Source @Prefix -I -m venv $Venv | Out-Host
                if (!$LASTEXITCODE -and (Test-VenusVenv)) { return $true }
            } catch { Write-Warning $_.Exception.Message }
            Remove-Item -LiteralPath $Venv -Recurse -Force
        }
    }
    return $false
}

function Install-VenusUvWheel([string]$IndexUrl) {
    # uv wheels contain standalone executables; .NET extraction needs no Python.
    $WheelPlatform = switch ($Architecture) {
        'AMD64' { 'win_amd64' }
        'ARM64' { 'win_arm64' }
        default { throw "Unsupported Windows processor architecture: $Architecture. Use Windows x64 or ARM64." }
    }
    $IndexUri = [Uri]$IndexUrl
    if ($IndexUri.Scheme -ne 'https') { throw 'The uv wheel index must use HTTPS.' }
    Write-Host "Downloading uv for $WheelPlatform from $IndexUrl"
    $Page = Invoke-WebRequest -UseBasicParsing -Uri $IndexUri -TimeoutSec 60
    $Candidates = foreach ($Link in [regex]::Matches($Page.Content, 'href=["'']([^"'']+)["'']')) {
        $Href = [System.Net.WebUtility]::HtmlDecode($Link.Groups[1].Value)
        $Uri = [Uri]::new($IndexUri, $Href)
        $Name = [IO.Path]::GetFileName($Uri.AbsolutePath)
        if ($Uri.Scheme -eq 'https' -and $Name -match "^uv-(\d+\.\d+\.\d+)-py3-none-$WheelPlatform\.whl$") {
            $Version = [Version]$Matches[1]
            if ($Uri.Fragment -match '^#sha256=([a-fA-F0-9]{64})$') {
                [PSCustomObject]@{ Version=$Version; Url=$Uri.AbsoluteUri; Hash=$Matches[1]; Name=$Name }
            }
        }
    }
    $Selected = $Candidates | Sort-Object Version -Descending | Select-Object -First 1
    if (!$Selected) { throw "No stable uv wheel with a SHA256 checksum found for $WheelPlatform at $IndexUrl" }
    $TempDir = Join-Path ([IO.Path]::GetTempPath()) ('venus-uv-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $TempDir | Out-Null
    try {
        $Archive = Join-Path $TempDir 'uv.zip'
        Write-Host "Downloading $($Selected.Name)"
        Invoke-WebRequest -UseBasicParsing -Uri $Selected.Url -OutFile $Archive -TimeoutSec 180
        if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $Selected.Hash) {
            throw 'uv download checksum mismatch. The executable will not be installed.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $Zip = [IO.Compression.ZipFile]::OpenRead($Archive)
        try {
            $Executables = @($Zip.Entries | Where-Object { $_.FullName -match '/scripts/(uv|uvx|uvw)\.exe$' })
            if (@($Executables | Where-Object { $_.Name -eq 'uv.exe' }).Count -ne 1) {
                throw 'The downloaded wheel does not contain exactly one uv.exe.'
            }
            foreach ($Entry in $Executables) {
                [IO.Compression.ZipFileExtensions]::ExtractToFile($Entry, (Join-Path $TempDir $Entry.Name), $true)
            }
            $Names = @($Executables | ForEach-Object { $_.Name })
        } finally { $Zip.Dispose() }
        & (Join-Path $TempDir 'uv.exe') --version
        if ($LASTEXITCODE) { throw 'Downloaded uv could not run on this computer.' }
        New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
        foreach ($Name in $Names) {
            Copy-Item -LiteralPath (Join-Path $TempDir $Name) -Destination (Join-Path $BinDir $Name) -Force
        }
    } finally { Remove-Item -LiteralPath $TempDir -Recurse -Force -ErrorAction SilentlyContinue }
}

function Install-VenusUv {
    if ($env:VENUS_UV_INSTALLER_URL -or $env:UV_DOWNLOAD_URL) {
        $Url = $env:VENUS_UV_INSTALLER_URL
        if (!$Url) { $Url = 'https://astral.sh/uv/0.9.5/install.ps1' }
        if (([uri]$Url).Scheme -ne 'https') { throw 'The uv installer must use HTTPS.' }
        $Installer = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName() + '.ps1')
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Installer -TimeoutSec 180
            $env:UV_INSTALL_DIR = $BinDir
            $env:UV_NO_MODIFY_PATH = '1'
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Installer
            if ($LASTEXITCODE -or !(Test-Path -LiteralPath $LocalUv)) { throw 'uv installation failed' }
        } finally { Remove-Item -LiteralPath $Installer -ErrorAction SilentlyContinue }
    } elseif ($env:VENUS_UV_WHEEL_INDEX) {
        Install-VenusUvWheel $env:VENUS_UV_WHEEL_INDEX
    } elseif ($DownloadSource -eq 'china') {
        try { Install-VenusUvWheel 'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple/uv/' }
        catch {
            Write-Warning "uv mirror failed. Retrying from PyPI. $($_.Exception.Message)"
            Install-VenusUvWheel 'https://pypi.org/simple/uv/'
        }
    } else {
        Install-VenusUvWheel 'https://pypi.org/simple/uv/'
    }
    $script:UvPath = $LocalUv
}

function Initialize-VenusUv {
    $Cached = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $LocalUv) { $script:UvPath = $LocalUv }
    elseif ($Cached) { $script:UvPath = $Cached.Source }
    else { Install-VenusUv }
    $Managed = $false
    try {
        & $UvPath python find --managed-python --no-python-downloads 3.12 *> $null
        $Managed = $LASTEXITCODE -eq 0
    } catch { $Managed = $false }
    if (!$Managed) {
        $AutoMirror = $DownloadSource -eq 'china' -and !$env:UV_PYTHON_INSTALL_MIRROR
        if ($AutoMirror) { $env:UV_PYTHON_INSTALL_MIRROR = 'https://mirrors.ustc.edu.cn/github-release/astral-sh/python-build-standalone' }
        & $UvPath python install 3.12
        if ($LASTEXITCODE -and $AutoMirror) {
            Write-Warning 'Python mirror failed. Retrying from the official source.'
            $env:UV_PYTHON_INSTALL_MIRROR = $null
            & $UvPath python install 3.12
        }
        if ($LASTEXITCODE) { throw 'Python installation failed' }
    }
    & $UvPath --version
    if ($LASTEXITCODE) { throw 'uv could not start' }
}

function Install-VenusPackages {
    $Package = Join-Path $SourceDir 'local-mcp'
    if ($UsePip) {
        $env:PIP_USER = $null
        $env:PIP_TARGET = $null
        $env:PIP_PREFIX = $null
        if ($env:UV_DEFAULT_INDEX) { $env:PIP_INDEX_URL = $env:UV_DEFAULT_INDEX }
        elseif ($env:UV_INDEX_URL) { $env:PIP_INDEX_URL = $env:UV_INDEX_URL }
        & $Python -I -m pip --disable-pip-version-check --require-virtualenv install --no-user $Package
    } else {
        & $UvPath pip install --reinstall-package venus-local-mcp --python $Python $Package
    }
}

# Restore environment overrides even when run from an existing PowerShell window.
$Saved = @{}
foreach ($Key in 'UV_INSTALL_DIR','UV_NO_MODIFY_PATH','UV_PYTHON_INSTALL_MIRROR','UV_DEFAULT_INDEX','PIP_INDEX_URL','PIP_TARGET','PIP_PREFIX','PIP_USER') {
    $Saved[$Key] = [Environment]::GetEnvironmentVariable($Key)
}
try {
    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    if ($IsOffline) {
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
    } else {
        if ($DownloadSource -notin 'china','official') { throw "Unknown VENUS_DOWNLOAD_SOURCE: $DownloadSource" }
        Write-Host "Download source: $DownloadSource (explicit mirror variables take precedence)"
        $UsePip = Initialize-VenusVenv
        if ($UsePip) {
            Write-Host "Using local Python and private venv: $Venv"
            & $Python -I --version
        } else {
            Write-Host 'No usable Python 3.11+ venv with pip. Preparing Python 3.12 with uv.'
            Initialize-VenusUv
        }
    }

    if (Test-Path -LiteralPath (Join-Path $Venv 'Scripts\venus-mcp-service.exe')) {
        & $Python -m venus_mcp.background stop --install-dir $InstallDir
        if ($LASTEXITCODE) { throw 'Could not stop the existing background service' }
    }
    if ($IsOffline) {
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
    } else {
        if (!$UsePip) {
            & $UvPath venv --python 3.12 --allow-existing $Venv
            if ($LASTEXITCODE) { throw 'Virtual environment creation failed' }
        }
        $AutoIndex = $DownloadSource -eq 'china' -and !$env:UV_DEFAULT_INDEX -and !$env:UV_INDEX_URL -and !($UsePip -and $env:PIP_INDEX_URL)
        if ($AutoIndex) { $env:UV_DEFAULT_INDEX = 'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple' }
        Install-VenusPackages
        if ($LASTEXITCODE -and $AutoIndex) {
            Write-Warning 'Package mirror failed. Retrying from PyPI.'
            $env:UV_DEFAULT_INDEX = 'https://pypi.org/simple'
            Install-VenusPackages
        }
        if ($LASTEXITCODE) { throw 'MCP installation failed' }
    }
} finally {
    foreach ($Key in $Saved.Keys) { [Environment]::SetEnvironmentVariable($Key, $Saved[$Key]) }
}

& $Python -c "from docx import Document; from pptx import Presentation; from openpyxl import Workbook; import websockets, playwright.async_api, venus_mcp.server; print('MCP and document dependencies verified.')"
if ($LASTEXITCODE) { throw 'Installed dependency import check failed.' }
& $Python -m venus_mcp.installation $SourceDir $InstallDir
if ($LASTEXITCODE) { throw 'Extension copy failed.' }
@'
@echo off
"%~dp0venv\Scripts\python.exe" -m venus_mcp.server %*
pause
'@ | Set-Content -LiteralPath (Join-Path $InstallDir 'start.cmd') -Encoding ascii
@'
@echo off
"%~dp0venv\Scripts\python.exe" -m venus_mcp.background %* --install-dir "%~dp0."
'@ | Set-Content -LiteralPath (Join-Path $InstallDir 'service.cmd') -Encoding ascii
Write-Host "Installed. Load $InstallDir\extension in chrome://extensions (Developer mode)."
& $Python -m venus_mcp.background install --install-dir $InstallDir @args
if ($LASTEXITCODE) { throw 'Background registration or startup failed; see the reported log path.' }
Write-Host "Background service is ready. You can close this window after copying the connection details."
Write-Host "Status:  `"$InstallDir\service.cmd`" status"
Write-Host "Stop:    `"$InstallDir\service.cmd`" stop"
Write-Host "Restart: `"$InstallDir\service.cmd`" restart"
Write-Host "Disable: `"$InstallDir\service.cmd`" uninstall"
