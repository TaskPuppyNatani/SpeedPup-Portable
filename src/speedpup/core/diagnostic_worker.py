# SPDX-License-Identifier: GPL-3.0-or-later
"""Internal diagnostic worker commands and Qt-free process entry point."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
import io
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import time

WORKER_FLAG = "--speedpup-worker"
WORKER_MODULE = "speedpup.core.diagnostic_worker"
EXIT_INVALID_INVOCATION = 2
EXIT_WORKER_FAILED = 1
_DNS_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


class WorkerMode(StrEnum):
    LOAD = "load"
    SYSTEM_DNS = "system-dns"


@dataclass(frozen=True, slots=True)
class WorkerRuntime:
    executable: Path
    platform: str
    frozen: bool = False
    # Supplied by trusted package code only, never by arguments or environment.
    windows_helper: Path | None = None

    @classmethod
    def current(cls) -> WorkerRuntime:
        executable = Path(sys.executable)
        frozen = bool(getattr(sys, "frozen", False))
        helper = executable.parent / "SpeedPupWorker.exe" if frozen and sys.platform == "win32" else None
        return cls(executable, sys.platform, frozen, helper)


def _valid_arguments(mode: WorkerMode, args: Sequence[str]) -> bool:
    if mode is WorkerMode.LOAD:
        return len(args) == 2 and args[0] in ("download", "upload") and args[1] in ("24", "128", "256")
    if len(args) != 1 or not 1 <= len(args[0]) <= 254:
        return False
    host = args[0].removesuffix(".")
    return len(host) <= 253 and all(_DNS_LABEL.fullmatch(label) for label in host.split("."))


def _windows_helper(runtime: WorkerRuntime) -> Path:
    helper = runtime.windows_helper
    if helper is None or not helper.is_absolute() or helper.suffix.lower() != ".exe":
        raise OSError("The packaged diagnostic worker executable is unavailable.")
    try:
        info = helper.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise OSError
        resolved = helper.resolve(strict=True)
        if (resolved.suffix.lower() != ".exe" or not resolved.is_file()
                or resolved.parent != runtime.executable.resolve(strict=True).parent
                or resolved.samefile(runtime.executable)):
            raise OSError
    except (OSError, RuntimeError, ValueError):
        raise OSError("The packaged diagnostic worker executable is unavailable.") from None
    return resolved


def worker_command(
    mode: WorkerMode, *args: str, runtime: WorkerRuntime | None = None,
) -> list[str]:
    """Build only the two internal worker commands. No shell or interpreter code."""
    if not isinstance(mode, WorkerMode) or not _valid_arguments(mode, args):
        raise ValueError("Invalid diagnostic worker arguments.")
    context = runtime if runtime is not None else WorkerRuntime.current()
    if not context.executable.is_absolute():
        raise OSError("The diagnostic launcher executable is unavailable.")
    suffix = [WORKER_FLAG, mode.value, *args]
    if not context.frozen:
        return [str(context.executable), "-m", WORKER_MODULE, *suffix]
    if context.platform == "win32":
        return [str(_windows_helper(context)), *suffix]
    if context.platform in ("linux", "darwin"):
        return [str(context.executable), *suffix]
    raise OSError("Diagnostic worker launch is unsupported on this platform.")


def worker_pipe_options(*, with_input: bool = False) -> dict[str, object]:
    options = {
        "stdin": subprocess.PIPE if with_input else subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    return options


def _run_system_dns(host: str) -> int:
    started = time.monotonic()
    try:
        socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return EXIT_WORKER_FAILED
    print((time.monotonic() - started) * 1000, flush=True)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run a worker or exit with a fixed, private error message."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) >= 2 and args[0] == WORKER_FLAG:
        try:
            mode = WorkerMode(args[1])
        except ValueError:
            pass
        else:
            if _valid_arguments(mode, args[2:]):
                if sys.stdout is None:
                    return EXIT_WORKER_FAILED
                try:
                    # The parent decodes UTF-8 regardless of the user's locale or
                    # PYTHONIOENCODING. Redirected pipes are ordinary text wrappers.
                    if isinstance(sys.stdout, io.TextIOWrapper):
                        sys.stdout.reconfigure(encoding="utf-8")
                    if mode is WorkerMode.SYSTEM_DNS:
                        return _run_system_dns(args[2])
                    if isinstance(sys.stdin, io.TextIOWrapper):
                        sys.stdin.reconfigure(encoding="utf-8")
                    from .diagnostic_load import cli
                    return cli(args[2:])
                except (OSError, UnicodeError):
                    return EXIT_WORKER_FAILED
    if sys.stderr is not None:
        print("Invalid diagnostic worker invocation.", file=sys.stderr)
    return EXIT_INVALID_INVOCATION


def dispatch_if_requested(argv: Sequence[str]) -> int | None:
    """The reserved flag never permits fallthrough into GUI startup."""
    return main(argv) if WORKER_FLAG in argv else None


if __name__ == "__main__":
    raise SystemExit(main())
