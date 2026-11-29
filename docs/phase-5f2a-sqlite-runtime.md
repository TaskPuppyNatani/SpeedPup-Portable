# Phase 5F.2A — SQLite in frozen packages

Release packaging uses Astral's [Python Build Standalone 20261123 release](https://github.com/astral-sh/python-build-standalone/releases/tag/20261123):
CPython 3.12.16 with SQLite 3.54.1, for Linux x86-64, Windows x86-64,
macOS arm64 and macOS x86-64. The source ID is
`2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76`.
This upstream release contains the [WAL-reset correction](https://sqlite.org/wal.html#walresetbug).
The pinned archive and original binary SHA-256 values are in
`src/speedpup/core/release_sqlite.py`.

The same upstream project supplies each native interpreter. This retains
the standard-library `sqlite3` binding and avoids custom CPython builds
and locally substituted SQLite libraries. SQLite is built into CPython
on Linux and macOS. On Windows, the unchanged upstream `_sqlite3.pyd`
imports `sqlite3.dll` from the bundled runtime. Source installs continue
using their own Python. WAL, schema, and storage ownership are unaffected.

## Build and verify

The existing build commands use an available Python 3.11+ as a bootstrap
only. The provisioner checks the archive SHA-256 before extraction into a
fresh runtime directory. The build installs the existing packaging
requirements in a venv based on that archive. To use a local copy of the
exact archive instead of fetching it, set `SPEEDPUP_PYTHON_ARCHIVE` to its
absolute path. The same SHA-256 check applies.

The spec verifies the build Python's SQLite identity and the original
SQLite binary selected for collection, and includes the approved input's
provenance record. The frozen probe runs before GUI, worker dispatch,
and application storage. It queries an in-memory connection through
`sqlite3`, records the SQL version and source ID, architecture, bundled
binary identity and SHA-256, and exits nonzero on a mismatch.
On Unix, PyInstaller may rewrite or sign the shared libpython. The spec
checks the original bytes, while the probe identifies and hashes the
actual bundled shared library after those transformations.
The Windows probe also checks the Windows extension and DLL against the
original hashes. The verifier prints the report and removes its private
temporary directory.

### Linux x86-64

From the repository root on a native Linux host:

```bash
set -o pipefail
release_logs=$(mktemp -d /tmp/speedpup-sqlite-linux.XXXXXXXX)
packaging/build-appimage.sh --rebuild 2>&1 | tee "$release_logs/build.log"
```

The build probes the one-directory executable and the completed AppImage
before moving the AppImage into its release filename. To verify a copy:

```bash
set -o pipefail
release_logs=$(mktemp -d /tmp/speedpup-sqlite-appimage.XXXXXXXX)
APPIMAGE_EXTRACT_AND_RUN=1 python3 -I -B packaging/verify-sqlite.py \
    dist/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage 2>&1 | tee "$release_logs/probe.log"
```

### Windows x86-64

From the repository root on native Windows, with the existing development
Python available at `.venv\Scripts\python.exe`:

```powershell
$releaseLogs = Join-Path ([IO.Path]::GetTempPath()) ('speedpup-sqlite-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $releaseLogs | Out-Null
& powershell.exe -NoProfile -File packaging/build-windows.ps1 2>&1 |
    Tee-Object -FilePath (Join-Path $releaseLogs 'build.log')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& powershell.exe -NoProfile -File packaging/verify-windows.ps1 `
    -Zip dist/SpeedPup-Portable-0.1.0-windows-x86_64.zip `
    -Python .venv/Scripts/python.exe 2>&1 |
    Tee-Object -FilePath (Join-Path $releaseLogs 'verify.log')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

The Windows verifier runs the probe on the extracted windowed executable.
The console diagnostic helper remains dedicated to diagnostic workers.

### macOS arm64 and x86-64

Run on each corresponding native Mac or runner:

```bash
set -o pipefail
release_logs=$(mktemp -d "${TMPDIR:-/tmp}/speedpup-sqlite-macos.XXXXXXXX")
arch=$(uname -m)
packaging/build-macos.sh --arch "$arch" --metadata-out "$release_logs/metadata.txt" \
    2>&1 | tee "$release_logs/build.log" &&
packaging/verify-macos-bundle.sh --arch "$arch" --development \
    --app "dist/macos-$arch/SpeedPup Portable.app" \
    --zip "dist/SpeedPup-Portable-0.1.0-macos-$arch.zip" \
    2>&1 | tee "$release_logs/verify.log"
```

The verifier runs the probe on the app extracted from the distributable ZIP.
Retain the reports and artifact checksums for the coordinated release gate.
The controlled one-directory Linux check does not replace native verification
of the final Linux AppImage, Windows ZIP, or either macOS ZIP.
