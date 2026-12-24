param(
    [Parameter(Mandatory=$true)][string]$BinDir,
    [string]$IndexUrl = $(if ($env:VENUS_UV_WHEEL_INDEX) { $env:VENUS_UV_WHEEL_INDEX } else { 'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple/uv/' })
)
$ErrorActionPreference = 'Stop'
# uv wheels contain standalone executables; .NET extraction needs no Python.
$Architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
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
