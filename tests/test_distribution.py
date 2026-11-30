"""Regression checks for the shared frozen-package compliance gate."""

from pathlib import Path
import runpy
import shutil
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
DIST = runpy.run_path(str(ROOT / "packaging/distribution.py"))
VERIFY_TREE = DIST["verify_tree"]
VERIFY_ZIP = DIST["verify_zip"]
SHA256 = DIST["sha256"]
SAVE = DIST["save"]
LOAD = DIST["load"]


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "SpeedPup"
    materials = root / "_internal/distribution"
    materials.mkdir(parents=True)
    shutil.copyfile(ROOT / "LICENSE", materials / "LICENSE")
    for name in ("THIRD_PARTY_NOTICES.md", "LGPL-3.0-only.txt", "CPython-LICENSE.txt",
                 "psutil-LICENSE", "pyinstaller-COPYING.txt", "QT-LIBRARY-REPLACEMENT.md"):
        (materials / name).write_text("fixture", encoding="utf-8")
    SAVE(materials / "python-modules.json", ["speedpup.app"])
    lock = ROOT / "packaging/requirements-windows.txt"
    rows = [
        {"name": name, "version": version, "wheel": f"{name.replace('-', '_')}-{version}-py3-none-any.whl",
         "sha256": sorted(hashes)[0]}
        for name, (version, hashes) in DIST["locked_wheels"](lock).items()
    ]
    build = {
        "source_commit": "a" * 40, "target": "x86_64-pc-windows-msvc",
        "dirty_checkout": False, "wheels": rows, "lock_sha256": SHA256(lock),
        "host_tools_sha256": {"git": "1" * 64},
    }
    SAVE(materials / "build-inputs.json", build)
    (root / "SpeedPup.exe").write_bytes(b"fixture application")
    payload = root / "_internal/python312.dll"
    payload.write_bytes(b"fixture CPython binary")
    native_inputs = {"python312.dll": {"sha256": SHA256(payload)}}
    SAVE(materials / "native-inputs.json", native_inputs)
    sources = tmp_path / "sources"
    sources.mkdir()
    archive = sources / "fixture-source.tar.gz"
    archive.write_bytes(b"fixture corresponding sources")
    source = {"archive": archive.name, "url": "https://example.test/source.tar.gz", "sha256": SHA256(archive)}
    components = {
        name: {
            "license": "fixture only", "upstream": "https://example.test/upstream",
            "notice": "THIRD_PARTY_NOTICES.md", "licenses": ["LICENSE"],
            "source_required": name in DIST["REQUIRED_SOURCES"],
            "files": ["SpeedPup.exe", "_internal/python312.dll"],
        }
        for name in DIST["REQUIRED_COMPONENTS"]
    }
    for name in DIST["REQUIRED_SOURCES"]:
        components[name]["source"] = source
    components["cpython"]["native_inputs"] = {"python312.dll": SHA256(payload)}
    components["speedpup"]["python_modules"] = ["speedpup"]
    SAVE(materials / "review.json", {
        "source_commit": build["source_commit"], "target": build["target"], "components": components,
    })
    return root, materials, sources


def test_release_accepts_complete_inventory_and_verified_sources(package):
    root, _, sources = package
    VERIFY_TREE(root, "windows", False, sources)


@pytest.mark.parametrize(("defect", "message"), [
    ("LICENSE", "Missing or invalid material: LICENSE"),
    ("notice", "Missing or invalid material: THIRD_PARTY_NOTICES"),
    ("extra", "Unclassified payload"),
    ("module", "Unclassified Python modules"),
    ("native", "Unreviewed native input"),
    ("archive", "Corresponding source identity mismatch"),
    ("wheel", "Wheel identity does not match lock"),
    ("hygiene", "Unexpected artifact member"),
    ("review", "Missing or invalid material: review.json"),
])
def test_release_rejects_incomplete_or_unverified_artifacts(package, defect, message):
    root, materials, sources = package
    if defect == "LICENSE":
        (materials / "LICENSE").unlink()
    elif defect == "notice":
        (materials / "THIRD_PARTY_NOTICES.md").unlink()
    elif defect == "extra":
        (root / "_internal/unknown.dll").write_bytes(b"unclassified")
    elif defect == "module":
        SAVE(materials / "python-modules.json", ["speedpup.app", "unknown.module"])
    elif defect == "native":
        data = LOAD(materials / "native-inputs.json")
        data["python312.dll"]["sha256"] = "0" * 64
        SAVE(materials / "native-inputs.json", data)
    elif defect == "archive":
        (sources / "fixture-source.tar.gz").write_bytes(b"modified")
    elif defect == "wheel":
        data = LOAD(materials / "build-inputs.json")
        data["wheels"][0]["sha256"] = "0" * 64
        SAVE(materials / "build-inputs.json", data)
    elif defect == "hygiene":
        (root / "history.sqlite3-wal").write_bytes(b"private data")
    elif defect == "review":
        (materials / "review.json").unlink()
        VERIFY_TREE(root, "windows", True, None)
    with pytest.raises(ValueError, match=message):
        VERIFY_TREE(root, "windows", False, sources)


def test_zip_requires_checksum_and_rejects_hygiene_violation(tmp_path):
    artifact = tmp_path / "SpeedPup.zip"
    sidecar = tmp_path / "SpeedPup.zip.sha256"
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr("SpeedPup/portable.flag", "fixture")
    with pytest.raises(ValueError, match="Missing or invalid material"):
        VERIFY_ZIP(artifact, windows=True)
    sidecar.write_text(f"{'0' * 64}  {artifact.name}\n", encoding="ascii")
    with pytest.raises(ValueError, match="SHA-256"):
        VERIFY_ZIP(artifact, windows=True)
    sidecar.write_text(f"{SHA256(artifact)}  {artifact.name}\n", encoding="ascii")
    VERIFY_ZIP(artifact, windows=True)
    with zipfile.ZipFile(artifact, "a") as archive:
        archive.writestr("SpeedPup/SpeedPup-data/history.sqlite3", "fixture")
    sidecar.write_text(f"{SHA256(artifact)}  {artifact.name}\n", encoding="ascii")
    with pytest.raises(ValueError, match="Unexpected artifact member"):
        VERIFY_ZIP(artifact, windows=True)


def test_windows_collection_filters_runtime_copies_and_keeps_sqlite():
    runtime_entries = [
        ("VCRUNTIME140.dll", "python/VCRUNTIME140.dll", "BINARY"),
        (r"PySide6\Msvcp140_1.DLL", "wheel/MSVCP140_1.dll", "DATA"),
        ("runtime-alias.dll", r"wheel\VCRUNTIME140_1.dll", "BINARY"),
    ]
    retained = [
        ("sqlite3.dll", "python/DLLs/sqlite3.dll", "BINARY"),
        ("_sqlite3.pyd", "python/DLLs/_sqlite3.pyd", "BINARY"),
        ("PySide6/Qt6Core.dll", "wheel/PySide6/Qt6Core.dll", "BINARY"),
    ]
    assert DIST["exclude_windows_runtime"](runtime_entries + retained) == retained


@pytest.mark.parametrize("member", [
    "_internal/MSVCP140.dll",
    "_internal/PySide6/msvcp140_1.DLL",
    "_internal/PySide6/MSVCP140_2.dll",
    "_internal/shiboken6/vcruntime140.dll",
    "_internal/VCRUNTIME140_1.dll",
])
def test_windows_zip_and_inventory_reject_app_local_runtime(package, member):
    root, _, _ = package
    (root / member).parent.mkdir(parents=True, exist_ok=True)
    (root / member).touch()
    with pytest.raises(ValueError, match="Bundled Microsoft runtime DLL"):
        VERIFY_TREE(root, "windows", True, None)

    artifact = root.parent / "SpeedPup.zip"
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr(f"SpeedPup/{member}", b"fixture runtime")
    artifact.with_suffix(".zip.sha256").write_text(
        f"{SHA256(artifact)}  {artifact.name}", encoding="ascii",
    )
    with pytest.raises(ValueError, match="Bundled Microsoft runtime DLL"):
        VERIFY_ZIP(artifact, windows=True)


def test_appimage_runtime_allows_only_the_reserved_digest_field_to_change(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.write_bytes(b"header" + bytes(16) + b"runtime")
    pin = {"size": runtime.stat().st_size, "sha256": SHA256(runtime), "md5_offset": 6}
    artifact = tmp_path / "app.AppImage"
    artifact.write_bytes(b"header" + b"1" * 16 + b"runtimepayload")
    assert DIST["appimage_runtime_digest"](artifact, pin) == pin["sha256"]
    artifact.write_bytes(b"header" + b"1" * 16 + b"changedpayload")
    with pytest.raises(ValueError, match="runtime prefix does not match"):
        DIST["appimage_runtime_digest"](artifact, pin)
