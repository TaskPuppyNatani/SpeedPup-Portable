"""Offline checks for the Windows frozen launch and packaging contract."""

from pathlib import Path

from speedpup.core.history_paths import DATA_DIR_ENV, LauncherKind, StorageMode, resolve_storage_configuration
from speedpup.core.launcher_context import resolve_frozen_launcher_context


def test_windows_frozen_launcher_resolves_storage_outside_runtime(tmp_path: Path) -> None:
    app = tmp_path / "SpeedPup.exe"
    app.touch()
    runtime = tmp_path / "_internal"
    runtime.mkdir()
    (tmp_path / "portable.flag").touch()
    context = resolve_frozen_launcher_context(app, meipass=runtime, platform_name="win32", env={})
    assert context is not None and context.kind is LauncherKind.WINDOWS_EXE
    assert resolve_storage_configuration(context, env={}).directory == tmp_path / "SpeedPup-data"
    override = tmp_path / "override"
    assert resolve_storage_configuration(context, env={DATA_DIR_ENV: str(override)}).directory == override
    (tmp_path / "portable.flag").unlink()
    assert resolve_storage_configuration(context, env={}).mode is StorageMode.STANDARD


def test_windows_spec_includes_windowed_gui_and_console_worker() -> None:
    spec = (Path(__file__).resolve().parents[1] / "packaging" / "speedpup.spec").read_text(encoding="utf-8")
    windows = spec.split('elif sys.platform == "win32":', 1)[1].split('\nelse:', 1)[0]
    assert 'name="SpeedPup"' in windows and 'console=False' in windows
    assert 'name="SpeedPupWorker"' in windows and 'console=True' in windows
    assert 'windows_worker_entry.py' in windows
