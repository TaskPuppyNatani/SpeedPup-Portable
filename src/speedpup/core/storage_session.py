# SPDX-License-Identifier: GPL-3.0-or-later
"""Session ownership and failure handling for local application storage."""

from __future__ import annotations

import errno
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
from threading import RLock

from speedpup.core.history import HistoryAccessError
from speedpup.core.history_paths import (
    HISTORY_DB_FILENAME,
    PORTABLE_DATA_DIR,
    PORTABLE_LOCK_FILENAME,
    RETENTION_SETTINGS_FILENAME,
    SQLITE_SIDECAR_SUFFIXES,
    StorageConfiguration,
    StorageMode,
    ensure_storage_directory,
    is_redirected,
)

if os.name == "nt":
    import msvcrt
else:
    import fcntl


_MEDIA_ERRNOS = {errno.EACCES, errno.EPERM, errno.EROFS, errno.EIO, errno.ENOENT,
                 errno.ENOTDIR, errno.ENODEV, errno.ENXIO, errno.ESTALE}
_SQLITE_MEDIA_CODES = {sqlite3.SQLITE_READONLY, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_CANTOPEN}


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _regular_file(path: Path) -> os.stat_result:
    info = path.lstat()
    if is_redirected(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise HistoryAccessError(f"Portable storage requires an unlinked regular file at {path}.")
    return info


class StorageSession:
    """Keep the chosen location and, when required, its OS lock until shutdown."""

    def __init__(self, configuration: StorageConfiguration) -> None:
        self.configuration = configuration
        self._mutex = RLock()
        self._error = configuration.error
        self._fd: int | None = None
        self._directory: Path | None = None
        self._directory_identity: tuple[int, int] | None = None
        self._lock_identity: tuple[int, int] | None = None
        self._db_identity: tuple[int, int] | None = None
        self._closed = False

    @property
    def error(self) -> str | None:
        with self._mutex:
            return self._error

    @property
    def requires_ownership(self) -> bool:
        return self.configuration.mode is StorageMode.PORTABLE or self._directory is not None

    @property
    def database_ready(self) -> bool:
        with self._mutex:
            return self._db_identity is not None

    def manages_destination(self, destination: Path) -> bool:
        return self._directory is not None and destination.resolve().is_relative_to(self._directory)

    def open(self) -> None:
        """Acquire portable ownership before checking or opening managed files."""
        with self._mutex:
            if self._fd is not None:
                raise RuntimeError("The storage session is already open.")
            self._require_session()
            directory = self.configuration.directory
            assert directory is not None
            if self.configuration.mode is not StorageMode.PORTABLE:
                if self.configuration.mode is not StorageMode.OVERRIDE:
                    return
                # An override of a portable data directory must respect its lock.
                resolved = directory.resolve()
                lock_path = resolved / PORTABLE_LOCK_FILENAME
                if not (
                    resolved.name.casefold() == PORTABLE_DATA_DIR.casefold()
                    or os.path.lexists(lock_path)
                ):
                    database = self.configuration.database
                    assert database is not None
                    ensure_storage_directory(database)
                    with tempfile.TemporaryFile(dir=directory) as probe:
                        probe.write(b"\0")
                        probe.flush()
                    return
                directory = resolved

            directory.mkdir(mode=0o700, exist_ok=True)
            info = directory.lstat()
            if is_redirected(info) or not stat.S_ISDIR(info.st_mode):
                raise HistoryAccessError("The portable data directory is redirected or invalid.")

            lock_path = directory / PORTABLE_LOCK_FILENAME
            try:
                _regular_file(lock_path)
            except FileNotFoundError:
                pass
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            fd = os.open(lock_path, flags, 0o600)
            try:
                lock_identity = _identity(os.fstat(fd))
                if lock_identity != _identity(_regular_file(lock_path)):
                    raise HistoryAccessError("The portable storage lock changed while opening it.")
                try:
                    if os.name == "nt":
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    if exc.errno in (errno.EACCES, errno.EAGAIN):
                        raise HistoryAccessError("Another SpeedPup instance owns this portable storage.") from exc
                    raise
            except BaseException:
                os.close(fd)
                raise
            self._fd = fd
            self._directory = directory
            self._directory_identity = _identity(info)
            self._lock_identity = lock_identity
            self.require_access()

    def mark_database_ready(self) -> None:
        with self._mutex:
            self.require_access()
            if self._directory is not None:
                self._db_identity = _identity(_regular_file(self._directory / HISTORY_DB_FILENAME))

    def fail_startup(self, error: Exception) -> None:
        with self._mutex:
            self._error = f"Storage could not be opened: {error}"
            self._release_lock()

    def _fail_media(self, detail: str) -> None:
        self._error = (
            f"Portable storage is unavailable: {detail} "
            "Close SpeedPup and reopen it after restoring access."
        )

    def note_io_error(self, error: OSError | sqlite3.Error) -> None:
        with self._mutex:
            if self._fd is None or self._error is not None:
                return
            if isinstance(error, OSError):
                unavailable = error.errno in _MEDIA_ERRNOS
            else:
                unavailable = ((getattr(error, "sqlite_errorcode", 0) or 0) & 0xFF) in _SQLITE_MEDIA_CODES
            if unavailable:
                self._fail_media(str(error))

    def require_access(self) -> None:
        with self._mutex:
            self._require_session()
            if self.configuration.mode is StorageMode.PORTABLE and self._fd is None:
                raise HistoryAccessError("Portable storage ownership has not been acquired.")
            if self._directory is None:
                return
            try:
                self._check_location()
            except (OSError, HistoryAccessError) as exc:
                self._fail_media(str(exc))
                raise HistoryAccessError(self._error) from exc

    def _require_session(self) -> None:
        if self._closed:
            raise HistoryAccessError("The storage session has closed.")
        if self._error is not None:
            raise HistoryAccessError(self._error)

    def _check_location(self) -> None:
        directory = self._directory
        assert directory is not None
        info = directory.lstat()
        if is_redirected(info) or not stat.S_ISDIR(info.st_mode) or _identity(info) != self._directory_identity:
            raise HistoryAccessError("The portable data directory changed or was disconnected.")
        if _identity(_regular_file(directory / PORTABLE_LOCK_FILENAME)) != self._lock_identity:
            raise HistoryAccessError("The portable storage lock changed or was disconnected.")
        for name in (HISTORY_DB_FILENAME, RETENTION_SETTINGS_FILENAME,
                     *(HISTORY_DB_FILENAME + suffix for suffix in SQLITE_SIDECAR_SUFFIXES)):
            try:
                info = _regular_file(directory / name)
            except FileNotFoundError:
                if name != HISTORY_DB_FILENAME or self._db_identity is None:
                    continue
                raise
            if name == HISTORY_DB_FILENAME and self._db_identity is not None:
                if _identity(info) != self._db_identity:
                    raise HistoryAccessError("The portable history database was replaced.")

    def _release_lock(self) -> None:
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)

    def close(self) -> None:
        with self._mutex:
            self._closed = True
            self._release_lock()
