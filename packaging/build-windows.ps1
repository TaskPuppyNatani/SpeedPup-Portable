param(
    [string]$Python = (Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe')
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'A native x86-64 Windows host is required.'
}
$Python = (Resolve-Path -LiteralPath $Python).Path
& $Python -c "import struct,sys; assert sys.platform == 'win32' and struct.calcsize('P') == 8"
if ($LASTEXITCODE -ne 0) { throw 'An x86-64 Windows Python is required.' }

# A fresh, uniquely named environment avoids deleting or repairing an existing one.
$venv = Join-Path $root ('.packaging-venv-windows-' + [guid]::NewGuid().ToString('N'))
$work = Join-Path $root ('build\windows-' + [guid]::NewGuid().ToString('N'))
$dist = Join-Path $work 'dist'
New-Item -ItemType Directory -Path $work -Force | Out-Null
$runtime = Join-Path $work 'runtime'
& $Python -I -B (Join-Path $PSScriptRoot 'provision-python.py') $runtime
if ($LASTEXITCODE -ne 0) { throw 'Pinned CPython provisioning failed.' }
$runtimePython = Join-Path $runtime 'python\python.exe'
& $runtimePython -I -m venv $venv
if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed: $venv" }
$packPython = Join-Path $venv 'Scripts\python.exe'
$report = Join-Path $work 'wheels.json'
& $packPython -I -m pip install --disable-pip-version-check --no-input --require-hashes --only-binary=:all: --force-reinstall --report $report -r (Join-Path $PSScriptRoot 'requirements-windows.txt')
if ($LASTEXITCODE -ne 0) { throw 'Installing packaging dependencies failed.' }
& $packPython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Packaging dependency check failed.' }
$version = & $packPython -c "import pathlib,tomllib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])"
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+(\.\d+){0,3}$') { throw 'Invalid project version.' }
& $packPython (Join-Path $PSScriptRoot 'windows_resources.py') $work
if ($LASTEXITCODE -ne 0) { throw 'Resource generation failed.' }
$previousIcon = $env:SPEEDPUP_WINDOWS_ICON
$previousVersionFile = $env:SPEEDPUP_WINDOWS_VERSION_FILE
$previousPipReport = $env:SPEEDPUP_PIP_REPORT
$env:SPEEDPUP_PIP_REPORT = $report
$env:SPEEDPUP_WINDOWS_ICON = Join-Path $work 'speedpup.ico'
$env:SPEEDPUP_WINDOWS_VERSION_FILE = Join-Path $work 'version.txt'
try {
    & $packPython -I -B -m PyInstaller --noconfirm --clean --distpath $dist --workpath (Join-Path $work 'pyinstaller') (Join-Path $PSScriptRoot 'speedpup.spec')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
} finally {
    $env:SPEEDPUP_WINDOWS_ICON = $previousIcon
    $env:SPEEDPUP_WINDOWS_VERSION_FILE = $previousVersionFile
    $env:SPEEDPUP_PIP_REPORT = $previousPipReport
}
$app = Join-Path $dist 'SpeedPup'
foreach ($file in @('SpeedPup.exe', 'SpeedPupWorker.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $app $file) -PathType Leaf)) { throw "Missing $file" }
}
& $Python -I -B (Join-Path $PSScriptRoot 'verify-sqlite.py') (Join-Path $app 'SpeedPup.exe')
if ($LASTEXITCODE -ne 0) { throw 'Frozen SQLite verification failed.' }
Copy-Item -LiteralPath (Join-Path $root 'LICENSE'), (Join-Path $root 'THIRD_PARTY_NOTICES.md') -Destination $app
Copy-Item -LiteralPath (Join-Path $root 'docs\phase-5d-windows-packaging.md'), (Join-Path $root 'docs\phase-5f2a-sqlite-runtime.md'), (Join-Path $root 'docs\phase-5f2b-distribution.md') -Destination $app
Set-Content -LiteralPath (Join-Path $app 'portable.flag') -Value 'Remove this file to use per-user storage.' -Encoding utf8
$output = Join-Path $root 'dist'
New-Item -ItemType Directory -Path $output -Force | Out-Null
$zip = Join-Path $output "SpeedPup-Portable-$version-windows-x86_64.zip"
if (Test-Path -LiteralPath $zip) { throw "Output already exists: $zip" }
Compress-Archive -LiteralPath $app -DestinationPath $zip
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath ($zip + '.sha256') -Value "$hash  $([IO.Path]::GetFileName($zip))" -Encoding ascii
Write-Output "Artifact $zip"
Write-Output "SHA256 $hash"
Write-Output "Bytes $((Get-Item -LiteralPath $zip).Length)"
& $packPython -c "import sys,sqlite3,platform,PyInstaller,PySide6,psutil; print('Python',sys.version,'architecture',platform.machine(),'SQLite',sqlite3.sqlite_version,'PyInstaller',PyInstaller.__version__,'PySide6',PySide6.__version__,'psutil',psutil.__version__)"
if ($LASTEXITCODE -ne 0) { throw 'Runtime metadata collection failed.' }
Write-Output "Packaging environment $venv"
