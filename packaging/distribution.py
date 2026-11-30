"""Shared packaging provenance, inventory, and release checks."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
import zipfile


ROOT = Path(__file__).resolve().parents[1]
HEX256 = re.compile(r"[0-9a-f]{64}")
REQUIRED_COMPONENTS = {"speedpup", "cpython", "sqlite", "qt", "pyside6", "shiboken6", "psutil", "pyinstaller"}
REQUIRED_SOURCES = {"speedpup", "qt", "pyside6", "shiboken6"}
APPIMAGE_TOOLS = "appimage-tools.json"
WINDOWS_EXTERNAL_RUNTIME = frozenset({
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "vcruntime140.dll", "vcruntime140_1.dll",
})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def canonical(name):
    return re.sub(r"[-_.]+", "-", name.lower())


def locked_wheels(requirements):
    pins = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pin, *options = line.split()
        name, version = pin.split("==")
        hashes = [option.removeprefix("--hash=sha256:") for option in options]
        require(bool(hashes) and all(HEX256.fullmatch(digest) for digest in hashes), f"Invalid wheel pin: {pin}")
        require(canonical(name) not in pins, f"Duplicate package pin: {pin}")
        pins[canonical(name)] = (version, set(hashes))
    return pins


def verify_wheels(rows, requirements):
    pins = locked_wheels(requirements)
    seen = set()
    for row in rows:
        name = row["name"]
        require(name in pins and name not in seen, f"Unexpected or duplicate wheel: {name}")
        version, hashes = pins[name]
        filename = row["wheel"]
        require(
            row["version"] == version and row["sha256"] in hashes
            and filename.endswith(".whl") and Path(filename).name == filename
            and canonical(filename.split("-")[0]) == name and filename.split("-")[1] == version,
            f"Wheel identity does not match lock: {name}",
        )
        seen.add(name)
    require(seen == pins.keys(), f"Wheel report is missing: {', '.join(sorted(pins.keys() - seen))}")


def wheel_report(report, requirements):
    rows = []
    for item in load(report)["install"]:
        metadata, download = item["metadata"], item["download_info"]
        rows.append({
            "name": canonical(metadata["name"]), "version": metadata["version"],
            "wheel": PurePosixPath(unquote(urlsplit(download["url"]).path)).name,
            "sha256": download["archive_info"]["hashes"]["sha256"],
        })
    verify_wheels(rows, requirements)
    return sorted(rows, key=lambda row: row["name"])


def regular_file(root, relative):
    path = PurePosixPath(relative)
    require(not path.is_absolute() and ".." not in path.parts and "\\" not in relative,
            f"Unsafe material path: {relative}")
    candidate = root.joinpath(*path.parts)
    require(candidate.is_file() and not candidate.is_symlink()
            and candidate.resolve().is_relative_to(root.resolve()) and candidate.stat().st_size > 0,
            f"Missing or invalid material: {relative}")
    return candidate


def review_files(review):
    for component in review["components"].values():
        yield from component["licenses"]
        yield component["notice"]


def stage(destination, target, runtime, binaries, analyses, bootloaders):
    """Stage before COLLECT/BUNDLE so macOS signs the actual compliance materials."""
    destination.mkdir()
    os_name = {"linux": "linux", "darwin": "macos", "win32": "windows"}[sys.platform]
    requirements = ROOT / "packaging" / f"requirements-{os_name}.txt"
    report_path = os.environ.get("SPEEDPUP_PIP_REPORT")
    require(bool(report_path), "Packaging requires the hash-checked pip install report.")
    rows = wheel_report(Path(report_path), requirements)
    require(sys.prefix != sys.base_prefix and any(
        line.strip().lower() == "include-system-site-packages = false"
        for line in (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    ), "Packaging requires an isolated venv.")

    def git(*args):
        return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, timeout=15).strip()

    tool_names = {
        "linux": ("bash", "ldd", "objdump"),
        "windows": ("powershell.exe",),
        "macos": ("sips", "iconutil", "ditto", "lipo", "otool", "codesign", "install_name_tool"),
    }[os_name]
    host_tools = {}
    for name in ("git", *tool_names):
        executable = shutil.which(name)
        require(executable is not None, f"Native build tool not found: {name}")
        host_tools[name] = sha256(Path(executable))
    save(destination / "build-inputs.json", {
        "source_commit": git("rev-parse", "HEAD"),
        "dirty_checkout": bool(git("status", "--porcelain")),
        "target": target, "build_os": platform.platform(),
        "python": platform.python_version(), "runtime": runtime,
        "lock_sha256": sha256(requirements), "wheels": rows, "host_tools_sha256": host_tools,
    })
    binaries = list(binaries)
    binaries.extend((f"bootloader/{Path(path).name}", path, "BINARY") for path in bootloaders)
    inputs = {}
    for name, source, kind in binaries:
        if kind not in {"BINARY", "EXTENSION"}:
            continue
        path = Path(source).resolve()
        if path.is_relative_to(Path(sys.prefix).resolve()):
            origin = "packaging venv"
        elif path.is_relative_to(Path(sys.base_prefix).resolve()):
            origin = "pinned CPython"
        else:
            origin = "build host"
        item = {"sha256": sha256(path), "filename": path.name, "origin": origin}
        key = name.replace("\\", "/")
        require(key not in inputs or inputs[key] == item, f"Conflicting collected binary: {key}")
        inputs[key] = item
    save(destination / "native-inputs.json", inputs)
    save(destination / "python-modules.json", sorted({name for analysis in analyses for name, *_ in analysis.pure}))

    for source in (ROOT / "LICENSE", ROOT / "THIRD_PARTY_NOTICES.md",
                   ROOT / "packaging" / "LGPL-3.0-only.txt", ROOT / "packaging" / "QT-LIBRARY-REPLACEMENT.md"):
        shutil.copyfile(source, destination / source.name)
    if os_name == "linux":
        shutil.copyfile(ROOT / "packaging" / "AppImage-runtime-LICENSE.txt", destination / "AppImage-runtime-LICENSE.txt")
    cpython_directory = Path(sys.base_prefix if os_name == "windows" else sysconfig.get_path("stdlib"))
    cpython_license = cpython_directory / "LICENSE.txt"
    shutil.copyfile(cpython_license, destination / "CPython-LICENSE.txt")
    shipped = {"psutil", "pyinstaller"}
    for name in shipped:
        distribution = importlib.metadata.distribution(name)
        files = [file for file in distribution.files or ()
                 if ".dist-info/" in file.as_posix() and file.name.startswith(("LICENSE", "COPYING"))]
        require(bool(files), f"Missing upstream license for {name}.")
        for file in files:
            shutil.copyfile(distribution.locate_file(file), destination / f"{name}-{file.name}")

    reviewed = os.environ.get("SPEEDPUP_DISTRIBUTION_REVIEW")
    if reviewed:
        review_root = Path(reviewed)
        review = load(regular_file(review_root, "review.json"))
        save(destination / "review.json", review)
        for relative in set(review_files(review)):
            path = PurePosixPath(relative)
            if len(path.parts) == 1 and (path.suffix.lower() in (".txt", ".md")
                                         or relative in {"LICENSE", "psutil-LICENSE"}):
                regular_file(destination, relative)
                continue
            require(path.parts and path.parts[0] == "review-materials"
                    and path.suffix.lower() in (".txt", ".md"), "Use text files in the review-materials directory.")
            source = regular_file(review_root, relative)
            output = destination / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, output)


def exclude_windows_runtime(entries):
    """Remove app-local copies of the Windows system runtime from a PyInstaller TOC."""
    return [
        entry for entry in entries
        if not any(PureWindowsPath(path).name.casefold() in WINDOWS_EXTERNAL_RUNTIME for path in entry[:2])
    ]


def hygiene(relative, *, windows=False):
    parts = PurePosixPath(relative).parts
    require(parts and all(part not in (".", "..") and ":" not in part for part in parts),
            f"Unsafe artifact member: {relative}")
    name = parts[-1].lower()
    if windows:
        require(name not in WINDOWS_EXTERNAL_RUNTIME, f"Bundled Microsoft runtime DLL: {relative}")
    forbidden = {"tests", "__pycache__", "speedpup-data", "portable-data", ".git", ".venv"}
    require(not ({part.lower() for part in parts} & forbidden)
            and not name.startswith(("test_", ".packaging-venv"))
            and not name.endswith((".log", ".pyc"))
            and not any(token in name for token in ("mockup", "policyv", ".sqlite3", ".sqlite-wal", ".sqlite-shm"))
            and name not in {"retention.json", ".speedpup-storage.lock"}
            and (name != "portable.flag" or (windows and len(parts) == 1)),
            f"Unexpected artifact member: {relative}")


def payload_inventory(root, materials, *, windows=False):
    root, materials = root.resolve(), materials.resolve()
    files = {}
    for directory, subdirs, filenames in os.walk(root, followlinks=False):
        for name in subdirs + filenames:
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            hygiene(relative, windows=windows)
            if path.is_symlink():
                require(path.resolve().is_relative_to(root) and path.exists(), f"Broken or escaping link: {relative}")
            if path == materials or path.resolve().is_relative_to(materials):
                continue
            if path.is_symlink():
                files[relative] = {"link": os.readlink(path)}
            elif path.is_file():
                files[relative] = {"sha256": sha256(path)}
            else:
                require(path.is_dir(), f"Unsupported artifact entry: {relative}")
    return files


def verify_review(materials, files, inputs, modules, sources, build, *, appimage=False):
    review = load(regular_file(materials, "review.json"))
    require(all(review[field] == build[field] for field in ("source_commit", "target")),
            "Review applies to a different source commit or target.")
    components = review["components"]
    required = REQUIRED_COMPONENTS | ({"appimage-runtime"} if appimage else set())
    require(required <= components.keys(), f"Missing component records: {', '.join(sorted(required - components.keys()))}")
    covered = set()
    covered_inputs = set()
    covered_modules = set()
    for name, component in components.items():
        require(component["license"].strip() and component["upstream"].startswith("https://")
                and component["licenses"] and component["files"]
                and type(component["source_required"]) is bool, f"Incomplete component record: {name}")
        covered.update(component["files"])
        covered_modules.update(component.get("python_modules", []))
        for key, digest in component.get("native_inputs", {}).items():
            require(key in inputs and inputs[key]["sha256"] == digest, f"Unreviewed native input: {key}")
            covered_inputs.add(key)
        source = component.get("source")
        if name in REQUIRED_SOURCES or component.get("source_required") or source is not None:
            require(source and sources is not None, f"Corresponding source is unavailable: {name}")
            require(source["url"].startswith("https://")
                    and sha256(regular_file(sources, source["archive"])) == source["sha256"],
                    f"Corresponding source identity mismatch: {name}")
    for relative in set(review_files(review)):
        regular_file(materials, relative)
    missing = sorted(files.keys() - covered)
    stale = sorted(covered - files.keys())
    require(not missing and not stale, f"Unclassified payload: {missing}; stale review paths: {stale}")
    missing_inputs = sorted(inputs.keys() - covered_inputs)
    require(not missing_inputs, f"Unclassified native inputs: {missing_inputs}")
    module_roots = {module.split(".", 1)[0] for module in modules}
    require(covered_modules == module_roots, f"Unclassified Python modules: {sorted(module_roots - covered_modules)}; "
            f"stale review modules: {sorted(covered_modules - module_roots)}")


def verify_tree(root, mode, development, sources, *, runtime_digest=None):
    relative = {"windows": "_internal/distribution", "macos": "Contents/Resources/distribution",
                "appimage": "usr/lib/speedpup/_internal/distribution"}[mode]
    materials = root / relative
    require(materials.resolve().is_relative_to(root.resolve()), "Invalid distribution materials location.")
    mandatory = {"LICENSE", "THIRD_PARTY_NOTICES.md", "LGPL-3.0-only.txt", "CPython-LICENSE.txt",
                 "psutil-LICENSE", "pyinstaller-COPYING.txt", "python-modules.json", "QT-LIBRARY-REPLACEMENT.md",
                 "build-inputs.json", "native-inputs.json"}
    if mode == "appimage":
        mandatory.update({"AppImage-runtime-LICENSE.txt", APPIMAGE_TOOLS})
    for name in mandatory:
        regular_file(materials, name)
    allowed = mandatory.copy()
    if (materials / "review.json").exists():
        allowed.add("review.json")
        allowed.update(review_files(load(regular_file(materials, "review.json"))))
    for path in materials.rglob("*"):
        if path.is_dir() and not path.is_symlink():
            continue
        relative_path = path.relative_to(materials).as_posix()
        require(relative_path in allowed, f"Unclassified distribution material: {relative_path}")
        regular_file(materials, relative_path)
    require(sha256(materials / "LICENSE") == sha256(ROOT / "LICENSE"), "The project GPL text differs.")
    build = load(regular_file(materials, "build-inputs.json"))
    inputs = load(regular_file(materials, "native-inputs.json"))
    modules = load(materials / "python-modules.json")
    requirements = ROOT / "packaging" / f"requirements-{'linux' if mode == 'appimage' else mode}.txt"
    require(sha256(requirements) == build["lock_sha256"], "Packaging lock digest differs.")
    require(re.fullmatch(r"[0-9a-f]{40}", build["source_commit"]) and inputs and modules
            and build["host_tools_sha256"]
            and all(HEX256.fullmatch(value) for value in build["host_tools_sha256"].values()),
            "Missing build provenance.")
    verify_wheels(build["wheels"], requirements)
    files = payload_inventory(root, materials, windows=mode == "windows")
    if runtime_digest is not None:
        regular_file(materials, "AppImage-runtime-LICENSE.txt")
        inputs["@appimage-runtime"] = files["@appimage-runtime"] = {"sha256": runtime_digest}
    print(json.dumps({"build": build, "native_inputs": inputs, "payload": files, "python_modules": modules},
                     indent=2, sort_keys=True))
    if development:
        print("Development inventory only. Release license and source review has not been verified.")
        return
    verify_review(materials, files, inputs, modules, sources, build, appimage=mode == "appimage")
    require(build["dirty_checkout"] is False, "Release artifact was built from a dirty checkout.")
    print("Release inventory, license materials, and corresponding-source archives verified.")


def checksum(artifact):
    sidecar = artifact.with_name(artifact.name + ".sha256")
    text = regular_file(artifact.parent, sidecar.name).read_text(encoding="ascii").strip()
    require(text == f"{sha256(artifact)}  {artifact.name}", "Artifact SHA-256 or sidecar filename does not match.")


def verify_zip(artifact, *, windows):
    checksum(artifact)
    seen = set()
    with zipfile.ZipFile(artifact) as archive:
        for member in archive.infolist():
            name = member.filename.rstrip("/")
            require(not name.startswith("/") and "\\" not in name, f"Unsafe ZIP member: {name}")
            parts = PurePosixPath(name).parts
            if windows:
                require(parts[0] == "SpeedPup", f"Unexpected Windows ZIP root: {name}")
                if len(parts) > 1:
                    hygiene("/".join(parts[1:]), windows=True)
            else:
                require(parts[0] in {"SpeedPup Portable.app", "__MACOSX"}, f"Unexpected macOS ZIP root: {name}")
                hygiene(name)
            key = name.casefold() if windows else name
            require(key not in seen, f"Duplicate ZIP member: {name}")
            seen.add(key)


def appimage_runtime_digest(artifact, runtime):
    with artifact.open("rb") as stream:
        prefix = bytearray(stream.read(runtime["size"]))
    require(len(prefix) == runtime["size"], "AppImage has a truncated runtime.")
    # appimagetool writes the packaged image MD5 in this reserved ELF section.
    # Verify every other byte against the unmodified runtime from upstream.
    start = runtime["md5_offset"]
    prefix[start:start + 16] = bytes(16)
    digest = hashlib.sha256(prefix).hexdigest()
    require(digest == runtime["sha256"], "AppImage runtime prefix does not match the pin.")
    return digest


def verify_appimage(artifact, development, sources):
    checksum(artifact)
    expected = load(ROOT / "packaging" / APPIMAGE_TOOLS)
    digest = appimage_runtime_digest(artifact, expected["runtime"])
    with TemporaryDirectory(prefix="speedpup-appimage-verify-") as directory:
        subprocess.run([str(artifact.resolve()), "--appimage-extract"], cwd=directory, check=True,
                       timeout=90, stdout=subprocess.DEVNULL)
        root = Path(directory) / "squashfs-root"
        tools = load(root / "usr/lib/speedpup/_internal/distribution" / APPIMAGE_TOOLS)
        require(tools == expected,
                "AppImage tooling provenance does not match pinned inputs.")
        verify_tree(root, "appimage", development, sources, runtime_digest=digest)
    env = dict(os.environ, APPIMAGE_EXTRACT_AND_RUN="1")
    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "packaging/verify-sqlite.py"), str(artifact)],
                   check=True, env=env, timeout=45)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("zip", "tree", "appimage"):
        command = actions.add_parser(action)
        command.add_argument("path", type=Path)
        if action != "appimage":
            command.add_argument("platform", choices=("windows", "macos"))
        if action != "zip":
            command.add_argument("--development", action="store_true")
    args = parser.parse_args()
    sources = os.environ.get("SPEEDPUP_RELEASE_SOURCES")
    sources = Path(sources) if sources else None
    if args.action == "zip":
        verify_zip(args.path, windows=args.platform == "windows")
    elif args.action == "tree":
        verify_tree(args.path, args.platform, args.development, sources)
    else:
        verify_appimage(args.path, args.development, sources)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        raise SystemExit(f"Distribution verification failed: {exc}") from None
