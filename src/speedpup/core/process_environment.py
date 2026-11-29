# SPDX-License-Identifier: GPL-3.0-or-later
"""Child environment for operating-system utilities, separate from bundled workers."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import ntpath
import os
import subprocess
import sys
from threading import Lock

_MACOS_SYSTEM_PATH_DIRS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
_WINDOWS_HOST_COMMANDS = {
    "ping": "ping.exe",
    "powershell.exe": r"WindowsPowerShell\v1.0\powershell.exe",
}
_windows_launch_lock = Lock()
_dll_restore_failed = False


class HostCommandIsolationError(OSError):
    """A Windows child could not be launched with a known DLL search state."""


def frozen_windows() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _native_directory(api_name: str) -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    api = getattr(kernel, api_name)
    buffer = ctypes.create_unicode_buffer(32768)
    if api_name == "GetDllDirectoryW":
        api.argtypes = (wintypes.DWORD, wintypes.LPWSTR)
        arguments = (len(buffer), buffer)
    else:
        api.argtypes = (wintypes.LPWSTR, wintypes.UINT)
        arguments = (buffer, len(buffer))
    api.restype = wintypes.DWORD
    if not 0 < api(*arguments) < len(buffer) or not (
        ntpath.splitdrive(buffer.value)[0] and ntpath.isabs(buffer.value)
    ):
        # The PyInstaller bootloader installs a nonempty absolute DLL directory.
        # An empty or unknown value cannot be restored unambiguously.
        raise HostCommandIsolationError(f"Cannot read Windows launch state ({api_name}).")
    return buffer.value


def _set_dll_directory(directory: str | None) -> None:
    api = ctypes.WinDLL("kernel32", use_last_error=True).SetDllDirectoryW
    api.argtypes = (wintypes.LPCWSTR,)
    api.restype = wintypes.BOOL
    if not api(directory):
        raise HostCommandIsolationError("Cannot change Windows DLL search directory.")


def _require_launch_state() -> None:
    if _dll_restore_failed:
        raise HostCommandIsolationError("Windows DLL search restoration failed. Restart SpeedPup.")


@contextmanager
def bundled_worker_launch():
    if not frozen_windows():
        yield
    else:
        with _windows_launch_lock:
            _require_launch_state()
            yield


def spawn_host_command(arguments: list[str], **options) -> subprocess.Popen:
    if not frozen_windows():
        return subprocess.Popen(arguments, **options)
    command = _WINDOWS_HOST_COMMANDS.get(arguments[0].lower())
    if command is None:
        raise HostCommandIsolationError("Unknown frozen Windows host command.")
    system_directory = _native_directory("GetSystemDirectoryW")
    # CreateProcess does not use the supplied child PATH to resolve the command.
    arguments = [ntpath.join(system_directory, command), *arguments[1:]]
    options["cwd"] = system_directory
    global _dll_restore_failed
    process = None
    try:
        with _windows_launch_lock:
            _require_launch_state()
            previous = _native_directory("GetDllDirectoryW")
            _set_dll_directory(None)
            try:
                process = subprocess.Popen(arguments, **options)
            finally:
                try:
                    _set_dll_directory(previous)
                except HostCommandIsolationError as exc:
                    _dll_restore_failed = True
                    raise HostCommandIsolationError(
                        "Windows DLL search restoration failed. Restart SpeedPup."
                    ) from exc
    except HostCommandIsolationError:
        if process is not None:
            with process:
                process.kill()
        raise
    return process


def _remove_bundle_paths(environment: dict[str, str]) -> None:
    bundle = getattr(sys, "_MEIPASS", "")
    if not ntpath.isabs(bundle):
        raise HostCommandIsolationError("Cannot identify the frozen Windows runtime directory.")
    roots = (bundle, ntpath.dirname(sys.executable))
    # PyInstaller's hook entries are rooted in the bundle. Normalize their
    # spelling without probing arbitrary PATH locations, including shares.
    prefixes = tuple(ntpath.normcase(ntpath.normpath(root)).rstrip("\\") for root in roots)
    for key in environment:
        if key.upper() != "PATH":
            continue
        entries = []
        for entry in environment[key].split(";"):
            expanded = ntpath.expandvars(entry.strip().strip('"'))
            if not (ntpath.splitdrive(expanded)[0] and ntpath.isabs(expanded)):
                continue
            resolved = ntpath.normcase(ntpath.normpath(expanded)).rstrip("\\")
            if not any(resolved == root or resolved.startswith(root + "\\") for root in prefixes):
                entries.append(entry)
        environment[key] = ";".join(entries)


def _ensure_macos_system_path(current_path: str | None) -> str:
    entries = [entry for entry in (current_path or "").split(":") if entry]
    for directory in _MACOS_SYSTEM_PATH_DIRS:
        if directory not in entries:
            entries.append(directory)
    return ":".join(entries)


def _restore_or_clear(environment: dict[str, str], var_name: str) -> None:
    original = environment.get(f"{var_name}_ORIG")
    if original is None:
        environment.pop(var_name, None)
    else:
        environment[var_name] = original


def host_command_environment(
    *,
    env: Mapping[str, str] | None = None,
    platform_name: str | None = None,
    frozen: bool | None = None,
) -> dict[str, str]:
    """Return a child-only environment suitable for OS utilities like ping and route."""
    environment = dict(os.environ if env is None else env)
    platform_key = (sys.platform if platform_name is None else platform_name).strip().lower()
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)

    if platform_key == "linux" and is_frozen:
        _restore_or_clear(environment, "LD_LIBRARY_PATH")
    elif platform_key == "win32" and is_frozen:
        _remove_bundle_paths(environment)
    elif platform_key == "darwin":
        # Finder / launchd GUI apps may have a minimal PATH; ensure standard
        # system directories containing /sbin/ping, /sbin/ping6, and /sbin/route.
        environment["PATH"] = _ensure_macos_system_path(environment.get("PATH"))
        if is_frozen:
            _restore_or_clear(environment, "DYLD_LIBRARY_PATH")
            _restore_or_clear(environment, "DYLD_FRAMEWORK_PATH")
    return environment
