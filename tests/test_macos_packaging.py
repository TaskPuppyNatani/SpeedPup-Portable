# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic macOS launcher, storage, worker, host-env, and static packaging tests.

These tests run on Linux using synthetic macOS paths, environments, and static
checks. They validate contracts and guardrails only and do NOT substitute for
native macOS builds, Cocoa rendering, or real Gatekeeper verification (Phase 5E.2).
"""

from __future__ import annotations

import ast
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys

import pytest

from speedpup.core.diagnostic_worker import WorkerMode, WorkerRuntime, worker_command
from speedpup.core.history_paths import (
    DATA_DIR_ENV,
    LauncherKind,
    StorageMode,
    resolve_data_dir,
    resolve_storage_configuration,
)
from speedpup.core.launcher_context import resolve_frozen_launcher_context
from speedpup.core.process_environment import host_command_environment

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_fake_macos_bundle(parent: Path, name: str = "SpeedPup Portable.app") -> tuple[Path, Path, Path]:
    bundle = parent / name
    exe = bundle / "Contents" / "MacOS" / "SpeedPup"
    frameworks = bundle / "Contents" / "Frameworks"
    exe.parent.mkdir(parents=True, exist_ok=True)
    frameworks.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"\xcf\xfa\xed\xfe")
    return bundle, exe, frameworks


def test_synthetic_macos_outer_bundle_and_storage_precedence(tmp_path: Path, monkeypatch) -> None:
    dist_dir = tmp_path / "USB"
    bundle, exe, frameworks = _make_fake_macos_bundle(dist_dir)
    (dist_dir / "portable.flag").touch()

    cwd = tmp_path / "unrelated-cwd"
    cwd.mkdir()
    (cwd / "portable.flag").touch()
    monkeypatch.chdir(cwd)

    context = resolve_frozen_launcher_context(exe, meipass=frameworks, env={}, platform_name="darwin")
    assert context is not None
    assert context.kind is LauncherKind.MACOS_APP
    assert context.artifact == bundle.resolve()
    assert (bundle / "Contents").resolve() in context.runtime_directories
    assert frameworks.resolve() in context.runtime_directories

    # Precedence 2: portable storage beside outer .app bundle
    portable = resolve_storage_configuration(context, env={})
    assert portable.mode is StorageMode.PORTABLE
    assert portable.directory == dist_dir / "SpeedPup-data"
    assert portable.error is None

    # Precedence 1: explicit SPEEDPUP_DATA_DIR overrides portable.flag
    override_dir = tmp_path / "explicit-override"
    overridden = resolve_storage_configuration(context, env={DATA_DIR_ENV: str(override_dir)})
    assert overridden.mode is StorageMode.OVERRIDE
    assert overridden.directory == override_dir
    assert overridden.error is None

    # Precedence 3: standard storage when portable.flag is absent
    (dist_dir / "portable.flag").unlink()
    standard = resolve_storage_configuration(context, env={})
    assert standard.mode is StorageMode.STANDARD
    assert standard.error is None
    assert resolve_data_dir(env={}, platform_name="darwin", home="/Users/tester") == PurePosixPath(
        "/Users/tester/Library/Application Support/SpeedPup Portable"
    )


def test_synthetic_macos_gatekeeper_translocation_withholds_automatic_persistence(tmp_path: Path) -> None:
    translocated_parent = (
        tmp_path
        / "private"
        / "var"
        / "folders"
        / "xx"
        / "abc123"
        / "T"
        / "AppTranslocation"
        / "11111111-2222-3333-4444-555555555555"
        / "d"
    )
    bundle, exe, frameworks = _make_fake_macos_bundle(translocated_parent)

    context = resolve_frozen_launcher_context(exe, meipass=frameworks, env={}, platform_name="darwin")
    assert context is not None
    assert context.kind is LauncherKind.MACOS_APP
    assert context.artifact == bundle.resolve()

    # Without SPEEDPUP_DATA_DIR, conservative Phase 5A contract withholds automatic persistence
    blocked = resolve_storage_configuration(context, env={})
    assert blocked.directory is None
    assert blocked.error is not None
    assert "App Translocation" in blocked.error
    assert "SPEEDPUP_DATA_DIR" in blocked.error

    # Explicit override still succeeds during a translocated session
    override_dir = tmp_path / "explicit-translocated-data"
    overridden = resolve_storage_configuration(context, env={DATA_DIR_ENV: str(override_dir)})
    assert overridden.mode is StorageMode.OVERRIDE
    assert overridden.directory == override_dir
    assert overridden.error is None


def test_synthetic_macos_nested_bundle_is_rejected(tmp_path: Path) -> None:
    outer = tmp_path / "Outer.app" / "Contents" / "Helpers"
    bundle, exe, frameworks = _make_fake_macos_bundle(outer)
    context = resolve_frozen_launcher_context(exe, meipass=frameworks, env={}, platform_name="darwin")
    assert context is not None
    assert context.artifact == bundle.resolve()

    rejected = resolve_storage_configuration(context, env={})
    assert rejected.directory is None
    assert rejected.error is not None


def test_synthetic_macos_frozen_worker_commands_invoke_bundled_executable_directly(tmp_path: Path) -> None:
    _, exe, _ = _make_fake_macos_bundle(tmp_path / "Apps")
    runtime = WorkerRuntime(executable=exe, platform="darwin", frozen=True)

    dns_cmd = worker_command(WorkerMode.SYSTEM_DNS, "example.com", runtime=runtime)
    load_cmd = worker_command(WorkerMode.LOAD, "download", "24", runtime=runtime)

    assert dns_cmd == [str(exe), "--speedpup-worker", "system-dns", "example.com"]
    assert load_cmd == [str(exe), "--speedpup-worker", "load", "download", "24"]
    assert dns_cmd[0] != "open" and "python" not in Path(dns_cmd[0]).name.lower()


def test_synthetic_macos_host_command_environment_preserves_sbin_path_and_cleans_dyld() -> None:
    before_global_path = os.environ.get("PATH")
    # Finder / launchd minimal or empty PATH still resolves /sbin/ping, /sbin/ping6, /sbin/route
    env_empty = host_command_environment(env={}, platform_name="darwin", frozen=True)
    assert env_empty["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"

    env_restricted = host_command_environment(
        env={
            "PATH": "/opt/homebrew/bin:/usr/bin",
            "DYLD_LIBRARY_PATH": "/bundle/Frameworks",
            "DYLD_FRAMEWORK_PATH": "/bundle/Frameworks",
            "DYLD_FRAMEWORK_PATH_ORIG": "/custom/Frameworks",
        },
        platform_name="darwin",
        frozen=True,
    )
    assert env_restricted["PATH"] == "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    assert "DYLD_LIBRARY_PATH" not in env_restricted
    assert env_restricted["DYLD_FRAMEWORK_PATH"] == "/custom/Frameworks"
    assert os.environ.get("PATH") == before_global_path

    # Existing Linux frozen behavior remains unchanged
    env_linux = host_command_environment(
        env={"LD_LIBRARY_PATH": "/bundle:/orig", "LD_LIBRARY_PATH_ORIG": "/orig"},
        platform_name="linux",
        frozen=True,
    )
    assert env_linux["LD_LIBRARY_PATH"] == "/orig"


@pytest.mark.skipif(sys.platform != "linux", reason="Requires a native Linux shell")
def test_macos_scripts_fail_predictably_on_non_macos_hosts() -> None:
    build_result = subprocess.run(
        ["bash", str(REPO_ROOT / "packaging" / "build-macos.sh"), "--arch", "arm64"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert build_result.returncode != 0
    assert "must run natively on macOS" in build_result.stderr

    verify_result = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "packaging" / "verify-macos-bundle.sh"),
            "--app",
            "/tmp/nonexistent.app",
            "--zip",
            "/tmp/nonexistent.zip",
            "--arch",
            "arm64",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert verify_result.returncode != 0
    assert "must run natively on macOS" in verify_result.stderr


def test_static_pyinstaller_spec_and_macos_workflow_contracts() -> None:
    spec_text = (REPO_ROOT / "packaging" / "speedpup.spec").read_text(encoding="utf-8")
    ast.parse(spec_text, filename="packaging/speedpup.spec")
    assert 'name="SpeedPup Portable.app"' in spec_text
    assert 'bundle_identifier="com.taskpuppykreations.speedpup-portable"' in spec_text
    assert 'target_arch' in spec_text
    assert 'console=True' in spec_text  # Linux branch preserved

    workflow_text = (REPO_ROOT / ".github" / "workflows" / "package-macos.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in workflow_text
    assert "\n  push:" not in workflow_text
    assert "\n  pull_request:" not in workflow_text
    assert "contents: read" in workflow_text
    assert "macos-15" in workflow_text
    assert "macos-15-intel" in workflow_text
    assert "continue-on-error" not in workflow_text
    assert "if: always()" in workflow_text
