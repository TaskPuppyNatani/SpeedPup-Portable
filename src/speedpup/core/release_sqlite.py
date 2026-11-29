"""Identity checks for the SQLite runtime selected for frozen distributions."""

from __future__ import annotations

import argparse
from contextlib import closing
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import sys

import _sqlite3


RELEASE = "20261123"
PYTHON_VERSION = (3, 12, 16)
SQLITE_VERSION = "3.54.1"
SQLITE_SOURCE_ID = (
    "2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76"
)
PROVENANCE_FILE = "release-sqlite.json"

# (upstream archive SHA-256, SQLite carrier SHA-256 before freezing)
INPUTS = {
    "x86_64-unknown-linux-gnu": (
        "386028a53cceb3be3c1ef8d8828f707d7d3aab67631049f9806e0fb3665a40c8",
        "82bf1977ac860e05d46b948ba9ea21b30de1c793ad761c0681fed45767e92703",
    ),
    "aarch64-apple-darwin": (
        "4068a8a2355083e29f84138c1c6ce70654e5833424bbe79e63289031a11fd8b2",
        "092dc8b29b57c34aad68b0971868b4c780dd2b4e9e87d4a10656ba6e777390a9",
    ),
    "x86_64-apple-darwin": (
        "4d723f281a8f3e4fec0d1c3efb756986226d66d163c071f550bc65949101222f",
        "ca980a42501bbc282b849925cd3a5f074325fb8e5dcf3f9236d446a15e77f8d0",
    ),
    "x86_64-pc-windows-msvc": (
        "93584a7bee14bf6b91a03efdbb128419147279a64934fbc95934c9f53e1191e5",
        "3a5d1d26024302676c9a70121b8289c99163ff8379172f3c3327ac8a2e5299f1",
    ),
}
WINDOWS_EXTENSION_HASH = "822a6752c30dadfa31a2d430ac765c7f5cd5cff905cc8458866d387f94330215"
UNIX_BUILD_PYTHON_HASHES = {
    "x86_64-unknown-linux-gnu": "849645f6c15281cd99062613724164f2a0b83141900a412448464f40f3fd7cf1",
    "aarch64-apple-darwin": "e92784556d692803a518a030a458ef22d37d55d296d7af7ab581168c11a551d9",
    "x86_64-apple-darwin": "c11bc5e7d6acadff066d012f68f25ec983477355b363c462cccb20428fa7bed6",
}
CARRIER_NAMES = {
    "win32": "sqlite3.dll",
    "darwin": "libpython3.12.dylib",
    "linux": "libpython3.12.so.1.0",
}


class RuntimeVerificationError(RuntimeError):
    """SQLite release provenance could not be established."""


def native_target() -> str:
    machine = platform.machine().lower()
    suffix = {
        "linux": "unknown-linux-gnu",
        "darwin": "apple-darwin",
        "win32": "pc-windows-msvc",
    }.get(sys.platform)
    architecture = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    target = f"{architecture}-{suffix}"
    if target not in INPUTS:
        raise RuntimeVerificationError("Unsupported Python runtime platform or architecture.")
    return target


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_provenance(target: str) -> dict[str, str]:
    archive_hash, binary_hash = INPUTS[target]
    version = ".".join(map(str, PYTHON_VERSION))
    return {
        "archive": f"cpython-{version}+{RELEASE}-{target}-install_only.tar.gz",
        "archive_sha256": archive_hash,
        "input_sqlite_carrier_sha256": binary_hash,
    }


def _windows_sqlite_path() -> Path:
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    module_handle = kernel.GetModuleHandleW
    module_handle.argtypes = (wintypes.LPCWSTR,)
    module_handle.restype = wintypes.HMODULE
    module = module_handle("sqlite3.dll")
    if not module:
        raise RuntimeVerificationError("The SQLite DLL is not loaded.")
    module_filename = kernel.GetModuleFileNameW
    module_filename.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    module_filename.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    if not 0 < module_filename(module, buffer, len(buffer)) < len(buffer):
        raise RuntimeVerificationError("The loaded SQLite DLL path is unavailable.")
    return Path(buffer.value)


def _posix_sqlite_path() -> Path:
    # _sqlite3 is built into the standalone executable and its shared libpython.
    class DlInfo(ctypes.Structure):
        _fields_ = [
            ("filename", ctypes.c_char_p),
            ("base", ctypes.c_void_p),
            ("symbol", ctypes.c_char_p),
            ("address", ctypes.c_void_p),
        ]

    dladdr = ctypes.CDLL(None).dladdr
    dladdr.argtypes = (ctypes.c_void_p, ctypes.POINTER(DlInfo))
    dladdr.restype = ctypes.c_int
    info = DlInfo()
    if not dladdr(ctypes.cast(ctypes.pythonapi.Py_GetVersion, ctypes.c_void_p), ctypes.byref(info)):
        raise RuntimeVerificationError("The loaded libpython path is unavailable.")
    if not info.filename:
        raise RuntimeVerificationError("The loaded libpython filename is unavailable.")
    return Path(os.fsdecode(info.filename))


def identify_runtime(report: dict, *, bundle: Path | None = None) -> None:
    """Populate a report, raising on any mismatch with the pinned runtime."""
    with closing(sqlite3.connect(":memory:")) as connection:
        version, source_id = connection.execute(
            "SELECT sqlite_version(), sqlite_source_id()"
        ).fetchone()
    report.update(
        sqlite_version=version,
        sqlite_source_id=source_id,
        architecture=platform.machine(),
    )
    if version != SQLITE_VERSION or source_id != SQLITE_SOURCE_ID:
        raise RuntimeVerificationError("SQLite version or source ID does not match the corrected release runtime.")
    if sys.version_info[:3] != PYTHON_VERSION:
        raise RuntimeVerificationError("CPython version does not match the release runtime.")
    target = native_target()
    provenance = build_provenance(target)
    if bundle is not None:
        bundled_provenance = json.loads((bundle / PROVENANCE_FILE).read_text(encoding="utf-8"))
        if bundled_provenance != provenance:
            raise RuntimeVerificationError("The frozen runtime provenance does not match the pinned input.")

    root = (bundle if bundle is not None else Path(sys.base_prefix)).resolve()
    if sys.platform == "win32":
        extension = Path(_sqlite3.__file__).resolve()
        if not extension.is_relative_to(root) or sha256(extension) != WINDOWS_EXTENSION_HASH:
            raise RuntimeVerificationError("The loaded _sqlite3 extension does not match the pinned input.")
        report["sqlite_extension"] = {"file": extension.name, "sha256": WINDOWS_EXTENSION_HASH}
        carrier = _windows_sqlite_path().resolve()
        linkage = "shared SQLite DLL"
    else:
        if _sqlite3.__spec__.origin != "built-in":
            raise RuntimeVerificationError("The SQLite binding is not built into libpython.")
        carrier = _posix_sqlite_path().resolve()
        linkage = (
            "SQLite statically linked into shared libpython"
            if bundle is not None else "SQLite statically linked into build Python"
        )
    if not carrier.is_relative_to(root):
        raise RuntimeVerificationError("The loaded SQLite carrier is outside the selected runtime.")
    digest = sha256(carrier)
    report["sqlite_carrier"] = {"file": carrier.name, "sha256": digest, "linkage": linkage}
    expected_hash = None
    if bundle is not None and carrier.name != CARRIER_NAMES[sys.platform]:
        raise RuntimeVerificationError("The frozen SQLite probe loaded an unexpected carrier.")
    if sys.platform == "win32":
        expected_hash = INPUTS[target][1]
    elif bundle is None:
        expected_hash = UNIX_BUILD_PYTHON_HASHES[target]
    if expected_hash is not None and digest != expected_hash:
        raise RuntimeVerificationError("The SQLite carrier hash does not match the pinned input.")
    report["provenance"] = provenance


def verify_collected_carrier(binaries: list[tuple[str, str, str]]) -> None:
    """Check the raw SQLite carrier that PyInstaller selected for collection."""
    filename = CARRIER_NAMES[sys.platform]
    expected = INPUTS[native_target()][1]
    paths = {Path(source).resolve() for name, source, _ in binaries if Path(name).name == filename}
    if len(paths) != 1 or sha256(next(iter(paths))) != expected:
        raise RuntimeVerificationError("PyInstaller did not collect the pinned SQLite carrier.")


def dispatch_probe(arguments: list[str]) -> int | None:
    if not arguments or arguments[0] != "--speedpup-verify-sqlite":
        return None
    parser = argparse.ArgumentParser(prog="--speedpup-verify-sqlite")
    parser.add_argument("report", type=Path)
    args = parser.parse_args(arguments[1:])
    report = {"verified": False}
    try:
        if not getattr(sys, "frozen", False) or not hasattr(sys, "_MEIPASS"):
            raise RuntimeVerificationError("The SQLite release probe requires the frozen application.")
        identify_runtime(report, bundle=Path(sys._MEIPASS))
        report["verified"] = True
    except RuntimeVerificationError as exc:
        report["error"] = str(exc)
    except (OSError, ValueError, AttributeError, sqlite3.Error):
        report["error"] = "Could not establish SQLite binary or manifest identity."
    # The caller supplies a private temporary filename; never overwrite it.
    with args.report.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    return 0 if report["verified"] else 1
