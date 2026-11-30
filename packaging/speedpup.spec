# Shared one-directory PyInstaller foundation.
import json
import os
from pathlib import Path
import platform
import sys
from tempfile import mkdtemp
import tomllib

root = Path(SPECPATH).parent
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
sys.path[:0] = [str(root / "src"), str(root / "packaging")]
from speedpup.core.release_sqlite import PROVENANCE_FILE, identify_runtime, native_target, verify_collected_carrier
from distribution import exclude_windows_runtime, stage
del sys.path[:2]

runtime_report = {}
identify_runtime(runtime_report)
provenance_path = Path(workpath) / PROVENANCE_FILE
provenance_path.parent.mkdir(parents=True, exist_ok=True)
provenance_path.write_text(json.dumps(runtime_report["provenance"]), encoding="utf-8")

a = Analysis(
    [str(root / "packaging" / "frozen_entry.py")],
    pathex=[str(root / "src")],
    datas=[
        (str(root / "assets" / "TPK-Logo.png"), "speedpup/assets"),
        (str(provenance_path), "."),
    ],
    hiddenimports=[],
    excludes=["pytest", "pip", "setuptools"],
)
if sys.platform == "win32":
    a.binaries = exclude_windows_runtime(a.binaries)
    a.datas = exclude_windows_runtime(a.datas)
verify_collected_carrier(a.binaries)
pyz = PYZ(a.pure)

def compliance(analyses, *executables):
    path = Path(mkdtemp(prefix="compliance-", dir=workpath)) / "distribution"
    stage(path, native_target(), runtime_report["provenance"], a.binaries, analyses,
          [exe.exefiles[0][1] for exe in executables])
    return Tree(str(path), prefix="distribution")

if sys.platform == "darwin":
    target_arch = os.environ.get("SPEEDPUP_MACOS_TARGET_ARCH", "").strip() or platform.machine()
    if target_arch not in ("arm64", "x86_64"):
        raise SystemExit(
            f"Unsupported macOS target_arch={target_arch!r}; expected independent 'arm64' or 'x86_64'."
        )
    icon_raw = os.environ.get("SPEEDPUP_MACOS_ICON", "").strip()
    icon_path = None
    if icon_raw:
        resolved_icon = Path(icon_raw)
        if not resolved_icon.is_file():
            raise SystemExit(f"Configured macOS icon does not exist: {resolved_icon}")
        icon_path = str(resolved_icon)
    codesign_identity = os.environ.get("SPEEDPUP_MACOS_CODESIGN_IDENTITY", "").strip() or None
    entitlements_raw = os.environ.get("SPEEDPUP_MACOS_ENTITLEMENTS", "").strip()
    entitlements_file = None
    if entitlements_raw:
        resolved_entitlements = Path(entitlements_raw)
        if not resolved_entitlements.is_file():
            raise SystemExit(f"Configured macOS entitlements file does not exist: {resolved_entitlements}")
        entitlements_file = str(resolved_entitlements)

    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="SpeedPup",
        console=False,
        strip=False,
        upx=False,
        target_arch=target_arch,
        codesign_identity=codesign_identity,
        entitlements_file=entitlements_file,
    )
    coll = COLLECT(exe, a.binaries, a.datas, compliance([a], exe),
                   strip=False, upx=False, name="SpeedPup")
    app = BUNDLE(
        coll,
        name="SpeedPup Portable.app",
        icon=icon_path,
        bundle_identifier="com.taskpuppykreations.speedpup-portable",
        version=version,
        info_plist={
            "CFBundleDisplayName": "SpeedPup Portable",
            "CFBundleName": "SpeedPup Portable",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSHighResolutionCapable": True,
            # Candidate minimum macOS matching PySide6-Essentials 6.12.0 wheel tag (macosx_14_0_universal2).
            "LSMinimumSystemVersion": "14.0",
        },
    )
elif sys.platform == "win32":
    worker = Analysis(
        [str(root / "packaging" / "windows_worker_entry.py")],
        pathex=[str(root / "src")],
        excludes=["pytest", "pip", "setuptools"],
    )
    worker_pyz = PYZ(worker.pure)
    exe = EXE(
        pyz, a.scripts, [], exclude_binaries=True, name="SpeedPup",
        console=False, strip=False, upx=False,
        icon=os.environ.get("SPEEDPUP_WINDOWS_ICON") or None,
        version=os.environ.get("SPEEDPUP_WINDOWS_VERSION_FILE") or None,
    )
    worker_exe = EXE(
        worker_pyz, worker.scripts, [], exclude_binaries=True,
        name="SpeedPupWorker", console=True, strip=False, upx=False,
    )
    # COLLECT also merges each executable's dependency list.
    exe.dependencies = exclude_windows_runtime(exe.dependencies)
    worker_exe.dependencies = exclude_windows_runtime(worker_exe.dependencies)
    coll = COLLECT(exe, worker_exe, a.binaries, a.datas, compliance([a, worker], exe, worker_exe),
                   strip=False, upx=False, name="SpeedPup")
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="SpeedPup",
        console=True,
        strip=False,
        upx=False,
    )
    coll = COLLECT(exe, a.binaries, a.datas, compliance([a], exe),
                   strip=False, upx=False, name="SpeedPup")
