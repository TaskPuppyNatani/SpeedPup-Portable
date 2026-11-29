# SPDX-License-Identifier: GPL-3.0-or-later
"""Child environment for operating-system utilities, separate from bundled workers."""

from __future__ import annotations

from collections.abc import Mapping
import os
import sys

_MACOS_SYSTEM_PATH_DIRS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")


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
    elif platform_key == "darwin":
        # Finder / launchd GUI apps may have a minimal PATH; ensure standard
        # system directories containing /sbin/ping, /sbin/ping6, and /sbin/route.
        environment["PATH"] = _ensure_macos_system_path(environment.get("PATH"))
        if is_frozen:
            _restore_or_clear(environment, "DYLD_LIBRARY_PATH")
            _restore_or_clear(environment, "DYLD_FRAMEWORK_PATH")
    return environment
