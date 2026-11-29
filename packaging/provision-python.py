"""Unpack the pinned native CPython archive into a new build directory."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from speedpup.core.release_sqlite import RELEASE, build_provenance, native_target, sha256


def main(destination: Path, local_archive: Path | None) -> None:
    provenance = build_provenance(native_target())
    archive_name = provenance["archive"]
    with TemporaryDirectory() as directory:
        archive = Path(directory) / archive_name
        if local_archive is None:
            url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/{archive_name}"
            with urlopen(url, timeout=30) as response, archive.open("xb") as stream:
                shutil.copyfileobj(response, stream)
        else:
            shutil.copyfile(local_archive, archive)
        if sha256(archive) != provenance["archive_sha256"]:
            raise SystemExit(f"SHA-256 mismatch for {archive_name}.")
        destination.mkdir(parents=True)
        with tarfile.open(archive, "r:gz") as contents:
            contents.extractall(destination, filter="data")

    python = destination / ("python/python.exe" if sys.platform == "win32" else "python/bin/python3")
    subprocess.run(
        [
            str(python.resolve()), "-I", "-B", "-c",
            "import json, sys; sys.path.insert(0, sys.argv[1]); "
            "from speedpup.core.release_sqlite import identify_runtime; "
            "report = {}; identify_runtime(report); print(json.dumps(report, indent=2))",
            sys.path[0],
        ],
        check=True,
        timeout=30,
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: provision-python.py NEW_DIRECTORY")
    local_archive = os.environ.get("SPEEDPUP_PYTHON_ARCHIVE")
    main(Path(sys.argv[1]), Path(local_archive) if local_archive else None)
