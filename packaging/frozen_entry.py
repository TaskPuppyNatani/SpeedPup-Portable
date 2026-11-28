"""Frozen launcher. Worker dispatch precedes GUI and storage initialization."""
import sys

from speedpup.core.diagnostic_worker import dispatch_if_requested

status = dispatch_if_requested(sys.argv[1:])
if status is not None:
    raise SystemExit(status)

from pathlib import Path
from speedpup.app import main
from speedpup.core.history_paths import LauncherContext, LauncherKind

raise SystemExit(main(launcher_context=LauncherContext(
    LauncherKind.SOURCE_LAUNCHER, Path(sys.executable),
    (Path(sys._MEIPASS),),
)))
