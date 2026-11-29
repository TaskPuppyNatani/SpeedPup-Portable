# Phase 5E.1 — macOS Packaging Infrastructure

> **Status:** Development builds for both architectures passed native hosted
> builds and automated artifact verification. Interactive Finder and desktop
> acceptance, final release verification, and public signing and notarization
> remain pending.

## Architecture & Native Targets

SpeedPup Portable uses the shared PyInstaller one-directory specification
(`packaging/speedpup.spec`) extended on `darwin` with a native macOS `BUNDLE`
producing `SpeedPup Portable.app` inside a versioned distributable ZIP archive:

| Target | Architecture | Hosted Runner Label | Distributable Artifact |
| --- | --- | --- | --- |
| Apple Silicon | `arm64` | `macos-15` (macOS 15 Sequoia, arm64) | `SpeedPup-Portable-<version>-macos-arm64.zip` |
| Intel | `x86_64` | `macos-15-intel` (macOS 15 Sequoia, x86_64) | `SpeedPup-Portable-<version>-macos-x86_64.zip` |

- Builds are **independent native single-architecture builds**. `universal2`
  packaging is intentionally disabled unless all native dependencies are
  verified and separately approved.
- Cross-compilation from Linux or across macOS architectures is rejected by
  `packaging/build-macos.sh` and `packaging/speedpup.spec`.
- **Runner label evidence (verified November 2026):** `macos-13` (Intel) and
  `macos-14` (Sonoma, retired November 2, 2026) are retired on GitHub Actions.
  `macos-15` (Apple Silicon `arm64`) and `macos-15-intel` (Intel `x86_64`,
  supported through Fall 2027) are the currently active GitHub-hosted runners.
  The workflow verifies `uname -s == Darwin` and `uname -m == <target>` at
  runtime before building.

## Build Environment & Pinned Inputs

- Pinned requirements live in `packaging/requirements-macos.txt`, matching
  `packaging/requirements-linux.txt` (`pyinstaller==6.22.0`,
  `PySide6-Essentials==6.12.0`, `shiboken6==6.12.0`, `psutil==7.2.2`,
  `altgraph==0.17.5`, `pyinstaller-hooks-contrib==2026.10`, `packaging==24.0`,
  `setuptools==68.1.2`) plus PyInstaller's macOS Mach-O analyzer dependency
  `macholib==1.16.4`. No application dependencies were upgraded.
- `packaging/build-macos.sh` creates an isolated venv from the
  [pinned release runtime](phase-5f2a-sqlite-runtime.md), installs pinned requirements, checks
  dependency consistency (`pip check`), and writes a build metadata report
  recording `sw_vers`, `uname -a`, Python version, SQLite runtime version,
  pinned package versions, `lipo -info`, `otool -L`, `codesign -dvv`, ZIP size,
  and SHA-256 checksum. The build verifies SQLite inside the frozen app,
  and the native verifier repeats that check on the app extracted from the ZIP.
- **Candidate minimum macOS version (not yet verified):** PySide6-Essentials
  `6.12.0` publishes `pyside6_essentials-6.12.0-cp310-abi3-macosx_14_0_universal2.whl`
  (deployment target macOS `14.0` Sonoma; `LSMinimumSystemVersion` is set to
  `14.0` in `Info.plist`). This is a candidate target derived from the wheel
  tag, **not** an established or natively tested compatibility floor.

## Application Bundle Layout, Icon & Metadata

PyInstaller 6 `COLLECT` + `BUNDLE` generates:

```text
SpeedPup Portable.app/
└── Contents/
    ├── Info.plist
    ├── MacOS/
    │   └── SpeedPup
    ├── Frameworks/          # Python runtime, Qt/PySide6 frameworks, plugins, assets
    └── Resources/
        └── speedpup-portable.icns
```

- **Metadata (`Info.plist`):** `CFBundleName` / `CFBundleDisplayName` =
  `SpeedPup Portable`, `CFBundleIdentifier` =
  `com.taskpuppykreations.speedpup-portable`, version derived from
  `pyproject.toml`, `NSHighResolutionCapable = true`,
  `LSMinimumSystemVersion = 14.0`.
- **Icon:** `packaging/build-macos.sh` renders a `1024x1024` aspect-preserving
  transparent PNG from the approved `assets/TPK-Logo.png` and converts it to a
  multi-resolution `.icns` (`16x16` through `512x512@2x`) via macOS native
  `sips` and `iconutil`. The untouched original `TPK-Logo.png` remains bundled
  at `speedpup/assets/TPK-Logo.png` for the in-app sidebar.
- **Distribution ZIP:** Created with native
  `ditto -c -k --sequesterRsrc --keepParent` to preserve macOS symlinks,
  framework bundles, and signatures, paired with a `.sha256` checksum
  (`shasum -a 256`).
- **Hygiene:** Both `build-macos.sh` and `verify-macos-bundle.sh` fail if
  mockups, tests, policies, logs, SQLite files, or storage markers appear in
  the bundle.

## Diagnostic Worker Execution

- `packaging/frozen_entry.py` dispatches `--speedpup-worker` requests before
  importing Qt/Cocoa or resolving storage.
- Inside a frozen macOS bundle, `WorkerRuntime.current()` points to
  `sys.executable` (`SpeedPup Portable.app/Contents/MacOS/SpeedPup`).
  `worker_command(...)` invokes that bundled executable directly with
  `--speedpup-worker load ...` or `--speedpup-worker system-dns ...` — never
  via `/usr/bin/open` and never via an external Python interpreter.
- On POSIX/macOS, `EXE(..., console=False)` creates a GUI app bundle without
  detaching inherited pipes, so redirected `stdin`/`stdout`/`stderr` pipes work
  directly. Actual frozen macOS worker execution will be verified in Phase 5E.2.

## Outer Bundle Discovery, Portable Storage & App Translocation

- `speedpup.core.launcher_context.resolve_frozen_launcher_context(...)`
  recognizes `<Outer>.app/Contents/MacOS/SpeedPup` on `darwin` and returns
  `LauncherContext(LauncherKind.MACOS_APP, <Outer>.app, runtime_directories=(<Outer>.app/Contents, sys._MEIPASS))`.
- Storage precedence (unchanged from [Phase 5B](phase-5b-storage.md)):
  1. Explicit `SPEEDPUP_DATA_DIR` (invalid overrides fail without fallback).
  2. Regular `portable.flag` beside the outer `SpeedPup Portable.app` ->
     `SpeedPup-data/` (`history.sqlite3`, `retention.json`,
     `.speedpup-storage.lock`).
  3. Standard macOS storage: `~/Library/Application Support/SpeedPup Portable`.
- Persistent data is never written inside `.app`, `Contents/MacOS`,
  `Contents/Frameworks`, or `Contents/Resources`, and portable mode is never
  inferred from the current working directory.
- **Gatekeeper App Translocation (conservative Phase 5A contract):**
  - When macOS launches a quarantined bundle from a download/extract directory,
    Gatekeeper translocates it to a read-only randomized path containing
    `AppTranslocation` (`/private/var/folders/.../T/AppTranslocation/<UUID>/d/SpeedPup Portable.app`).
  - `LauncherContext.distribution_directory()` detects `AppTranslocation` in
    the resolved bundle path and refuses automatic persistence with an explicit
    error message instructing the user to move the app with Finder or set
    `SPEEDPUP_DATA_DIR`.
  - This avoids both writing into the read-only translocation volume and
    silently falling back to standard storage when a user intended portable
    storage beside the original app location. Valid `SPEEDPUP_DATA_DIR`
    overrides remain functional, and measurements/monitoring remain usable.
  - Real Gatekeeper translocation behavior cannot be proved by synthetic tests
    and requires native macOS verification.

## Host Utilities & Finder Environment

- macOS networking utilities live in `/sbin` (`/sbin/ping`, `/sbin/ping6`,
  `/sbin/route`). GUI apps launched by Finder/`launchd` receive a restricted
  `PATH`.
- `speedpup.core.process_environment.host_command_environment()` ensures
  `/usr/bin`, `/bin`, `/usr/sbin`, and `/sbin` are present in child-only `PATH`
  on `darwin` (preserving existing entries, without mutating `os.environ`) and
  restores/clears `DYLD_LIBRARY_PATH` / `DYLD_FRAMEWORK_PATH` from `*_ORIG`
  when frozen. Bundled worker processes continue inheriting the bundled runtime
  environment untouched.

## Code Signing & Notarization

- **Development builds (Phase 5E.1 / 5E.2):** `SPEEDPUP_MACOS_CODESIGN_IDENTITY`
  and `SPEEDPUP_MACOS_ENTITLEMENTS` are unset by default. PyInstaller applies
  **ad-hoc signing** (`-`), which macOS Apple Silicon requires for local
  execution. Ad-hoc signed artifacts are **development artifacts only** — they
  are **not** Developer ID signed, **not** notarized, and **not** stapled.
- **Future public release integration boundary:** `packaging/speedpup.spec`
  accepts `SPEEDPUP_MACOS_CODESIGN_IDENTITY` (for `Developer ID Application: ...`)
  and `SPEEDPUP_MACOS_ENTITLEMENTS` (for Hardened Runtime entitlements). Public
  macOS distribution will require Developer ID signing with Hardened Runtime,
  `xcrun notarytool` notarization, `xcrun stapler staple`, and Gatekeeper
  `spctl --assess` verification. Never advise users to disable Gatekeeper
  system-wide.

## Manual GitHub Actions Workflow & Phase 5E.2 Procedure

- **Workflow file:** `.github/workflows/package-macos.yml` (`Package macOS`)
- The hosted workflow collects a development inventory. Run the native verifier
  without `--development` for the [final distribution review](phase-5f2b-distribution.md).
- **Trigger:** Manual `workflow_dispatch` only (does not run on pushes or PRs;
  does not publish GitHub Releases; `.github/workflows/ci.yml` untouched).
- **Input:** `architecture` (`arm64`, `x86_64`, or `both`).
- **Artifacts uploaded per target:**
  - `speedpup-portable-macos-<arch>`: `SpeedPup-Portable-<version>-macos-<arch>.zip` and `.sha256`
  - `speedpup-portable-macos-<arch>-logs` (uploaded with `if: always()`):
    `01-runner-check.log`, `build-metadata-<arch>.txt`,
    `02-build-macos-<arch>.log`, `03-verify-macos-<arch>.log`.
- **Phase 5E.2 hosted execution procedure (after review & commit):**
  1. Push the reviewed commit on `feature/phase-5-packaging`.
  2. In GitHub Actions, select **Package macOS** -> **Run workflow** on
     `feature/phase-5-packaging`, choosing `arm64`, `x86_64`, or `both`.
  3. Inspect the uploaded logs (`build-metadata`, build log, and
     `verify-macos-bundle.sh` gates: bundle structure, `Info.plist`, `lipo`,
     `otool -L`, `codesign --verify --deep --strict`, hygiene, DNS/load/invalid
     workers, termination cleanup, offscreen Standard/Portable/Override storage
     checks, and ZIP extraction integrity).
  4. Download the resulting ZIP(s) to real Apple Silicon / Intel macOS hardware
     for interactive Finder/Cocoa/Gatekeeper/translocation acceptance.

## Linux-Side Verification Performed (Phase 5E.1)

- Focused source & synthetic macOS tests (`tests/test_macos_packaging.py`,
  `tests/test_appimage_launcher.py`, `tests/test_portable_storage.py`,
  `tests/test_diagnostic_worker.py`, `tests/test_diagnostic_ping.py`,
  `tests/test_routes.py`) passed on Linux Python `3.12.3`.
- Static validation (`bash -n` on `packaging/build-macos.sh`,
  `packaging/verify-macos-bundle.sh`, `packaging/build-linux.sh`,
  `packaging/build-appimage.sh`; Python AST parse of `packaging/speedpup.spec`;
  YAML parse of `.github/workflows/package-macos.yml`; non-macOS host rejection
  checks) passed on Linux.
- Native macOS builds, `.icns` creation, Cocoa rendering, ad-hoc signing
  verification, actual macOS frozen workers, and Gatekeeper behavior remain
  unverified until Phase 5E.2.
