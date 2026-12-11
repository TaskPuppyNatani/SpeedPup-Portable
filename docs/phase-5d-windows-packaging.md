# Windows portable packaging

Build and run the portable ZIP on a Windows machine with the supported
x64 Microsoft Visual C++ v14 Redistributable installed. Portable mode
controls storage. The Microsoft runtime is a system prerequisite on
each host that runs the ZIP.
[Microsoft’s official runtime download](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist#latest-supported-redistributable-version)

Build on native x86-64 Windows using Python 3.11 or later to bootstrap the [pinned release runtime](phase-5f2a-sqlite-runtime.md). Run `packaging/build-windows.ps1` from PowerShell. It creates a fresh isolated packaging environment and installs the exact versions in `packaging/requirements-windows.txt`. Each attempt uses a new environment and build directory. The script verifies SQLite inside the frozen GUI before archiving, and the ZIP verifier repeats the probe after extracting it.

The script generates an ICO from `assets/TPK-Logo.png`, derives executable version information from `pyproject.toml`, builds the GUI and console worker, and writes the versioned ZIP and SHA-256 file under `dist`. It refuses to overwrite an existing ZIP. The ZIP contains the application directory, `_internal` runtime, license and notices, this document, and `portable.flag`.

`SpeedPup.exe` is the windowed application. `SpeedPupWorker.exe` is the console-capable bundled helper used for DNS and diagnostic load processes. The GUI locates it beside its own executable and launches it without a console window. Worker requests are dispatched before GUI and storage initialization.

An explicit `SPEEDPUP_DATA_DIR` takes precedence. With `portable.flag` beside the executable, history and settings reside in sibling `SpeedPup-data`. Remove the marker to use standard per-user storage. A storage error is reported without silently switching locations. Keep the entire application directory together when moving it.

Run `packaging/verify-windows.ps1 -Zip <zip-path>` to check the SHA-256, archive members, x86-64 executable headers, basic frozen worker requests, GUI startup and shutdown in three storage modes, portable database creation, and override directory creation in a new extracted temporary directory. Standard history is initialized lazily and must be checked through interactive persistence. Load cancellation, helper failure, process cleanup, signing, and release readiness require additional verification. Verification evidence must be recorded from the actual build and test runs.

For interactive acceptance, extract the ZIP into a directory containing spaces and launch `SpeedPup.exe` from a different working directory. Confirm the branding and that no console appears. Run a speed test and diagnostics, start and stop monitoring, and cancel a running operation. Confirm history persists after closing and reopening. Repeat after relocating the directory, after removing the portable marker, and with an explicit `SPEEDPUP_DATA_DIR`. Confirm portable data appears beside the executable and standard/override data appears in the selected location. Restore the marker before using portable mode again.

The [distribution review](phase-5f2b-distribution.md) is required for public
release verification. Use `-Development` only to collect an inventory and
run the development checks. Windows signing, supported Windows versions,
and SQLite/WAL safety on target removable media also require release review.

## External runtime acceptance

The reviewed unsigned v0.1.0 Windows ZIP was built from
`676a3f6e97cdd340e221fce894d5184b7b2c365a`. Its recorded native acceptance
includes strict distribution verification, the frozen SQLite 3.54.1 probe,
system-directory runtime loading, Qt plugin replacement, active cancellation,
and missing-helper handling. The procedure below is for future candidates.
The supported Windows version range and broader removable-media compatibility
remain unverified. [Windows corresponding source](https://github.com/TaskPuppyNatani/SpeedPup-Portable/releases/tag/v0.1.0-windows-sources)

The Windows build excludes `MSVCP140.dll`, `MSVCP140_1.dll`,
`MSVCP140_2.dll`, `VCRUNTIME140.dll`, and `VCRUNTIME140_1.dll` from
the PyInstaller collection. The ZIP and extracted-tree verifiers reject
copies at any package depth. SQLite remains bundled.

1. Build from the next clean Windows candidate commit and run the
   development verifier to capture the new inventory. Reconcile the
   Windows review with the actual payload and native inputs, and prepare
   the matching SpeedPup source archive before strict release verification.
   The accepted Linux AppImage and its source offer still correspond to
   `9b9afb3`. This Windows candidate has its own commit and evidence.
2. On a clean Windows x64 test host, check startup without the prerequisite,
   then install the supported x64 runtime directly from Microsoft and run
   the native verifier. Capture module loads for `SpeedPup.exe` and
   `SpeedPupWorker.exe` to confirm the runtime DLLs resolve from the
   Windows system directory. Confirm GUI startup, valid and invalid worker
   requests, SQLite 3.54.1, and startup from a directory containing spaces.
3. Run strict verification against the reviewed Windows package and its
   matching source archives.

## Frozen Windows host-command acceptance

Frozen Windows starts `ping.exe` and Windows PowerShell by absolute path
from the native system directory and uses that directory as the child's
working directory. The child PATH excludes bundle-rooted entries and
relative entries. SpeedPup clears the inherited PyInstaller DLL directory
for host process creation, then restores the directory read before launch.
One process-wide lock covers host creation and both bundled worker
creation sites. It is released before waiting on a child. A failed
restoration terminates any host child created during that attempt and
blocks further coordinated launches until restart. The application
reports an unavailable probe or falls back from route discovery.

Linux tests simulate Windows process creation, including concurrent
worker launch, launch exceptions, restoration failure, PATH filtering,
console flags, and route timeout. The final Windows ZIP still needs
the following native checks:

1. Extract the final ZIP to a disposable path with spaces. In PowerShell,
   set `SPEEDPUP_DATA_DIR` to a new temporary directory, prepend the copied
   app's `_internal` and a bundle subdirectory to the session PATH, and
   start `SpeedPup.exe` with the extracted app directory as its working
   directory. Capture process creation and image loads with Process Monitor
   filtered to `ping.exe`, `powershell.exe`, and `SpeedPupWorker.exe`.
2. Start Live Monitor in Automatic mode. Within 10 seconds, confirm a
   PowerShell route query launched from System32 and compare its selected
   adapter with the lowest-metric active default route. A fallback selection
   alone is insufficient. Run Quick diagnostics with a reachable gateway or
   approved probe target. Confirm the System32 ping subprocess and a valid
   ICMP response. Check both host process traces for any image loaded from the
   copied bundle and verify that no console window appeared.
3. Run Standard diagnostics using system DNS. Confirm `SpeedPupWorker.exe`
   starts from beside the GUI executable, loads its bundled runtime, and
   returns a DNS result. With explicit authorization for load traffic, start
   Full diagnostics, cancel after the load helper starts, and verify the UI
   returns to idle and the helper exits within 10 seconds. Otherwise record
   the active-load cancellation check as pending. Leave Automatic monitoring
   enabled during these checks so its route refresh can overlap worker runs.
4. Close the application and confirm there are no remaining children of
   that application instance. Save the relevant process paths, module loads,
   and exit observations. Use only disposable storage for these checks.
