# Phase 5B · Standard and portable storage

SpeedPup chooses its storage location at startup. Settings and History show the
selected mode, directory, and any storage failure. Restart to pick up a marker
or launcher-location change.

| Precedence | Mode | Location |
| --- | --- | --- |
| 1 | Explicit Override | The absolute path in a nonblank `SPEEDPUP_DATA_DIR`. An invalid or inaccessible override does not fall through. |
| 2 | Portable | `SpeedPup-data` beside the resolved outer artifact or trusted launcher, when a regular `portable.flag` is present there. The marker can be empty. |
| 3 | Standard | Linux uses `$XDG_DATA_HOME/speedpup-portable` or `~/.local/share/speedpup-portable`. Windows uses `%LOCALAPPDATA%\TaskPuppyKreations\SpeedPup Portable`, with the existing `APPDATA` and home fallbacks. macOS uses `~/Library/Application Support/SpeedPup Portable`. |

The database is still `history.sqlite3`, and retention preferences are still
`retention.json`. Existing standard histories open in place. Switching modes
does not copy, merge, delete or import history.

## Portable layout

```text
SpeedPup/
  SpeedPup.AppImage
  portable.flag
  SpeedPup-data/
    history.sqlite3
    retention.json
    .speedpup-storage.lock
```

A portable launch creates the data directory and opens the database to verify
WAL. The retention file is created when a policy is saved. Marker and data
directory symlinks and junctions are rejected. Protected database, SQLite
sidecar, settings and lock files must be regular files without aliases. A link
to a valid launcher is resolved before looking for the marker.

Only one SpeedPup instance can own a portable data directory at a time. The
operating system locks the open file, through `flock` on POSIX or a byte-range
lock on Windows. The file can remain after closing. Leave it in place. A
normal exit or crash releases the OS lock. The app waits for its history,
retention, analysis and export workers before releasing ownership on close.
An explicit override targeting a directory named `SpeedPup-data` or one
with an existing portable lock also respects that lock. Standard per-user
storage has no new instance restriction. Do not open the portable files
for writing with older releases or external tools while the app is running.

The location must be writable and on a local, single-host filesystem that
supports the lock, SQLite WAL and its sidecars, and the settings file's atomic
replacement. SQLite WAL is required for portable storage. There is no automatic
rollback-journal fallback. Startup errors and supported checks for lost or
replaced media leave the application usable for measurements and monitoring.
Once an I/O or location failure fences a portable session, restore access and
reopen SpeedPup. The running session will not recreate the missing location or
switch to standard storage. These checks cannot detect every removal or
power-loss timing. Close the app and wait for it to exit before safely
ejecting the drive. Keep any database sidecars with the database, and keep
the marker and data directory together when relocating or replacing the app.

History and retention settings are stored locally without encryption. Anyone
who can read the media may be able to read that data. Export destinations
have separate requirements. Creating a new export uses a hard link to publish
a complete file without overwriting another file. If a volume does not
support hard links, as with FAT32 or exFAT on Windows, select another export
destination. This requirement does not establish whether the volume is
otherwise suitable for running the portable database.

## Launcher integration

Normal source and installed-Python entry points use standard storage or the
environment override. They ignore markers in the working directory, checkout,
interpreter installation and Python environment. The optional Python entry
point argument `main(launcher_context=...)` accepts a trusted
`LauncherContext` for integration and disposable source-based acceptance.
It is not a new public environment variable or command-line option.

Future packaging layers must supply the absolute path of the real outer
AppImage, GUI executable, or outer macOS `.app` bundle, and identify runtime
roots to exclude. The artifact must exist. Never feed the resolver an
AppImage mount, PyInstaller extraction directory, a path inside a bundle or
an inferred path from an unrelated process. AppImage runtime discovery and
extract-and-run, the packaged Windows launcher, and macOS Gatekeeper
translocation are deferred to their respective packaging phases.

## Native Linux acceptance with disposable data

From the repository, run:

```bash
sandbox=$(mktemp -d /tmp/speedpup-5b-acceptance.XXXXXXXX)
touch "$sandbox/Launch SpeedPup" "$sandbox/portable.flag"
launch_speedpup() {
  env -u SPEEDPUP_DATA_DIR XDG_DATA_HOME="$sandbox/standard" \
    .venv/bin/python - "$sandbox/Launch SpeedPup" <<'PY'
from pathlib import Path
import sys
from speedpup.app import main
from speedpup.core.history_paths import LauncherContext, LauncherKind
raise SystemExit(main(launcher_context=LauncherContext(
    LauncherKind.SOURCE_LAUNCHER, Path(sys.argv[1]),
)))
PY
}
launch_speedpup
```

1. In Settings and History, check **Portable** and the disposable
   `SpeedPup-data` directory. Save a retention policy, close the app, run
   `launch_speedpup` again and check that the policy reopened.
2. Close the app, run `chmod a-w "$sandbox/SpeedPup-data"`, and relaunch.
   Storage should show unavailable in Portable mode, while the non-storage
   pages still open. Close it and restore the directory with
   `chmod u+w "$sandbox/SpeedPup-data"`. Run these checks as a normal user.
3. Rename the marker with
   `mv "$sandbox/portable.flag" "$sandbox/portable.disabled"` and relaunch.
   Settings should show **Standard** and the disposable
   `standard/speedpup-portable` path. The portable retention policy should
   not appear there.

Automated tests exercise Linux file locks and child-process recovery, local
SQLite, a replaced directory, permission and I/O failures, and Qt shutdown
with disposable data. Native interactive Linux acceptance is separate.
Windows and macOS launcher paths were modeled in source tests. Native
Windows locking, macOS filesystem behavior, physical removable media and
frozen distributions have not been qualified by Phase 5B.
