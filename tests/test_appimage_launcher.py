# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused tests for outer AppImage discovery and frozen launcher validation."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from speedpup.core.history_paths import (
    DATA_DIR_ENV,
    LauncherContext,
    LauncherKind,
    StorageMode,
    resolve_storage_configuration,
)
from speedpup.core.launcher_context import (
    APPIMAGE_INTERNAL_EXE_RELPATH,
    is_type2_appimage_file,
    resolve_frozen_launcher_context,
)

_TYPE2_HEADER = b"\x7fELF\x02\x01\x01\x00AI\x02\x00\x00\x00\x00\x00"


def _make_appimage_file(path: Path, *, valid_magic: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_TYPE2_HEADER if valid_magic else b"not an appimage")
    return path


def _make_appdir(root: Path) -> tuple[Path, Path, Path]:
    appdir = root
    (appdir / "AppRun").parent.mkdir(parents=True, exist_ok=True)
    (appdir / "AppRun").write_text("#!/bin/sh\n", encoding="utf-8")
    exe = appdir / APPIMAGE_INTERNAL_EXE_RELPATH
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"\x7fELF")
    meipass = exe.parent / "_internal"
    meipass.mkdir()
    return appdir, exe, meipass


def _make_fake_proc(
    tmp_path: Path, *, child_pid: int, parent_pid: int, parent_exe: Path, make_symlink=None
) -> Path:
    proc = tmp_path / "proc"
    child_dir = proc / str(child_pid)
    parent_dir = proc / str(parent_pid)
    child_dir.mkdir(parents=True)
    parent_dir.mkdir(parents=True)
    (child_dir / "stat").write_text(f"{child_pid} (SpeedPup) R {parent_pid} 1 1 0\n", encoding="utf-8")
    (parent_dir / "stat").write_text(f"{parent_pid} (AppImage) S 1 1 1 0\n", encoding="utf-8")
    if make_symlink is None:
        os.link(parent_exe, parent_dir / "exe")
    else:
        make_symlink(parent_dir / "exe", parent_exe)
    return proc


def test_fuse_mounted_appimage_resolves_outer_artifact_and_portable_storage(tmp_path: Path) -> None:
    dist_dir = tmp_path / "USB"
    outer = _make_appimage_file(dist_dir / "SpeedPup-Portable-0.1.0-linux-x86_64.AppImage")
    (dist_dir / "portable.flag").touch()

    appdir, exe, meipass = _make_appdir(tmp_path / "mnt" / ".mount_SpeedPabc123")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"42 1 0:55 / {appdir} ro,nosuid,nodev - fuse.SpeedPup-Portable-0.1.0-linux-x86_64.AppImage SpeedPup ro\n",
        encoding="utf-8",
    )

    context = resolve_frozen_launcher_context(
        exe,
        meipass=meipass,
        env={"APPDIR": str(appdir), "APPIMAGE": str(outer)},
        platform_name="linux",
        mountinfo_path=mountinfo,
    )
    assert context is not None
    assert context.kind is LauncherKind.APPIMAGE
    assert context.artifact == outer.resolve()
    assert appdir.resolve() in context.runtime_directories
    assert meipass.resolve() in context.runtime_directories

    storage = resolve_storage_configuration(context, env={})
    assert storage.mode is StorageMode.PORTABLE
    assert storage.directory == dist_dir / "SpeedPup-data"
    assert storage.error is None

    # Explicit SPEEDPUP_DATA_DIR still takes precedence over portable mode
    override = tmp_path / "explicit-data"
    overridden = resolve_storage_configuration(context, env={DATA_DIR_ENV: str(override)})
    assert overridden.mode is StorageMode.OVERRIDE
    assert overridden.directory == override
    assert overridden.error is None


@pytest.mark.parametrize("symlinked", [False, True], ids=["direct", "symlinks"])
def test_extract_and_run_appimage_verifies_parent_executable_provenance(
    tmp_path: Path, make_symlink, symlinked: bool
) -> None:
    dist_dir = tmp_path / "Relocated"
    outer = _make_appimage_file(dist_dir / "SpeedPup-Portable-0.1.0-linux-x86_64.AppImage")
    link = tmp_path / "shortcut.AppImage"
    if symlinked:
        make_symlink(link, outer)
    else:
        link = outer
    (dist_dir / "portable.flag").touch()

    appdir, exe, meipass = _make_appdir(tmp_path / "tmp" / "appimage_extracted_abcdef123456")
    proc = _make_fake_proc(
        tmp_path, child_pid=200, parent_pid=100, parent_exe=outer,
        make_symlink=make_symlink if symlinked else None,
    )

    context = resolve_frozen_launcher_context(
        exe,
        meipass=meipass,
        env={"APPDIR": str(appdir), "APPIMAGE": str(link)},
        platform_name="linux",
        mountinfo_path=tmp_path / "no-mountinfo",
        proc_root=proc,
        pid=200,
    )
    assert context is not None
    assert context.kind is LauncherKind.APPIMAGE
    assert context.artifact == outer.resolve()

    storage = resolve_storage_configuration(context, env={})
    assert storage.mode is StorageMode.PORTABLE
    assert storage.directory == dist_dir / "SpeedPup-data"


@pytest.mark.parametrize("symlinked", [False, True], ids=["hardlink", "symlink"])
def test_spoofed_or_inherited_appimage_env_is_rejected(
    tmp_path: Path, make_symlink, symlinked: bool
) -> None:
    fake_dir = tmp_path / "Spoof"
    real_appimage = _make_appimage_file(fake_dir / "Real.AppImage")
    fake_appimage = _make_appimage_file(fake_dir / "Fake.AppImage", valid_magic=False)
    (fake_dir / "portable.flag").touch()

    # 1. Manually extracted squashfs-root with spoofed APPIMAGE + APPDIR must NOT trust env or use AppDir
    extracted_dir, extracted_exe, extracted_meipass = _make_appdir(tmp_path / "squashfs-root")
    (extracted_dir / "portable.flag").touch()
    (extracted_exe.parent / "portable.flag").touch()
    shell = tmp_path / "shell"
    shell.touch()
    proc_shell = _make_fake_proc(
        tmp_path / "p1", child_pid=20, parent_pid=10, parent_exe=shell,
        make_symlink=make_symlink if symlinked else None,
    )
    assert (
        resolve_frozen_launcher_context(
            extracted_exe,
            meipass=extracted_meipass,
            env={"APPDIR": str(extracted_dir), "APPIMAGE": str(real_appimage)},
            platform_name="linux",
            mountinfo_path=tmp_path / "missing-mountinfo",
            proc_root=proc_shell,
            pid=20,
        )
        is None
    )

    # 2. Fake non-ELF/non-Type-2 .AppImage file is rejected even with matching FUSE mountinfo
    mount_dir, mount_exe, mount_meipass = _make_appdir(tmp_path / ".mount_SpeedP999")
    mountinfo = tmp_path / "mountinfo-fake"
    mountinfo.write_text(f"42 1 0:55 / {mount_dir} ro - fuse.Fake Fake ro\n", encoding="utf-8")
    assert not is_type2_appimage_file(fake_appimage)
    assert (
        resolve_frozen_launcher_context(
            mount_exe,
            meipass=mount_meipass,
            env={"APPDIR": str(mount_dir), "APPIMAGE": str(fake_appimage)},
            platform_name="linux",
            mountinfo_path=mountinfo,
        )
        is None
    )

    # 3. Extract-and-run directory without matching parent executable is rejected
    ex_dir, ex_exe, ex_meipass = _make_appdir(tmp_path / "appimage_extracted_spoof")
    assert (
        resolve_frozen_launcher_context(
            ex_exe,
            meipass=ex_meipass,
            env={"APPDIR": str(ex_dir), "APPIMAGE": str(real_appimage)},
            platform_name="linux",
            mountinfo_path=tmp_path / "missing-mountinfo",
            proc_root=proc_shell,
            pid=20,
        )
        is None
    )


def test_standalone_pyinstaller_onedir_ignores_inherited_appimage_env(tmp_path: Path) -> None:
    onedir = tmp_path / "SpeedPup"
    onedir.mkdir()
    exe = onedir / "SpeedPup"
    exe.write_bytes(b"\x7fELF")
    meipass = onedir / "_internal"
    meipass.mkdir()

    inherited_appimage = _make_appimage_file(tmp_path / "OtherApp.AppImage")
    context = resolve_frozen_launcher_context(
        exe,
        meipass=meipass,
        env={"APPIMAGE": str(inherited_appimage), "APPDIR": "/tmp/.mount_Other123"},
        platform_name="linux",
    )
    assert context is not None
    assert context.kind is LauncherKind.SOURCE_LAUNCHER
    assert context.artifact == exe.resolve()


def test_launcher_context_rejects_appimage_extracted_directory_as_artifact_parent(tmp_path: Path) -> None:
    extracted = tmp_path / "appimage_extracted_1234"
    extracted.mkdir()
    artifact = _make_appimage_file(extracted / "SpeedPup.AppImage")
    (extracted / "portable.flag").touch()
    result = resolve_storage_configuration(LauncherContext(LauncherKind.APPIMAGE, artifact), env={})
    assert result.error is not None
    assert result.directory is None
