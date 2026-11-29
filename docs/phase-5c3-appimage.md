# Phase 5C.3 — Linux x86-64 AppImage

> **Status:** Development artifact pending native desktop acceptance and final
> release verification. Do not publish as a production release.

## Overview

Phase 5C.3 wraps the Phase 5C.2 PyInstaller one-directory distribution
(`dist/SpeedPup/`) into a Type 2 Linux `x86_64` AppImage:

```text
dist/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage
```

The version is derived automatically from `pyproject.toml`.

## Build Prerequisites

- Linux `x86_64` host with a bootstrap Python 3.11+ and access to the
  [pinned release runtime and packaging inputs](phase-5f2a-sqlite-runtime.md).
- `curl`, `sha256sum`, standard POSIX utilities (`install`, `cp`, `ln`, `stat`),
  and optionally `desktop-file-validate` (also bundled inside `appimagetool`).
- Network access to fetch the pinned AppImage tools into `.packaging-tools/`
  (git-ignored). Rebuilding the one-directory input also needs the pinned
  CPython archive and packaging wheels.

## Pinned AppImage Tooling & Integrity Evidence

| Tool | Source | Pinned Ref | Expected SHA-256 |
| --- | --- | --- | --- |
| `appimagetool` | `https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage` | Tag `1.9.1` (`git 8c8c91f`, build `296`) | `ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0` |
| `type2-runtime` | `https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64` | Tag `20251108` (static-pie Type 2 runtime) | `2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d` |

Both binaries are cached locally under `.packaging-tools/` (never installed
system-wide, never using `sudo`), and `packaging/build-appimage.sh` verifies
both SHA-256 digests before executing `appimagetool`. Passing
`--runtime-file` prevents `appimagetool` from silently downloading an unpinned
`continuous` runtime.

## Exact Build Command

Reuse an existing up-to-date `dist/SpeedPup/` build:

```bash
packaging/build-appimage.sh
```

Rebuild `dist/SpeedPup/` via `packaging/build-linux.sh` before AppImage assembly
(required whenever launcher code or Python inputs change):

```bash
packaging/build-appimage.sh --rebuild
```

Generated AppDirs (`build/appimage/`), downloaded tools (`.packaging-tools/`),
and output AppImages (`dist/*.AppImage`) are excluded from version control.

## AppDir Structure

`packaging/build-appimage.sh` stages `build/appimage/SpeedPup.AppDir`:

```text
SpeedPup.AppDir/
├── AppRun
├── .DirIcon -> speedpup-portable.png
├── speedpup-portable.desktop
├── speedpup-portable.png
└── usr/
    ├── bin/
    │   └── SpeedPup -> ../lib/speedpup/SpeedPup
    ├── lib/
    │   └── speedpup/
    │       ├── SpeedPup
    │       └── _internal/
    │           └── speedpup/assets/TPK-Logo.png
    └── share/
        ├── applications/
        │   └── speedpup-portable.desktop
        └── icons/
            └── hicolor/
                └── 256x256/apps/
                    └── speedpup-portable.png
```

The staging script refuses to package unwanted development artifacts
(`*mockup*`, `*POLICY*.MD`, `*.sqlite3*`, `portable.flag`, `retention.json`,
`.speedpup-storage.lock`, `test_*.py`).

## AppRun & Desktop Integration

- **`packaging/AppRun`** is a minimal POSIX `/bin/sh` launcher that resolves its
  own directory independently of `PWD` and runs
  `exec "$HERE/usr/lib/speedpup/SpeedPup" "$@"`. It preserves exact argument
  boundaries, avoids shell evaluation, propagates exit codes, leaves host
  configuration untouched, does not initialize storage, and replaces the shell
  process via `exec` so the bundled executable remains a direct child of the
  AppImage runtime.
- **`packaging/speedpup-portable.desktop`** declares `Name=SpeedPup Portable`,
  `GenericName=Network Testing and Diagnostics`, `Exec=SpeedPup`,
  `Icon=speedpup-portable`, `Categories=Network;Monitor;`, `Terminal=false`,
  and passes `desktop-file-validate` with zero errors or warnings.
- **Icons & branding:** The desktop icon (`256x256` RGBA PNG) is generated at
  build time from the approved `assets/TPK-Logo.png` with transparent alpha
  trimming and aspect-preserving scaling. The untouched original
  `TPK-Logo.png` (`1113x1413`) remains bundled at
  `usr/lib/speedpup/_internal/speedpup/assets/TPK-Logo.png` for the in-app GUI.
  No desktop entries are installed into the user's home directory during build.

## Outer AppImage Discovery & Portable Storage

`packaging/frozen_entry.py` dispatches reserved `--speedpup-worker` requests
first, then calls
`speedpup.core.launcher_context.resolve_frozen_launcher_context(...)` to supply
a validated Phase 5B `LauncherContext` to `speedpup.app.main(...)`:

1. **Trusted Type 2 AppImage launch:**
   - `APPDIR` and `APPIMAGE` must both be absolute existing paths.
   - `sys.executable` must resolve strictly to `$APPDIR/usr/lib/speedpup/SpeedPup`
     with `$APPDIR/AppRun` present.
   - `APPIMAGE` must resolve (`strict=True`) to a regular `.appimage` file
     carrying the Type 2 AppImage header (`\x7fELF` + `AI\x02` at offset `8`),
     outside all runtime directories (`.mount_*`, `appimage_extracted_*`, `_MEI*`,
     `$APPDIR`, `sys._MEIPASS`).
   - Runtime provenance must match one of the two real Type 2 launch modes:
     - **FUSE mode:** `$APPDIR` starts with `.mount_` and `/proc/self/mountinfo`
       confirms `$APPDIR` is an active `fuse` / `fuse.*` mount point.
     - **Extract-and-run mode:** `$APPDIR` starts with `appimage_extracted_` and
       `/proc/<ppid>/exe` (up to 2 ancestor hops) matches the resolved outer
       `APPIMAGE` file via `os.path.samefile`.
   - When validated, `LauncherContext(LauncherKind.APPIMAGE, resolved_appimage, runtime_directories=(resolved_appdir, resolved_meipass))`
     is passed to Phase 5B storage resolution.
2. **Untrusted / manually extracted AppDir (`--appimage-extract`):**
   - An executable inside `<dir>/usr/lib/speedpup/SpeedPup` (with sibling
     `AppRun`) or under `.mount_*` / `appimage_extracted_*` without validated
     runtime provenance yields `launcher_context=None`. Inherited `APPIMAGE`
     environment variables are never trusted on their own, and markers placed
     inside `squashfs-root` are ignored. Standard per-user storage or explicit
     `SPEEDPUP_DATA_DIR` applies.
3. **Standalone Phase 5C.2 one-directory build (`dist/SpeedPup/SpeedPup`):**
   - Outside an AppDir layout, any inherited `APPIMAGE` variable is ignored and
     Phase 5C.2 behavior (`LauncherKind.SOURCE_LAUNCHER`) is preserved.

Storage precedence remains unchanged from [Phase 5B](phase-5b-storage.md):
1. Explicit `SPEEDPUP_DATA_DIR` (invalid overrides fail without fallback).
2. Regular `portable.flag` beside the resolved outer `.AppImage` ->
   `SpeedPup-data/` (`history.sqlite3`, `retention.json`, `.speedpup-storage.lock`).
3. Standard per-user storage (`$XDG_DATA_HOME/speedpup-portable` or
   `~/.local/share/speedpup-portable`).

## FUSE & Extraction Modes

| Mode | Command | Outer AppImage Portable Mode |
| --- | --- | --- |
| Normal FUSE | `./SpeedPup-Portable-0.1.0-linux-x86_64.AppImage` | Supported (validated via `/proc/self/mountinfo`) |
| Extract-and-run | `APPIMAGE_EXTRACT_AND_RUN=1 ./SpeedPup-Portable-0.1.0-linux-x86_64.AppImage` or `--appimage-extract-and-run` | Supported (validated via `/proc/<ppid>/exe`) |
| Manual extraction | `./SpeedPup-Portable-0.1.0-linux-x86_64.AppImage --appimage-extract && ./squashfs-root/AppRun` | Not inferred (no outer AppImage provenance); uses Standard storage or explicit `SPEEDPUP_DATA_DIR` |

## Diagnostic Worker Execution Inside the AppImage

- Inside a running AppImage GUI, `WorkerRuntime.current()` points to
  `sys.executable` (`$APPDIR/usr/lib/speedpup/SpeedPup`). Child workers execute
  directly from the already-mounted or already-extracted runtime without
  re-launching the outer AppImage or re-extracting the SquashFS payload.
- Direct CLI invocation (`<AppImage> --speedpup-worker ...`) also forwards
  through `AppRun` into early Qt-free dispatch before any GUI import, storage
  resolution, or portable lock acquisition.
- Host utilities (`ping`, route tools) continue using
  `speedpup.core.process_environment.host_command_environment()` to restore
  `LD_LIBRARY_PATH` from `LD_LIBRARY_PATH_ORIG` (or unset it) in child
  processes only, without altering bundled worker inheritance.

## Verified Artifact & Host Dependencies

Observed on the Linux `x86_64` development laptop (Ubuntu 24.04, kernel
`7.0.0-44-generic`, glibc `2.39`):

- **Output path:** `dist/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage`
- **Size:** `58,386,936` bytes (~55.7 MiB; rebuilt `dist/SpeedPup/` is `162,041,104` bytes)
- **SHA-256:** `325a71db8f5538799b68b34312ed98a5c0567353cb7bab60f4a8a45dc78ab94a`
- **File type:** ELF 64-bit LSB static-pie executable, x86-64, Type 2 magic `AI\x02`
- **Host runtime libraries observed via `ldd`:**
  - `SpeedPup` executable: `ld-linux-x86-64.so.2`, `libc.so.6`, `libdl.so.2`, `libpthread.so.0`, `libz.so.1`.
  - Bundled `libpython3.12.so.1.0` & `libsqlite3`: `libc.so.6`, `libm.so.6`, `libz.so.1`, `libexpat.so.1`.
  - Bundled Qt `xcb` plugin (`libqxcb.so`): host X11/XCB (`libX11`, `libxcb*`, `libxkbcommon*`), OpenGL/EGL (`libGL`, `libEGL`, `libGLX`), `libglib-2.0`, `libfontconfig`, `libfreetype`, `libdbus-1`, `libstdc++`, `libgcc_s`, `libzstd`.
  - FUSE launch uses host `/dev/fuse` and `fusermount3` / `libfuse3`; systems without FUSE can use `APPIMAGE_EXTRACT_AND_RUN=1` or `--appimage-extract-and-run`.

## Verification Summary (Development Laptop)

- **Focused source tests (39 passed):** `test_appimage_launcher.py`,
  `test_portable_storage.py`, `test_diagnostic_worker.py` (with `-X faulthandler -vv`).
- **Actual AppImage FUSE launch:** Verified on host outside sandbox —
  `/tmp/.mount_SpeedP*` mounted, DNS worker succeeded without touching storage,
  relocated portable GUI startup created `SpeedPup-data/history.sqlite3` (`wal`)
  and `.speedpup-storage.lock` beside the outer AppImage, FUSE mount cleaned up
  on exit, and `env -u LD_LIBRARY_PATH ping -V` succeeded (`iputils 20240117`).
- **Actual AppImage extract-and-run launch:** Verified Standard startup,
  relocated Portable startup (`SpeedPup-data/history.sqlite3` WAL + lock beside
  outer AppImage), `SPEEDPUP_DATA_DIR` override precedence, DNS worker,
  load-worker JSON protocol with localhost public-address rejection and
  malformed stdin rejection, invalid worker exit status `2`, and cleanup of
  `/tmp/appimage_extracted_*`.
- **Manual extraction (`--appimage-extract`):** Verified direct internal
  bundled DNS worker execution and verified `./squashfs-root/AppRun` ignored
  `portable.flag` inside `squashfs-root`.

## Native Linux Acceptance Procedure (Disposable Storage)

Run on the Linux desktop using a unique Desktop log directory and disposable
storage (never touching real user history):

```bash
accept_dir=$(mktemp -d "$HOME/Desktop/SpeedPup-5C3.XXXXXXXX")
mkdir -p "$accept_dir/app" "$accept_dir/xdg" "$accept_dir/cwd"
cp "$HOME/Projects/SpeedPup-Portable/dist/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage" "$accept_dir/app/"
chmod +x "$accept_dir/app/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage"
touch "$accept_dir/app/portable.flag"

(
  cd "$accept_dir/cwd"
  env -u SPEEDPUP_DATA_DIR XDG_DATA_HOME="$accept_dir/xdg" \
    "$accept_dir/app/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage"
) 2>&1 | tee "$accept_dir/native-portable.log"
```

1. **Launch & branding:** Confirm the window opens cleanly (normal FUSE launch;
   if testing fallback, re-run with `APPIMAGE_EXTRACT_AND_RUN=1`), displays the
   TaskPuppyKreations logo, and switches across all navigation pages cleanly.
2. **Portable storage beside outer AppImage:** Open **Settings** and **History**
   and confirm mode is **Portable** pointing to `$accept_dir/app/SpeedPup-data`
   (not `/tmp/.mount_*` or `$accept_dir/xdg`). Save a retention setting, close
   the app, relaunch with the same command, and verify the retention setting
   reopened. Confirm `ls -la "$accept_dir/app/SpeedPup-data"` shows
   `history.sqlite3`, `retention.json`, and `.speedpup-storage.lock`.
3. **Authorized diagnostic run:** When ready to use network bandwidth, open
   **Diagnostics** and run an explicitly authorized **Quick** or **Standard**
   (or **Full**) diagnostic test; verify live updates and completion.
4. **Cancellation & clean shutdown:** Start another diagnostic run, click
   **Cancel**, confirm the UI returns to idle without hanging, then close the
   window normally and confirm the process exits cleanly (`ps aux | grep SpeedPup`)
   with no leftover `/tmp/.mount_SpeedP*` mount.

## Remaining Release Requirements

The following unresolved release items carry forward beyond Phase 5C.3:

- Run the [frozen SQLite probe](phase-5f2a-sqlite-runtime.md) on the final AppImage and retain its report.
- Establish reproducible release build inputs beyond the pinned CPython archive and isolated venv.
- Keep the mandatory AppImage SHA-256 sidecar and complete the
  [distribution and corresponding-source review](phase-5f2b-distribution.md).
- Complete third-party dependency and licensing inventory for bundled binaries.
- Establishing and testing a minimum supported Linux distribution and glibc floor on clean VMs/containers.
- Native verification of successful frozen upload load generation and post-cancellation child-process cleanup.
- Windows and macOS packaging (Phases 5D+) and native verification on advertised platforms.
