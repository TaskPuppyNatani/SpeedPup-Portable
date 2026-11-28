# Phase 5C.2 PyInstaller foundation

The Linux one-directory build is at `dist/SpeedPup/SpeedPup`. It is a
local build, not an AppImage or a release artifact. The executable and
`_internal` directory must be moved together.

Build on Linux x86-64 with Python 3.12.3:

```bash
python3 -m venv --system-site-packages .packaging-venv
.packaging-venv/bin/pip install -r packaging/requirements-linux.txt
packaging/build-linux.sh
```

The build uses the shared spec, a thin early-dispatch launcher, the existing
PyInstaller Qt hooks and the original logo collected at
`_internal/speedpup/assets/TPK-Logo.png`. Source installs retain their
existing asset lookup. The launcher dispatches workers before importing the
GUI or selecting storage. For this intermediate distribution the executable
is the trusted outer launcher. A sibling `portable.flag` selects its
`SpeedPup-data` directory. An explicit `SPEEDPUP_DATA_DIR` has precedence.

The build on the development laptop used Python 3.12.3, PyInstaller 6.22.0,
hooks 2026.10, Qt/PySide6 Essentials 6.12.0, Shiboken 6.12.0, psutil 7.2.2,
SQLite 3.45.1, Linux x86-64 and glibc 2.39. Dependencies are pinned in
`packaging/requirements-linux.txt`. The environment uses system site
packages, so the Python installation, its shared libraries, SQLite and OS
packages remain build inputs. These pins alone do not make the result
bit-for-bit reproducible. SQLite 3.45.1 predates the documented WAL-reset
fix and is a release compatibility issue to address in the packaging gate.

The executable dynamically needs the host loader, glibc, libdl, libpthread
and libz. Qt graphics and platform plugins have additional host dependencies.
The oldest supported Linux and full library closure are not established.

Offline tests exercised frozen DNS, malformed and valid load-worker stdin,
JSON output, private-address rejection, and a terminated and reaped child.
A relocated copy started offscreen and created its portable database. GUI
navigation, clean close, logo display, retention reopening, host command
inheritance in the frozen process, and successful frozen load transfer remain
to be verified. The latter requires an explicitly authorized public test
server or an approved deterministic fixture that preserves validation.

For a native desktop check with disposable data:

```bash
logdir=$(mktemp -d "$HOME/Desktop/SpeedPup-5C2.XXXXXXXX")
SPEEDPUP_DATA_DIR="$logdir/data" \
  /home/natani/Projects/SpeedPup-Portable/dist/SpeedPup/SpeedPup \
  2>&1 | tee "$logdir/native.log"
```

Inspect branding and pages, then close the window and confirm the process
exits. The pipeline writes a unique log and never uses the real history.

Phase 5C.3 must build an AppDir with a desktop entry and icon, pass the real
outer AppImage location as launcher context instead of the mounted payload
executable, verify FUSE and extraction behavior, worker IPC, storage
placement and host library environment, and establish a supported glibc
floor. Windows needs the separate console helper and native verification.
macOS needs a bundle, architecture selection, signing, translocation handling
and native verification. No such packages were built in 5C.2.
