"""Frozen release checks use SQLite itself and fail closed on missing provenance."""

import json
from pathlib import Path
import runpy
import sqlite3
import sys

import pytest

from speedpup.core import release_sqlite


@pytest.fixture
def frozen_probe(monkeypatch, tmp_path):
    target = "x86_64-unknown-linux-gnu"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    carrier = bundle / "libpython3.12.so.1.0"
    # Freezing may rewrite this binary. The report must hash the loaded file.
    carrier.write_bytes(b"fixture for the frozen shared libpython")
    manifest = bundle / release_sqlite.PROVENANCE_FILE
    manifest.write_text(json.dumps(release_sqlite.build_provenance(target)), encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "version_info", release_sqlite.PYTHON_VERSION)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(release_sqlite, "native_target", lambda: target)
    monkeypatch.setattr(release_sqlite._sqlite3.__spec__, "origin", "built-in")
    monkeypatch.setattr(release_sqlite, "_posix_sqlite_path", lambda: carrier)
    return manifest, carrier


def _report_sqlite_identity(monkeypatch, version, source_id):
    connect = sqlite3.connect

    def connect_in_memory(database):
        assert database == ":memory:"
        connection = connect(database)
        connection.create_function("sqlite_version", 0, lambda: version)
        connection.create_function("sqlite_source_id", 0, lambda: source_id)
        return connection

    monkeypatch.setattr(sqlite3, "connect", connect_in_memory)


def test_corrected_frozen_probe_runs_before_gui_or_storage(frozen_probe, monkeypatch, tmp_path):
    _report_sqlite_identity(monkeypatch, release_sqlite.SQLITE_VERSION, release_sqlite.SQLITE_SOURCE_ID)
    report_path = tmp_path / "probe.json"
    storage = tmp_path / "storage"
    monkeypatch.setenv("SPEEDPUP_DATA_DIR", str(storage))
    monkeypatch.setitem(sys.modules, "speedpup.app", None)
    monkeypatch.setitem(sys.modules, "speedpup.core.diagnostic_worker", None)
    entry = Path(__file__).resolve().parents[1] / "packaging" / "frozen_entry.py"
    monkeypatch.setattr(sys, "argv", [str(entry), "--speedpup-verify-sqlite", str(report_path)])

    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(entry), run_name="__main__")

    assert result.value.code == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["verified"] is True
    assert report["sqlite_source_id"] == release_sqlite.SQLITE_SOURCE_ID
    assert report["architecture"]
    assert report["sqlite_carrier"]["sha256"] == release_sqlite.sha256(frozen_probe[1])
    assert not storage.exists()


@pytest.mark.parametrize("failure", ["uncorrected", "wrong-source", "no-manifest", "wrong-manifest", "outside"])
def test_frozen_release_probe_rejects_unverified_runtime(failure, frozen_probe, monkeypatch, tmp_path):
    manifest, carrier = frozen_probe
    version = "3.50.4" if failure == "uncorrected" else release_sqlite.SQLITE_VERSION
    source = "unverified source" if failure == "wrong-source" else release_sqlite.SQLITE_SOURCE_ID
    _report_sqlite_identity(monkeypatch, version, source)
    if failure == "no-manifest":
        manifest.unlink()
    elif failure == "wrong-manifest":
        manifest.write_text("{}", encoding="utf-8")
    elif failure == "outside":
        outside = carrier.rename(tmp_path / carrier.name)
        monkeypatch.setattr(release_sqlite, "_posix_sqlite_path", lambda: outside)

    report_path = tmp_path / "probe.json"
    assert release_sqlite.dispatch_probe(["--speedpup-verify-sqlite", str(report_path)]) == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["verified"] is False
    assert report["error"]


def test_freezer_rejects_an_unapproved_sqlite_carrier(frozen_probe):
    _, carrier = frozen_probe
    with pytest.raises(release_sqlite.RuntimeVerificationError, match="did not collect"):
        release_sqlite.verify_collected_carrier([(carrier.name, str(carrier), "BINARY")])
