"""Qt application entry point."""

from __future__ import annotations

import sys

from typing import TYPE_CHECKING

from speedpup.core.diagnostic_worker import WorkerRuntime, dispatch_if_requested

if TYPE_CHECKING:
    from speedpup.core.history_paths import LauncherContext


def main(
    *,
    launcher_context: LauncherContext | None = None,
    worker_runtime: WorkerRuntime | None = None,
) -> int:
    status = dispatch_if_requested(sys.argv[1:])
    if status is not None:
        return status

    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    from speedpup.core.diagnostics_backend import NetworkDiagnosticsBackend
    from speedpup.gui.main_window import MainWindow
    from speedpup.gui.theme import APP_STYLESHEET

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("SpeedPup Portable")
    app.setOrganizationName("TaskPuppyKreations")
    app.setApplicationVersion("0.1.0")
    app.setFont(QFont("Noto Sans", 10))
    app.setStyleSheet(APP_STYLESHEET)

    backend = NetworkDiagnosticsBackend(worker_runtime=worker_runtime) if worker_runtime is not None else None
    window = MainWindow(launcher_context=launcher_context, diagnostics_backend=backend)
    window.show()
    return app.exec()
