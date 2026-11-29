param(
    [Parameter(Mandatory = $true)][string]$Zip,
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$checksum = (Get-Content -LiteralPath ($Zip + '.sha256') -Raw).Trim().Split(' ')[0]
$actual = (Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($checksum -ne $actual) { throw 'SHA-256 mismatch.' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($Zip)
try {
    foreach ($entry in $archive.Entries) {
        $name = $entry.FullName.Replace('\', '/')
        if ($name.StartsWith('/') -or $name -match '(^|/)\.\.(/|$)' -or $name.Contains(':')) {
            throw "Unsafe ZIP member: $name"
        }
        if ($name -match '(?i)(^|/)(\.venv|tests|__pycache__|portable-data)(/|$)|\.sqlite3|\.log$|mockup|policy.*\.md$') {
            throw "Unexpected ZIP member: $name"
        }
    }
} finally { $archive.Dispose() }
$extract = Join-Path ([IO.Path]::GetTempPath()) ('SpeedPup verification ' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath $Zip -DestinationPath $extract
$app = Join-Path $extract 'SpeedPup'
foreach ($name in @('SpeedPup.exe', 'SpeedPupWorker.exe', 'portable.flag', 'LICENSE', 'THIRD_PARTY_NOTICES.md')) {
    if (-not (Test-Path -LiteralPath (Join-Path $app $name) -PathType Leaf)) { throw "Missing $name" }
}
foreach ($name in @('SpeedPup.exe', 'SpeedPupWorker.exe')) {
    $stream = [IO.File]::OpenRead((Join-Path $app $name))
    try {
        $reader = [IO.BinaryReader]::new($stream)
        if ($reader.ReadUInt16() -ne 0x5a4d) { throw "$name has no DOS header" }
        $stream.Position = 0x3c
        $pe = $reader.ReadUInt32()
        $stream.Position = $pe
        if ($reader.ReadUInt32() -ne 0x4550 -or $reader.ReadUInt16() -ne 0x8664) { throw "$name is not x86-64 PE" }
    } finally { $stream.Dispose() }
}
& $Python -I -B (Join-Path $PSScriptRoot 'verify-sqlite.py') (Join-Path $app 'SpeedPup.exe')
if ($LASTEXITCODE -ne 0) { throw 'Frozen SQLite verification failed.' }
Push-Location $extract
try {
    & (Join-Path $app 'SpeedPupWorker.exe') --speedpup-worker system-dns localhost
    if ($LASTEXITCODE -ne 0) { throw 'Frozen DNS worker failed.' }
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & (Join-Path $app 'SpeedPupWorker.exe') --speedpup-worker invalid 2>&1 | Out-Host
        $workerExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $savedPreference
    }
    if ($workerExit -ne 2) { throw 'Malformed worker request was not rejected.' }
} finally { Pop-Location }
$workerInfo = [Diagnostics.ProcessStartInfo]::new()
$workerInfo.FileName = Join-Path $app 'SpeedPupWorker.exe'
$workerInfo.Arguments = '--speedpup-worker load download 24'
$workerInfo.UseShellExecute = $false
$workerInfo.CreateNoWindow = $true
$workerInfo.RedirectStandardInput = $true
$workerInfo.RedirectStandardOutput = $true
$workerInfo.RedirectStandardError = $true
$workerInfo.EnvironmentVariables['SPEEDPUP_DIAGNOSTIC_SERVER_STDIN'] = '1'
$workerProcess = [Diagnostics.Process]::Start($workerInfo)
try {
    $workerProcess.StandardInput.Write('invalid-json')
    $workerProcess.StandardInput.Close()
    if (-not $workerProcess.WaitForExit(15000)) { throw 'Malformed load request timed out.' }
    if ($workerProcess.ExitCode -eq 0) { throw 'Malformed load request was accepted.' }
} finally {
    if (-not $workerProcess.HasExited) { $workerProcess.Kill(); $workerProcess.WaitForExit() }
    $workerProcess.Dispose()
}
$localData = Join-Path $extract 'local app data'
$override = Join-Path $extract 'explicit data'
$savedLocal = $env:LOCALAPPDATA
$savedOverride = $env:SPEEDPUP_DATA_DIR
try {
    $env:LOCALAPPDATA = $localData
    foreach ($mode in @('portable', 'override', 'standard')) {
        $env:SPEEDPUP_DATA_DIR = if ($mode -eq 'override') { $override } else { $null }
        if ($mode -eq 'standard') { Remove-Item -LiteralPath (Join-Path $app 'portable.flag') }
        $process = Start-Process -FilePath (Join-Path $app 'SpeedPup.exe') -WorkingDirectory $extract -PassThru
        try {
            $deadline = [DateTime]::UtcNow.AddSeconds(15)
            do {
                $process.Refresh()
                if ($process.HasExited) {
                    throw "GUI exited $($process.ExitCode) during startup for $mode"
                }
                if ($process.MainWindowHandle -ne 0) { break }
                Start-Sleep -Milliseconds 200
            } while ([DateTime]::UtcNow -lt $deadline)

            if ($process.MainWindowHandle -eq 0) {
                throw "GUI window did not appear within 15 seconds for $mode"
            }
            if ($mode -eq 'portable' -and -not (Test-Path -LiteralPath (Join-Path $app 'SpeedPup-data\history.sqlite3') -PathType Leaf)) {
                throw 'Portable history database missing.'
            }
            if ($mode -eq 'override' -and -not (Test-Path -LiteralPath $override -PathType Container)) {
                throw 'Override storage directory missing.'
            }
            if (-not $process.CloseMainWindow() -or -not $process.WaitForExit(15000)) { throw "GUI did not close for $mode" }
            if ($process.ExitCode -ne 0) { throw "GUI exited $($process.ExitCode) for $mode" }
        } finally {
            $process.Refresh()
            if (-not $process.HasExited) { $process.Kill(); $process.WaitForExit() }
        }
    }
} finally {
    $env:LOCALAPPDATA = $savedLocal
    $env:SPEEDPUP_DATA_DIR = $savedOverride
}
Write-Output "Checksum, worker, GUI, and storage checks passed. Extracted files: $extract"
Write-Output 'Load cancellation, helper failure, process cleanup, and interactive behavior require further verification.'
