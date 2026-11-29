# SPDX-License-Identifier: GPL-3.0-or-later
"""Validated outer-artifact discovery for frozen application launches.

Distinguishes a trusted Type 2 AppImage launch (FUSE mount or extract-and-run)
from manually extracted AppDirs, PyInstaller runtime directories, inherited
environment variables, and standalone one-directory PyInstaller builds.
"""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
import sys

from speedpup.core.history_paths import LauncherContext, LauncherKind

APPIMAGE_INTERNAL_EXE_RELPATH = Path("usr") / "lib" / "speedpup" / "SpeedPup"
_TYPE2_ELF_MAGIC = b"\x7fELF"
_TYPE2_AI_MAGIC = b"AI\x02"
_RUNTIME_DIR_PREFIXES = (".mount_", "appimage_extracted_", "_MEI")


def is_type2_appimage_file(path: Path) -> bool:
    """Return True if ``path`` is a regular file carrying Type 2 AppImage ELF magic."""
    try:
        if not path.is_file():
            return False
        with path.open("rb") as stream:
            header = stream.read(11)
    except OSError:
        return False
    return len(header) >= 11 and header[:4] == _TYPE2_ELF_MAGIC and header[8:11] == _TYPE2_AI_MAGIC


def _unescape_mountinfo_field(value: str) -> str:
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def _is_fuse_mount(appdir: Path, *, mountinfo_path: Path = Path("/proc/self/mountinfo")) -> bool:
    """Confirm ``appdir`` is an active FUSE mount point in Linux mountinfo."""
    try:
        content = mountinfo_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    target = str(appdir)
    for line in content.splitlines():
        left, separator, right = line.partition(" - ")
        if not separator:
            continue
        left_fields = left.split(" ")
        right_fields = right.split(" ")
        if len(left_fields) < 5 or not right_fields:
            continue
        mount_point = _unescape_mountinfo_field(left_fields[4])
        fs_type = right_fields[0]
        if mount_point == target and (fs_type == "fuse" or fs_type.startswith("fuse.")):
            return True
    return False


def _read_parent_pid(pid: int, *, proc_root: Path) -> int | None:
    try:
        stat_text = (proc_root / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    closing = stat_text.rfind(")")
    if closing < 0:
        return None
    fields = stat_text[closing + 2 :].split()
    if len(fields) < 2:
        return None
    try:
        ppid = int(fields[1])
    except ValueError:
        return None
    return ppid if ppid > 0 else None


def _ancestor_matches_file(
    target: Path,
    *,
    max_depth: int = 2,
    proc_root: Path = Path("/proc"),
    pid: int | None = None,
) -> bool:
    """Check whether an immediate parent/ancestor process executable is ``target``."""
    current = os.getpid() if pid is None else pid
    for _ in range(max_depth):
        parent = _read_parent_pid(current, proc_root=proc_root)
        if parent is None or parent == current:
            return False
        try:
            parent_exe = (proc_root / str(parent) / "exe").resolve(strict=True)
            if os.path.samefile(parent_exe, target):
                return True
        except OSError:
            pass
        current = parent
    return False


def _is_inside_runtime_dir(path: Path, runtime_dirs: tuple[Path, ...]) -> bool:
    if any(parent.name.startswith(_RUNTIME_DIR_PREFIXES) for parent in path.parents):
        return True
    for runtime_dir in runtime_dirs:
        try:
            if path.is_relative_to(runtime_dir.resolve()):
                return True
        except OSError:
            continue
    return False


def _looks_like_appdir_executable(executable: Path) -> bool:
    """Return True if ``executable`` sits inside an AppDir layout or runtime dir."""
    if any(parent.name.startswith(_RUNTIME_DIR_PREFIXES) for parent in executable.parents):
        return True
    # Expected AppDir layout: <AppDir>/usr/lib/speedpup/SpeedPup with sibling <AppDir>/AppRun.
    if len(executable.parents) >= 4:
        rel = Path(*executable.parts[-4:])
        if rel == APPIMAGE_INTERNAL_EXE_RELPATH:
            appdir_candidate = executable.parents[3]
            if (appdir_candidate / "AppRun").is_file():
                return True
    return False


def _resolve_macos_app_bundle(executable: Path) -> Path | None:
    """Resolve the outer ``.app`` bundle for ``<App>.app/Contents/MacOS/<exe>``."""
    if len(executable.parents) < 3:
        return None
    if executable.parent.name != "MacOS" or executable.parents[1].name != "Contents":
        return None
    bundle = executable.parents[2]
    if bundle.suffix.lower() != ".app" or not bundle.is_dir():
        return None
    return bundle


def resolve_frozen_launcher_context(
    executable: Path,
    *,
    meipass: Path | None = None,
    env: Mapping[str, str] | None = None,
    platform_name: str | None = None,
    mountinfo_path: Path = Path("/proc/self/mountinfo"),
    proc_root: Path = Path("/proc"),
    pid: int | None = None,
) -> LauncherContext | None:
    """Return a trusted ``LauncherContext`` for a frozen executable, or ``None``.

    - Validated Type 2 AppImage launch (FUSE mount or extract-and-run): returns
      ``LauncherContext(LauncherKind.APPIMAGE, outer_appimage, runtime_directories=...)``.
    - Manually extracted AppDir or unverified AppImage runtime directory: returns
      ``None`` so persistent data is never placed inside an internal AppDir or
      temporary runtime directory (standard storage or explicit ``SPEEDPUP_DATA_DIR``
      applies).
    - Standalone one-directory PyInstaller executable (not inside an AppDir):
      returns ``LauncherContext(LauncherKind.SOURCE_LAUNCHER, executable, ...)``.
    """
    environ = os.environ if env is None else env
    platform_key = (platform_name or sys.platform).strip().lower()

    try:
        resolved_exe = executable.resolve(strict=True)
    except OSError:
        return None

    runtime_dirs: list[Path] = []
    if meipass is not None:
        try:
            runtime_dirs.append(meipass.resolve(strict=True))
        except OSError:
            runtime_dirs.append(meipass)
    runtime_tuple = tuple(runtime_dirs)

    if platform_key.startswith("linux"):
        appdir_raw = environ.get("APPDIR", "").strip()
        appimage_raw = environ.get("APPIMAGE", "").strip()
        if appdir_raw and appimage_raw:
            appdir_candidate = Path(appdir_raw)
            appimage_candidate = Path(appimage_raw)
            if appdir_candidate.is_absolute() and appimage_candidate.is_absolute():
                try:
                    resolved_appdir = appdir_candidate.resolve(strict=True)
                    resolved_appimage = appimage_candidate.resolve(strict=True)
                    expected_exe = (resolved_appdir / APPIMAGE_INTERNAL_EXE_RELPATH).resolve(strict=True)
                except OSError:
                    resolved_appdir = None
                    resolved_appimage = None
                    expected_exe = None

                if (
                    resolved_appdir is not None
                    and resolved_appimage is not None
                    and expected_exe is not None
                    and resolved_appdir.is_dir()
                    and (resolved_appdir / "AppRun").is_file()
                    and resolved_exe == expected_exe
                    and resolved_appimage.suffix.lower() == ".appimage"
                    and is_type2_appimage_file(resolved_appimage)
                    and not _is_inside_runtime_dir(resolved_appimage, (resolved_appdir, *runtime_tuple))
                ):
                    fuse_verified = resolved_appdir.name.startswith(".mount_") and _is_fuse_mount(
                        resolved_appdir, mountinfo_path=mountinfo_path
                    )
                    extract_verified = resolved_appdir.name.startswith(
                        "appimage_extracted_"
                    ) and _ancestor_matches_file(
                        resolved_appimage, proc_root=proc_root, pid=pid
                    )
                    if fuse_verified or extract_verified:
                        return LauncherContext(
                            LauncherKind.APPIMAGE,
                            resolved_appimage,
                            (resolved_appdir, *runtime_tuple),
                        )

        if _looks_like_appdir_executable(resolved_exe):
            return None

    if platform_key == "darwin":
        outer_app = _resolve_macos_app_bundle(resolved_exe)
        if outer_app is not None:
            return LauncherContext(
                LauncherKind.MACOS_APP,
                outer_app,
                (outer_app / "Contents", *runtime_tuple),
            )

    return LauncherContext(
        LauncherKind.WINDOWS_EXE if platform_key == "win32" else LauncherKind.SOURCE_LAUNCHER,
        resolved_exe,
        runtime_tuple,
    )
