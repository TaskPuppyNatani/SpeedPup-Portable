"""Offline coverage across the real diagnostic worker process boundary."""

from __future__ import annotations

from dataclasses import replace
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
import time

import pytest

from speedpup.core import bufferbloat, diagnostic_worker as worker, diagnostics_backend
from speedpup.core.diagnostic_ping import PingSample
from speedpup.core.diagnostics import MAX_LOAD_SERVER_INPUT, DiagnosticsCancelled
from speedpup.core.models import Server
from speedpup.core.process_environment import host_command_environment
from speedpup.core.servers import server_to_entry

_OFFLINE_CHILD = """
import os
from pathlib import Path
import socket
import sys
import time

class BlockApplicationImports:
    def find_spec(self, fullname, *args):
        forbidden = ('PySide6', 'speedpup.gui', 'speedpup.core.history',
                     'speedpup.core.history_paths', 'speedpup.core.history_store',
                     'speedpup.core.retention', 'speedpup.core.storage_session')
        if fullname in forbidden or fullname.startswith(('speedpup.gui.', 'PySide6.')):
            os._exit(91)

sys.meta_path.insert(0, BlockApplicationImports())

def resolve(host, port, *, type):
    assert type == socket.SOCK_STREAM and port is None
    if host == 'stall.fixture':
        Path(os.environ['WORKER_TEST_STARTED']).touch()
        time.sleep(30)
    if host != 'ok.fixture':
        raise socket.gaierror('private resolver exception marker')
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 0))]

def no_network(*args, **kwargs):
    os._exit(92)

socket.getaddrinfo = resolve
socket.socket.connect = no_network

if '--speedpup-worker' in sys.argv and 'load' in sys.argv:
    if os.environ.get('WORKER_TEST_STALL_LOAD') == '1':
        Path(os.environ['WORKER_TEST_STARTED']).touch()
        time.sleep(30)
    from speedpup.core import diagnostic_load as load

    class Response:
        status = 200
        def read(self, size):
            time.sleep(.002)
            return b'x' * size

    class Connection:
        def request(self, *args, **kwargs):
            pass
        def getresponse(self):
            return Response()
        def close(self):
            pass

    load._discover = no_network
    load._connection = lambda *args: Connection()
    load.LOAD_SECONDS = .15
    load.WORKERS = 1
"""


@pytest.fixture
def offline_child(tmp_path, monkeypatch):
    (tmp_path / "sitecustomize.py").write_text(_OFFLINE_CHILD, encoding="utf-8")
    (tmp_path / "portable.flag").touch()
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("SPEEDPUP_DATA_DIR", str(tmp_path / "disallowed-storage"))
    monkeypatch.setenv("WORKER_TEST_STARTED", str(tmp_path / "worker-started"))
    monkeypatch.delenv("SPEEDPUP_DIAGNOSTIC_SERVER_STDIN", raising=False)
    monkeypatch.delenv("SPEEDPUP_DIAGNOSTIC_TRACE_CHILD", raising=False)
    monkeypatch.chdir(tmp_path)
    yield tmp_path
    assert not (tmp_path / "disallowed-storage").exists()
    assert not (tmp_path / "SpeedPup-data").exists()


def _run(command, **kwargs):
    return subprocess.run(command, capture_output=True, encoding="utf-8", timeout=8, **kwargs)


def _server():
    return Server("7", "Fixture", "", "https://load.fixture/backend/",
                  "https://load.fixture/backend/ping", "https://load.fixture/backend/download",
                  "https://load.fixture/backend/upload")


def test_source_command_and_frozen_posix_contract():
    args = (worker.WorkerMode.SYSTEM_DNS, "ok.fixture")
    assert worker.worker_command(*args) == [
        sys.executable, "-m", worker.WORKER_MODULE, worker.WORKER_FLAG, "system-dns", "ok.fixture",
    ]
    for platform in ("linux", "darwin"):
        runtime = worker.WorkerRuntime(Path(sys.executable), platform, frozen=True)
        assert worker.worker_command(*args, runtime=runtime) == [
            sys.executable, worker.WORKER_FLAG, "system-dns", "ok.fixture",
        ]


def test_windows_helper_contract_fails_closed(tmp_path, monkeypatch):
    app, helper = (tmp_path / "SpeedPup.exe").resolve(), (tmp_path / "Diagnostic worker.exe").resolve()
    app.touch()
    helper.touch()
    args = (worker.WorkerMode.LOAD, "upload", "128")

    def command(candidate):
        return worker.worker_command(*args, runtime=worker.WorkerRuntime(app, "win32", True, candidate))

    assert command(helper) == [str(helper), worker.WORKER_FLAG, "load", "upload", "128"]
    for candidate in (None, Path("relative.exe"), tmp_path / "missing.exe", tmp_path, app):
        with pytest.raises(OSError, match="executable is unavailable"):
            command(candidate)
    outside = tmp_path / "other"
    outside.mkdir()
    foreign_helper = outside / "worker.exe"
    foreign_helper.touch()
    with pytest.raises(OSError, match="executable is unavailable"):
        command(foreign_helper)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    options = worker.worker_pipe_options(with_input=True)
    assert options["creationflags"] == 0x08000000
    assert options["stdin"] == options["stdout"] == subprocess.PIPE
    assert options["stderr"] == subprocess.DEVNULL


def test_windows_frozen_runtime_uses_sibling_helper(monkeypatch, tmp_path):
    app = tmp_path / "SpeedPup.exe"
    monkeypatch.setattr(sys, "executable", str(app))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert worker.WorkerRuntime.current().windows_helper == tmp_path / "SpeedPupWorker.exe"


def test_windows_worker_rejects_redirected_helper(tmp_path, make_symlink):
    app = tmp_path / "SpeedPup.exe"
    app.touch()
    actual = tmp_path / "actual.exe"
    actual.touch()
    helper = tmp_path / "SpeedPupWorker.exe"
    make_symlink(helper, actual)
    runtime = worker.WorkerRuntime(app, "win32", True, helper)
    with pytest.raises(OSError, match="executable is unavailable"):
        worker.worker_command(worker.WorkerMode.SYSTEM_DNS, "localhost", runtime=runtime)


@pytest.mark.parametrize("args", [
    ("unknown", "private-argument"),
    ("load", "download", "1"),
    ("load", "bad-direction", "24"),
    ("load", "download", "24", "extra"),
    ("system-dns", "-c"),
    ("system-dns", "ok.fixture;private-argument"),
    ("system-dns",),
])
def test_rejected_worker_never_starts_application(offline_child, args):
    outcome = _run([sys.executable, "-m", "speedpup", worker.WORKER_FLAG, *args])
    assert outcome.returncode == 2
    assert outcome.stdout == ""
    assert outcome.stderr.strip() == "Invalid diagnostic worker invocation."
    assert worker.dispatch_if_requested(["ordinary", worker.WORKER_FLAG, *args]) == 2


def test_worker_command_validates_arguments_and_missing_streams(monkeypatch):
    with pytest.raises(ValueError):
        worker.worker_command(worker.WorkerMode.SYSTEM_DNS, "ok.fixture", "-c")
    with pytest.raises(ValueError):
        worker.worker_command(worker.WorkerMode.LOAD, "upload", "24;anything")
    assert worker.dispatch_if_requested(["-platform", "offscreen"]) is None
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert worker.main([worker.WORKER_FLAG, "system-dns", "ok.fixture"]) == 1
    assert worker.main([worker.WORKER_FLAG, "invalid"]) == 2


def test_real_dns_worker_and_early_application_dispatch(offline_child, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "utf-16")
    value, reason = diagnostics_backend._system_dns("ok.fixture", Event())
    assert math.isfinite(value) and value >= 0 and reason is None
    assert diagnostics_backend._system_dns("failed.fixture", Event()) == (None, "DNS lookup failed")
    app = _run([sys.executable, "-m", "speedpup", worker.WORKER_FLAG, "system-dns", "ok.fixture"])
    assert app.returncode == 0 and float(app.stdout) >= 0 and app.stderr == ""


@pytest.mark.parametrize("cancel", [False, True])
def test_real_dns_worker_timeout_and_cancellation_reap_child(offline_child, record_children, cancel):
    event = Event()
    marker = offline_child / "worker-started"

    if cancel:
        trigger = _cancel_after_start(marker, event)
        try:
            with pytest.raises(DiagnosticsCancelled):
                diagnostics_backend._system_dns("stall.fixture", event)
        finally:
            trigger.join()
    else:
        assert diagnostics_backend._system_dns("stall.fixture", event) == (None, "DNS lookup timed out")
    assert marker.exists()
    assert len(record_children) == 1
    assert record_children[0].poll() is not None and record_children[0].stdout.closed


@pytest.fixture
def record_children(monkeypatch):
    original = subprocess.Popen
    children = []

    def spawn(*args, **kwargs):
        child = original(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", spawn)
    return children


def _cancel_after_start(marker, event):
    def cancel():
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not marker.exists():
            time.sleep(.01)
        event.set()

    trigger = Thread(target=cancel)
    trigger.start()
    return trigger


def test_real_load_cancellation_with_unread_server_pipe(offline_child, record_children, monkeypatch):
    monkeypatch.setenv("WORKER_TEST_STALL_LOAD", "1")
    monkeypatch.setattr(bufferbloat, "SUPERVISOR_SECONDS", 7)
    server = replace(_server(), name="Fixture" * 1800)
    event = Event()
    marker = offline_child / "worker-started"
    trigger = _cancel_after_start(marker, event)
    try:
        with pytest.raises(DiagnosticsCancelled):
            bufferbloat.run_load_stage("download", "127.0.0.1", time.monotonic(),
                                       event, lambda *_: None, 24, server=server)
    finally:
        trigger.join()
    assert marker.exists()
    assert len(record_children) == 1
    child = record_children[0]
    assert child.poll() is not None and child.stdin.closed and child.stdout.closed


def test_real_load_worker_reads_validated_stdin_and_emits_json(offline_child, monkeypatch):
    server = _server()
    cmd = worker.worker_command(worker.WorkerMode.LOAD, "download", "24")
    env = {**os.environ, "SPEEDPUP_DIAGNOSTIC_SERVER_STDIN": "1",
           "SPEEDPUP_DIAGNOSTIC_TRACE_CHILD": "1", "PYTHONIOENCODING": "utf-16"}
    result = _run(cmd, input=json.dumps(server_to_entry(server)), env=env)
    assert result.returncode == 0, result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert any(e["kind"] == "server" and e["server"]["id"] == "7" for e in events)
    assert any(e["kind"] == "trace" and e["phase"] == "reused"
               for e in events if e.get("name") == "endpoint_selected")
    assert events[-1]["kind"] == "done" and events[-1]["clean"]
    assert 0 < events[-1]["bytes"] == events[-1]["accepted"] <= 24 * 1024 * 1024

    monkeypatch.setattr(bufferbloat, "ping_once", lambda *_: PingSample(5.0))
    stage = bufferbloat.run_load_stage("download", "127.0.0.1", time.monotonic(),
                                      Event(), lambda *_: None, 24, server=server)
    assert not stage.adequate and "missing_child_result" not in stage.failure_codes
    assert "activity_below_5_seconds" in stage.failure_codes


@pytest.mark.parametrize("payload", ["private invalid payload", "x" * (MAX_LOAD_SERVER_INPUT + 1)],
                         ids=["invalid-json", "oversized"])
def test_real_load_worker_rejects_bad_stdin_without_exposing_it(offline_child, payload):
    result = _run(
        worker.worker_command(worker.WorkerMode.LOAD, "download", "24"),
        input=payload, env={**os.environ, "SPEEDPUP_DIAGNOSTIC_SERVER_STDIN": "1"},
    )
    assert result.returncode == 1 and result.stderr == ""
    assert json.loads(result.stdout) == {"kind": "error", "message": "Invalid reused server specification"}


def test_load_supervisor_bounds_output_and_reaps_child(monkeypatch):
    original = subprocess.Popen
    children = []

    def spawn(_command, **options):
        child = original([sys.executable, "-c", "import time;print('x' * 70000,flush=True);time.sleep(30)"],
                         **options)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", spawn)
    result = bufferbloat.run_load_stage("download", "127.0.0.1", time.monotonic(), Event(), lambda *_: None)
    assert not result.adequate and result.failure_codes == ("child_output_limit",)
    assert children[0].poll() is not None


def test_frozen_linux_host_environment_does_not_change_worker_inheritance(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle:/user/lib")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/user/lib")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert host_command_environment()["LD_LIBRARY_PATH"] == "/user/lib"
    assert os.environ["LD_LIBRARY_PATH"] == "/bundle:/user/lib"
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    assert "LD_LIBRARY_PATH" not in host_command_environment()
    monkeypatch.setattr(sys, "frozen", False)
    assert host_command_environment()["LD_LIBRARY_PATH"] == "/bundle:/user/lib"


def test_normal_application_entry_still_opens_and_closes_offscreen(tmp_path, monkeypatch):
    monkeypatch.setenv("SPEEDPUP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    script = """
import runpy
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication([])
def close():
    assert any(window.windowTitle().startswith('SpeedPup Portable') for window in app.topLevelWidgets())
    app.closeAllWindows()
QTimer.singleShot(150, close)
runpy.run_module('speedpup', run_name='__main__')
"""
    outcome = _run([sys.executable, "-X", "faulthandler", "-c", script], cwd=tmp_path)
    assert outcome.returncode == 0, outcome.stderr
