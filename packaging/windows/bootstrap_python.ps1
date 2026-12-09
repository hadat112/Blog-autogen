#requires -Version 5.1
param([Parameter(Mandatory = $true)][string]$ProjectRoot)
$ErrorActionPreference = 'Stop'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

try {
    $ProjectRoot = [IO.Path]::GetFullPath($ProjectRoot)
    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'pyproject.toml'))) {
        throw 'Extract the complete release before installing Python.'
    }
    if (Test-Path -LiteralPath (Join-Path $ProjectRoot '.venv')) {
        throw 'The .venv folder already exists. Rename the incomplete environment and rerun install.'
    }
    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA is unavailable for this Windows user.' }
    $bootstrapRoot = Join-Path $env:LOCALAPPDATA 'StoryAutogen'
    $uvVersion = '0.13.13'
    $tools = Join-Path $bootstrapRoot ('tools\uv-' + $uvVersion)
    $uvExe = Join-Path $tools 'uv.exe'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $bootstrapRoot 'python'
    if (-not [Environment]::Is64BitOperatingSystem) { throw '64-bit Windows (x64 or ARM64) is required.' }
    $machineArch = [Environment]::GetEnvironmentVariable('PROCESSOR_ARCHITECTURE', [EnvironmentVariableTarget]::Machine)
    if (-not $machineArch) { $machineArch = $env:PROCESSOR_ARCHITECTURE }
    if ($machineArch -eq 'ARM64') {
        $asset = 'uv-aarch64-pc-windows-msvc.zip'
        $archiveHash = 'c01879cbb34ff21add63abe9a3ff44ce164eebf630b559b9a0fc3776604a86b9'
        $executableHash = '61f65be01fdd01dbb2db6dd084f3a075da4743fab7a7b4b47b9ff1eae121a424'
    } else {
        $asset = 'uv-x86_64-pc-windows-msvc.zip'
        $archiveHash = 'b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a'
        $executableHash = '4a12fcdd93f9502ee58f5919c4492c70ceeff9380990f5a8eb296837afa2defd'
    }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    New-Item -ItemType Directory -Path $tools -Force | Out-Null
    $verified = (Test-Path -LiteralPath $uvExe) -and ((Get-FileHash -LiteralPath $uvExe -Algorithm SHA256).Hash.ToLowerInvariant() -eq $executableHash)
    if (-not $verified) {
        Write-Host 'Preparing the verified Python downloader from Astral...'
        $staging = Join-Path $tools ([Guid]::NewGuid().ToString())
        New-Item -ItemType Directory -Path $staging | Out-Null
        try {
            $archive = Join-Path $staging 'uv.zip'
            $url = 'https://github.com/astral-sh/uv/releases/download/' + $uvVersion + '/' + $asset
            Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
            if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $archiveHash) {
                throw 'Downloader archive checksum mismatch. Nothing was executed.'
            }
            $unpacked = Join-Path $staging 'unpacked'
            Expand-Archive -LiteralPath $archive -DestinationPath $unpacked
            $executables = @(Get-ChildItem -LiteralPath $unpacked -Filter uv.exe -Recurse -File)
            if ($executables.Count -ne 1 -or (Get-FileHash -LiteralPath $executables[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant() -ne $executableHash) {
                throw 'Downloader executable checksum mismatch. Nothing was executed.'
            }
            Move-Item -LiteralPath $executables[0].FullName -Destination $uvExe -Force
        } finally {
            Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    $uvInfo = & $uvExe --version
    if ($LASTEXITCODE -ne 0 -or $uvInfo -notmatch '^uv 0\.13\.13(?:\s|$)') {
        throw 'Unexpected Python downloader version. Remove its StoryAutogen tools folder and retry.'
    }
    Write-Host 'Python 3.11 is missing. Downloading a user-local Python 3.11 runtime...'
    & $uvExe python install 3.11 --no-bin --no-registry
    if ($LASTEXITCODE -ne 0) { throw 'Python download failed. Check access to GitHub/Astral and rerun install.' }
    $pythonPaths = @(& $uvExe python find 3.11 --managed-python --no-project)
    if ($LASTEXITCODE -ne 0 -or $pythonPaths.Count -eq 0) { throw 'Downloaded Python 3.11 could not be located.' }
    $pythonExe = ([string]$pythonPaths[-1]).Trim()
    if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Downloaded Python executable is unavailable.' }
    & $pythonExe -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'
    if ($LASTEXITCODE -ne 0) { throw 'The downloaded Python is not version 3.11.' }
    & $pythonExe -m venv (Join-Path $ProjectRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the application environment.' }
    Write-Host 'Python 3.11 and .venv are ready. Continuing application installation...'
    exit 0
} catch {
    Write-Host ('PYTHON SETUP FAILED: ' + $_.Exception.Message)
    Write-Host 'Your story database and account settings were not changed.'
    exit 1
}
