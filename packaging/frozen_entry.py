"""Frozen launcher. Worker dispatch precedes GUI and storage initialization."""
import sys

if sys.argv[1:2] == ["--speedpup-verify-sqlite"]:
    from speedpup.core.release_sqlite import dispatch_probe

    raise SystemExit(dispatch_probe(sys.argv[1:]))

from speedpup.core.diagnostic_worker import dispatch_if_requested

status = dispatch_if_requested(sys.argv[1:])
if status is not None:
    raise SystemExit(status)

from pathlib import Path
from speedpup.app import main
from speedpup.core.launcher_context import resolve_frozen_launcher_context

meipass = getattr(sys, "_MEIPASS", None)
launcher_context = resolve_frozen_launcher_context(
    Path(sys.executable),
    meipass=Path(meipass) if meipass else None,
)
raise SystemExit(main(launcher_context=launcher_context))
