"""Phase 5B storage resolution, ownership and application lifecycle checks."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event
import time

import pytest

from speedpup.core.history import HistoryAccessError, HistorySchemaError
from speedpup.core.history_export import ExportDestinationError, validate_export_destination
from speedpup.core.history_paths import (
    DATA_DIR_ENV, PORTABLE_LOCK_FILENAME, LauncherContext, LauncherKind,
    StorageMode, resolve_storage_configuration,
)
from speedpup.core.history_store import SQLiteHistoryStore
from speedpup.core.models import Server, TestResult as SpeedResult
from speedpup.core.retention import RetentionPolicy, load_retention_settings, save_retention_settings
from speedpup.core.storage_session import StorageSession


def distribution(root: Path, kind: LauncherKind = LauncherKind.APPIMAGE) -> LauncherContext:
    root.mkdir()
    artifact = root / {
        LauncherKind.APPIMAGE: "SpeedPup.AppImage", LauncherKind.WINDOWS_EXE: "SpeedPup.exe",
        LauncherKind.MACOS_APP: "SpeedPup.app", LauncherKind.SOURCE_LAUNCHER: "Launch SpeedPup",
    }[kind]
    if kind is LauncherKind.MACOS_APP:
        artifact.mkdir()
    else:
        artifact.touch()
    (root / "portable.flag").write_text("The marker contents are ignored.")
    return LauncherContext(kind, artifact)


@contextmanager
def opened(config):
    session = StorageSession(config)
    try:
        session.open()
        store = SQLiteHistoryStore(storage_session=session)
        if session.requires_ownership:
            store.initialize()
            session.mark_database_ready()
        try:
            yield session, store
        finally:
            store.close()
    finally:
        session.close()


def speed_result():
    base = "https://speed.example.test"
    server = Server("sample", "Example", "Example", base, base + "/ping", base + "/down", base + "/up")
    return SpeedResult(
        server=server, latency_ms=12, download_mbps=90, upload_mbps=25,
        finished_at=datetime.now(timezone.utc),
    )


def save_result(store):
    return store.save_speed_test(speed_result())


@pytest.mark.parametrize("kind", list(LauncherKind))
def test_outer_launcher_resolution_and_relocation(tmp_path, monkeypatch, kind):
    context = distribution(tmp_path / "Original", kind)
    other = tmp_path / "different directory"
    other.mkdir()
    (other / "portable.flag").touch()
    monkeypatch.chdir(other)
    config = resolve_storage_configuration(context, env={})
    assert config.mode is StorageMode.PORTABLE
    assert config.directory == context.artifact.parent / "SpeedPup-data"
    assert resolve_storage_configuration(env={}).mode is StorageMode.STANDARD
    moved = tmp_path / "Relocated"
    context.artifact.parent.rename(moved)
    relocated = LauncherContext(kind, moved / context.artifact.name)
    assert resolve_storage_configuration(relocated, env={}).directory == moved / "SpeedPup-data"


def test_precedence_missing_marker_and_untrusted_runtime(tmp_path):
    context = distribution(tmp_path / "Distribution")
    standard = resolve_storage_configuration(env={})
    override = tmp_path / "override"
    selected = resolve_storage_configuration(context, env={DATA_DIR_ENV: str(override)})
    assert (selected.mode, selected.directory, selected.error) == (StorageMode.OVERRIDE, override, None)
    invalid = resolve_storage_configuration(context, env={DATA_DIR_ENV: "relative"})
    assert invalid.mode is StorageMode.OVERRIDE and invalid.error and invalid.directory is None
    (context.artifact.parent / "portable.flag").unlink()
    assert resolve_storage_configuration(context, env={}) == standard
    for folder in ("_MEI100", ".mount_bundle123", "SpeedPup.app"):
        embedded = distribution(tmp_path / folder, LauncherKind.SOURCE_LAUNCHER)
        result = resolve_storage_configuration(embedded, env={})
        assert result.error and result.directory is None
    result = resolve_storage_configuration(
        LauncherContext(context.kind, context.artifact, (context.artifact.parent,)), env={}
    )
    assert result.error and result.directory is None


def test_resolves_launcher_link_and_rejects_redirected_marker_and_directory(tmp_path, make_symlink):
    context = distribution(tmp_path / "Distribution")
    link = tmp_path / "link.AppImage"
    make_symlink(link, context.artifact)
    (tmp_path / "portable.flag").touch()
    config = resolve_storage_configuration(LauncherContext(context.kind, link), env={})
    assert config.directory == context.artifact.parent / "SpeedPup-data"
    marker = context.artifact.parent / "portable.flag"
    marker.unlink()
    make_symlink(marker, tmp_path / "portable.flag")
    assert resolve_storage_configuration(context, env={}).error
    marker.unlink()
    marker.touch()
    make_symlink(config.directory, tmp_path, target_is_directory=True)
    assert resolve_storage_configuration(context, env={}).error


def test_rejects_hard_linked_database(tmp_path):
    context = distribution(tmp_path / "Distribution")
    config = resolve_storage_configuration(context, env={})
    config.directory.mkdir()
    outside = tmp_path / "do-not-touch"
    outside.write_bytes(b"original")
    os.link(outside, config.database)
    with pytest.raises(HistoryAccessError, match="regular file"), opened(config):
        pytest.fail("an aliased database was opened")
    assert outside.read_bytes() == b"original"


def test_standard_history_and_retention_are_separate_from_portable(tmp_path, monkeypatch):
    monkeypatch.delenv(DATA_DIR_ENV, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    standard = resolve_storage_configuration()
    assert not standard.database.exists()
    # Simulate the existing installation with the pre-5B repository API.
    previous = SQLiteHistoryStore()
    standard_record = save_result(previous)
    previous.close()
    with opened(standard) as (_, store):
        assert store.get_record(standard_record.record_id) is not None
    config = resolve_storage_configuration(distribution(tmp_path / "Distribution"), env={})
    with opened(config) as (session, store):
        assert store.count_records() == 0
        portable_record = save_result(store)
        save_retention_settings(config.retention, RetentionPolicy.DAYS_30, storage_session=session)
        with closing(sqlite3.connect(config.database)) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        lock_file = config.directory / PORTABLE_LOCK_FILENAME
        alias = config.directory / "export.csv"
        os.link(lock_file, alias)
        try:
            with pytest.raises(ExportDestinationError, match="managed storage"):
                validate_export_destination(alias, protected_db_path=config.database)
        finally:
            alias.unlink()
    with opened(config) as (_, store):
        assert store.get_record(portable_record.record_id) is not None
        assert store.get_record(standard_record.record_id) is None
        assert load_retention_settings(config.retention).policy is RetentionPolicy.DAYS_30
    assert not standard.retention.exists()


def test_wal_rejection_and_foreign_database_preservation(tmp_path):
    config = resolve_storage_configuration(distribution(tmp_path / "Distribution"), env={})
    session = StorageSession(config)
    try:
        session.open()
        store = SQLiteHistoryStore(storage_session=session)
        with closing(sqlite3.connect(":memory:")) as conn:
            with pytest.raises(HistoryAccessError, match="requires SQLite WAL"):
                store._preflight_and_enable_wal(conn)
        with closing(sqlite3.connect(config.database)) as conn:
            conn.execute("CREATE TABLE foreign_data (value TEXT)")
        before = config.database.read_bytes()
        with pytest.raises(HistorySchemaError, match="unrecognized"):
            store.initialize()
        assert config.database.read_bytes() == before
    finally:
        session.close()


def test_os_ownership_blocks_live_process_and_recovers_after_crash(tmp_path):
    context = distribution(tmp_path / "Distribution")
    config = resolve_storage_configuration(context, env={})
    ready = tmp_path / "child-ready"
    child = subprocess.Popen(
        [sys.executable, "-X", "faulthandler", "-c", """
from pathlib import Path
import sys, time
from speedpup.core.history_paths import StorageConfiguration, StorageMode
from speedpup.core.storage_session import StorageSession
session = StorageSession(StorageConfiguration(StorageMode.PORTABLE, Path(sys.argv[1])))
session.open()
Path(sys.argv[2]).touch()
time.sleep(20)
""", str(config.directory), str(ready)],
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(.02)
        assert ready.exists() and child.poll() is None
        with pytest.raises(HistoryAccessError, match="Another SpeedPup instance"), opened(config):
            pytest.fail("the live process's lock was stolen")
        via_override = resolve_storage_configuration(env={DATA_DIR_ENV: str(config.directory)})
        with pytest.raises(HistoryAccessError, match="Another SpeedPup instance"), opened(via_override):
            pytest.fail("an environment override bypassed ownership")
    finally:
        child.kill()
        child.wait(timeout=5)
    with opened(config) as (_, store):
        assert store.schema_version() is not None


@pytest.mark.skipif(os.name == "nt", reason="Windows may block renaming an open directory")
def test_replaced_portable_location_is_never_recreated(tmp_path):
    config = resolve_storage_configuration(distribution(tmp_path / "Distribution"), env={})
    with opened(config) as (session, store):
        moved = config.directory.with_name("original media")
        config.directory.rename(moved)
        config.directory.mkdir()
        with pytest.raises(HistoryAccessError, match="reopen"):
            save_result(store)
        with pytest.raises(HistoryAccessError, match="reopen"):
            save_retention_settings(config.retention, RetentionPolicy.DAYS_30, storage_session=session)
        assert not list(config.directory.iterdir())
        config.directory.rmdir()
        moved.rename(config.directory)
        with pytest.raises(HistoryAccessError, match="reopen"):
            save_result(store)
    with opened(config) as (_, store):
        assert save_result(store).inserted


def test_sqlite_io_failure_fences_writes_but_busy_does_not(tmp_path, monkeypatch):
    config = resolve_storage_configuration(distribution(tmp_path / "Distribution"), env={})
    with opened(config) as (session, store):
        def inject(code):
            def connect(*args, **kwargs):
                failure = sqlite3.OperationalError("injected SQLite failure")
                failure.sqlite_errorcode = code
                raise failure
            return connect

        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", inject(sqlite3.SQLITE_BUSY))
            with pytest.raises(HistoryAccessError, match="injected"):
                store.count_records()
            assert session.error is None
            patch.setattr(sqlite3, "connect", inject(sqlite3.SQLITE_IOERR))
            with pytest.raises(HistoryAccessError, match="injected"):
                store.count_records()
        with pytest.raises(HistoryAccessError, match="reopen"):
            save_retention_settings(config.retention, RetentionPolicy.DAYS_30, storage_session=session)
        assert not config.retention.exists()


def _wait_for(app, condition):
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.01)
    assert condition()


def test_window_ownership_drains_writes_and_reports_modes(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from speedpup.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    monkeypatch.delenv(DATA_DIR_ENV, raising=False)
    context = distribution(tmp_path / "Distribution")
    config = resolve_storage_configuration(context)
    window = MainWindow(launcher_context=context)
    window.show()
    started, release = Event(), Event()
    original = window.history_store.delete_expired_records

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    try:
        assert window.history_view.storage_mode_label.text() == "Portable"
        assert window.settings_storage_directory.text() == str(config.directory)
        assert window.settings_storage_status.text() == "Available"
        monkeypatch.setattr(window.history_store, "delete_expired_records", delayed)
        window._history_writer.request_retention_policy(RetentionPolicy.DAYS_30)
        _wait_for(app, lambda: not window._history_writer.is_running())
        assert load_retention_settings(config.retention).policy is RetentionPolicy.DAYS_30
        window._history_writer.enqueue_retention_cleanup(trigger="manual")
        _wait_for(app, started.is_set)
        assert not window.close()
        with pytest.raises(HistoryAccessError, match="Another SpeedPup instance"), opened(config):
            pytest.fail("ownership released while a worker was active")
    finally:
        release.set()
        window.close()
        _wait_for(app, lambda: not window.isVisible())
    with opened(config):
        pass


def test_window_handles_invalid_override_and_read_only_portable_storage(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from speedpup.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    context = distribution(tmp_path / "Distribution")
    monkeypatch.setenv(DATA_DIR_ENV, "invalid")
    window = MainWindow(launcher_context=context)
    try:
        assert "Explicit Override" in window.settings_storage_mode.text()
        assert "must be an absolute path" in window.settings_storage_status.text()
        assert window.history_view.view_state == "storage_unavailable"
        assert window.start_button.isEnabled()
        assert window.monitor_view.start_button.isEnabled()
        assert not window.history_view.retention_combo.isEnabled()
        window._on_result(speed_result())
        _wait_for(app, lambda: window.last_persistence_error is not None)
        assert "90.0 Mbps down" in window.speed_current_detail.text()
        assert not (context.artifact.parent / "SpeedPup-data").exists()
    finally:
        window.close()
        _wait_for(app, lambda: window.history_store.is_closed)

    monkeypatch.delenv(DATA_DIR_ENV)
    real_open = os.open

    def read_only(path, flags, *args, **kwargs):
        if Path(path).name == PORTABLE_LOCK_FILENAME:
            raise PermissionError(13, "Read-only test volume", path)
        return real_open(path, flags, *args, **kwargs)

    data = context.artifact.parent / "SpeedPup-data"
    data.mkdir()
    actual_permissions = os.name == "posix" and os.geteuid() != 0
    if actual_permissions:
        data.chmod(0o500)
    else:
        monkeypatch.setattr(os, "open", read_only)
    window = MainWindow(launcher_context=context)
    try:
        assert "Portable" in window.settings_storage_mode.text()
        assert "Unavailable" in window.settings_storage_status.text()
        assert not (data / "history.sqlite3").exists()
    finally:
        if actual_permissions:
            data.chmod(0o700)
        window.close()
        _wait_for(app, lambda: window.history_store.is_closed)


def test_retention_io_error_stops_portable_history_writes(tmp_path, monkeypatch):
    import errno

    config = resolve_storage_configuration(distribution(tmp_path / "Distribution"), env={})
    with opened(config) as (session, store):
        original = Path.read_text

        def unreadable(path, *args, **kwargs):
            if path == config.retention:
                raise OSError(errno.EIO, "injected media error")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", unreadable)
        settings = load_retention_settings(config.retention, storage_session=session)
        assert settings.policy is RetentionPolicy.KEEP_FOREVER and settings.load_warning
        with pytest.raises(HistoryAccessError, match="reopen"):
            save_result(store)
