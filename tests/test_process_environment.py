"""Controlled Windows process-creation tests without native subprocesses."""

from concurrent.futures import ThreadPoolExecutor
import subprocess
from threading import Event

import pytest

from speedpup.core import diagnostic_ping, routes
from speedpup.core import process_environment as environment


BUNDLE = r"C:\SpeedPup\_internal"
SYSTEM = r"C:\Windows\System32"


@pytest.fixture
def frozen_windows(monkeypatch):
    monkeypatch.setattr(environment, "frozen_windows", lambda: True)
    monkeypatch.setattr(environment.sys, "frozen", True, raising=False)
    monkeypatch.setattr(environment.sys, "_MEIPASS", BUNDLE, raising=False)
    monkeypatch.setattr(environment.sys, "executable", r"C:\SpeedPup\SpeedPup.exe")
    monkeypatch.setattr(environment, "_dll_restore_failed", False)
    state = {"directory": BUNDLE}
    monkeypatch.setattr(environment, "_native_directory", lambda api: (
        SYSTEM if api == "GetSystemDirectoryW" else state["directory"]
    ))
    monkeypatch.setattr(environment, "_set_dll_directory", lambda path: state.update(directory=path))
    return state


def test_windows_path_filter_is_child_only(frozen_windows, monkeypatch):
    monkeypatch.setenv("SPEEDPUP_FIXTURE_BUNDLE", BUNDLE)
    bundle_paths = r'"c:/SPEEDPUP/_internal/Qt/bin";%SPEEDPUP_FIXTURE_BUNDLE%\more;C:\SpeedPup;;relative'
    trusted_paths = r"C:\Windows\System32;C:\SpeedPup2\bin"
    original = {"Path": bundle_paths + ";" + trusted_paths, "Other": "kept"}
    child = environment.host_command_environment(env=original, platform_name="win32", frozen=True)
    assert child == {"Path": trusted_paths, "Other": "kept"}
    assert original["Path"].startswith(bundle_paths)
    assert environment.host_command_environment(env=original, platform_name="win32", frozen=False) == original


@pytest.mark.parametrize("failed", [False, True])
def test_host_launch_restores_exact_previous_directory(frozen_windows, monkeypatch, failed):
    previous = r"C:\alternate DLL directory"
    frozen_windows["directory"] = previous

    def spawn(command, **options):
        assert frozen_windows["directory"] is None
        assert command == [SYSTEM + r"\ping.exe", "-4"]
        assert options["cwd"] == SYSTEM
        if failed:
            raise OSError("CreateProcess failed")
        return sentinel

    sentinel = object()
    monkeypatch.setattr(subprocess, "Popen", spawn)
    if failed:
        with pytest.raises(OSError, match="CreateProcess failed"):
            environment.spawn_host_command(["ping", "-4"])
    else:
        assert environment.spawn_host_command(["ping", "-4"]) is sentinel
    assert frozen_windows["directory"] == previous


def test_restore_failure_reaps_child_and_blocks_later_launches(frozen_windows, monkeypatch):
    operations = []

    class Process:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            operations.append("reaped")

        def kill(self):
            operations.append("killed")

    def set_directory(path):
        if path is not None:
            raise environment.HostCommandIsolationError("restore rejected")
        frozen_windows["directory"] = path

    monkeypatch.setattr(environment, "_set_dll_directory", set_directory)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Process())
    with pytest.raises(environment.HostCommandIsolationError, match="Restart SpeedPup"):
        environment.spawn_host_command(["ping"])
    assert operations == ["killed", "reaped"]
    with pytest.raises(environment.HostCommandIsolationError, match="Restart SpeedPup"):
        with environment.bundled_worker_launch():
            pytest.fail("Bundled worker launched after failed DLL restoration")


def test_failed_dll_reset_prevents_host_launch(frozen_windows, monkeypatch):
    def fail_reset(path):
        assert path is None
        raise environment.HostCommandIsolationError("reset rejected")

    monkeypatch.setattr(environment, "_set_dll_directory", fail_reset)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unsafe host launch"))
    with pytest.raises(environment.HostCommandIsolationError, match="reset rejected"):
        environment.spawn_host_command(["ping"])
    assert frozen_windows["directory"] == BUNDLE


def test_worker_creation_waits_for_host_spawn_and_keeps_environment(frozen_windows, monkeypatch):
    host_creating = Event()
    allow_host_return = Event()
    worker_waiting = Event()
    lock = environment._windows_launch_lock
    worker_env = {"PATH": BUNDLE}

    class ObservedLock:
        def __enter__(self):
            if host_creating.is_set():
                worker_waiting.set()
            return lock.__enter__()

        def __exit__(self, *exc):
            return lock.__exit__(*exc)

    def spawn(command, **options):
        if command[0].endswith("ping.exe"):
            assert frozen_windows["directory"] is None
            host_creating.set()
            assert allow_host_return.wait(3)
        else:
            assert options["env"] is worker_env
            assert frozen_windows["directory"] == BUNDLE

    def launch_worker():
        with environment.bundled_worker_launch():
            subprocess.Popen(["worker.exe"], env=worker_env)

    monkeypatch.setattr(environment, "_windows_launch_lock", ObservedLock())
    monkeypatch.setattr(subprocess, "Popen", spawn)
    with ThreadPoolExecutor(2) as pool:
        host = pool.submit(environment.spawn_host_command, ["ping"])
        try:
            assert host_creating.wait(2)
            worker = pool.submit(launch_worker)
            assert worker_waiting.wait(2)
            assert not worker.done()
        finally:
            allow_host_return.set()
        host.result(timeout=3)
        worker.result(timeout=3)


@pytest.mark.parametrize("kind", ["ping", "route", "route-timeout"])
def test_real_host_call_path_restores_before_communicating(frozen_windows, monkeypatch, kind):
    route = kind != "ping"
    killed = Event()
    monkeypatch.setattr(environment.sys, "platform", "win32")
    monkeypatch.setattr(diagnostic_ping.platform, "system", lambda: "Windows")
    monkeypatch.setattr(routes.os, "name", "nt")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setenv("PATH", BUNDLE + ";" + SYSTEM)

    class Process:
        returncode = 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def poll(self):
            return 0

        def kill(self):
            killed.set()

        def communicate(self, timeout=None):
            assert frozen_windows["directory"] == BUNDLE
            if kind == "route-timeout" and not killed.is_set():
                raise subprocess.TimeoutExpired("powershell.exe", timeout)
            return ("[]" if route else "Reply time=1ms"), ""

    def spawn(arguments, **options):
        expected = r"\WindowsPowerShell\v1.0\powershell.exe" if route else r"\ping.exe"
        assert arguments[0] == SYSTEM + expected
        assert options["creationflags"] == subprocess.CREATE_NO_WINDOW
        assert options["env"]["PATH"] == SYSTEM
        assert frozen_windows["directory"] is None
        return Process()

    monkeypatch.setattr(subprocess, "Popen", spawn)
    if kind == "route-timeout":
        assert routes._run_windows_route_query() is None
        assert killed.is_set()
    elif route:
        assert routes._run_windows_route_query().stdout == "[]"
    else:
        assert diagnostic_ping.ping_once("127.0.0.1").latency_ms == 1
